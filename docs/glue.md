# The SV glue

`psslift uvm` writes, beside the PSS model, the SystemVerilog that connects
it to the bench (`<comp>` is the `--comp` name, or `<env>_c` with `--env`):

| File | What it holds |
|---|---|
| `<comp>_lift_glue_pkg.sv` | `<comp>_lift_imp`, which starts the bench's sequences for the PSS model, and `<comp>_lift_host_seq`, which runs the model |
| `<comp>_lift_test.svh` | `<comp>_lift_test`, a test that starts the host sequence |
| `<comp>_lift_test_pkg.sv` | the test in a package, for a flow to compile |

They need `psslift_pkg.sv` (shipped with psslift), pssc's SV runtime and the
`<comp>_rt_pkg.sv` that `pssc sv-api` writes for the lifted model; the
generated `flow.yaml` compiles them in that order. With the default engine
(`--engine py`), the runtime is pssc's Python VM: `flow.yaml` also compiles
pyhdl-if's `pyhdl_if.sv` first, links its library and puts pssc on the
simulation's `PYTHONPATH`, so pyhdl-if must be installed beside pssc. With
`--engine c` the runtime is pssc's C engine, a DPI library, and none of that
is needed. Both run a lifted model.

## One task per lifted sequence

Each lifted sequence becomes a PSS action whose `exec body` calls an import
named after the class, with the component's `inst` first and then each
field the action randomized:

```pss
# tests/golden/pss/bench_a_actions.pss
    action write_seq_a : bus_base_seq_a {
        rand bit[32] wdata;
        exec body {
            psslift_write_seq(comp.inst, base_addr, count, wdata);
        }
    }
```

The glue implements that import as a task of `<comp>_lift_imp`:

```systemverilog
# tests/golden/sv/bench_a_glue.sv
    virtual task psslift_write_seq(input string inst, input bit [31:0] base_addr, input bit [31:0] count, input bit [31:0] wdata);
      bench_a::bus_sequencer seqr;
      bench_a::write_seq seq;
      uvm_sequence_base seq_base;  // a field named start hides seq.start
      seqr = psslift_find #(bench_a::bus_sequencer)::at(inst);
      seq = bench_a::write_seq::type_id::create({"psslift_", inst, "_write_seq"});
      if (!seq.randomize() with {
            base_addr == local::base_addr;
            count == local::count;
            wdata == local::wdata;
          })
        `uvm_error("PSSLIFT", $sformatf("a constraint of write_seq refused the PSS values (base_addr='h%0h count='h%0h wdata='h%0h); see lift-report.md", base_addr, count, wdata))
      seq_base = seq;
      seq_base.start(seqr);
    endtask
```

- **`inst` names the sequencer.** `psslift_find #(T)::at(path)` looks the
  component up in the UVM tree once, casts it to the sequence's
  `p_sequencer` type (or `uvm_sequencer_base` when it declares none) and
  caches it. A path that names nothing, or a component of the wrong type, is
  a `uvm_fatal`.

  With `--env`, `comp.inst` is the instance path of the agent the action
  sits in (see [Component tree](rules.md#component-tree)), and the task
  appends the sequencer's name to it:

  ```systemverilog
  seqr = psslift_find #(bench_a::bus_sequencer)::at(psslift_root::map({inst, ".seqr"}, "uvm_test_top.env"));
  ```

  `psslift_root::map` leaves the path alone unless the run gives
  `+psslift.root=<path>`: then a path under the lifted root (`--root-inst`,
  here `uvm_test_top.env`) is looked up under `<path>` instead, so one
  lifted model runs on another instance of the same env.

  An action placed in the root component (its sequence is unbound, or runs
  on more than one agent) and every action without `--env` pass `inst` as it
  is. For those, name the sequencer in `psslift.toml`: an action whose
  sequence (or a base of it) has an entry passes that path instead of
  `comp.inst`, and `"*"` covers every such sequence:

  ```toml
  [sequencer]
  "*" = "uvm_test_top.env.agent.seqr"
  ```
- **The sequence comes from the factory**, so the bench's type overrides
  still apply.
- **Randomize is pinned.** Every value PSS chose is pinned with
  `field == local::field`, and the rest of the sequence's own constraints
  stay in force, lifted or not. When the bench's constraints refuse the PSS
  values (a residual the PSS model could not express, or a constraint that
  differs between the two), the task reports a `uvm_error` naming the class
  and the values, and starts the sequence anyway, with the values it had before randomize.
  Array elements and struct members are pinned one by one; enums compare as
  integers.
- **Fields that cannot be passed** (wider than 64 bits, strings, queues) are
  left to the sequence's own randomize; the [lift report](report.md) lists
  each one.

A sequence with more fields than one import can carry gets
`psslift_<cls>_args<k>` imports that store values in the imp until the
`psslift_<cls>` call that starts it.

## Output fields

A public field the sequence sets in its body (`rdata` of a read) comes back
through a getter, `psslift_<cls>_get_<field>()`; in SV it is a task with the
value as its output `status`, as pssc declares it. It reads the last `<cls>` the glue
started, whatever its `inst`, so the model calls it right after the import
in the same `exec` block:

```pss
# tests/golden/pss/bench_a_actions.pss
            rdata = psslift_read_seq_get_rdata();
```

## Memory accesses

`<comp>_lift_imp` also implements the memory methods of pssc's
`pss_mem_if` (`read8` .. `write64`). The lifted model makes no memory
accesses yet, so each is a `uvm_fatal`.

## The host sequence and test

`<comp>_lift_host_seq` runs one export of the lifted model, `count` times:

1. takes the action to run from `export_name`, else from
   `+psslift.export=<action>` (an action of the model, such as
   `bus_agent_c::write_seq_a`);
2. loads the PSS image named by `+pssvm.img=<image.zbc>`;
3. adds the UVM listener, so the VM's errors are `uvm_error`s with id `PSSVM`;
4. creates the model's root over a new `<comp>_lift_imp` (override
   `new_imp()` to give it more);
5. traverses the export `count` times (set it, else `+psslift.count=<n>`,
   default 1), and sets `ok` from the VM's status; a failed run stops the
   loop.

It drives no items itself, so start it on a null sequencer:
`seq.start(null)`. `<comp>_lift_test` does that in `run_phase` with an
objection held, and reports a `uvm_error` when `ok` is clear. It extends
`uvm_test` unless you pass `--test-base`; name the package that declares
that base with `--test-import` so the test package imports it.

```bash
psslift uvm -f bench.f --comp bus_agent_c --test-base my_base_test --test-import my_test_pkg -o lifted
```

A run then needs only the plusargs:

```bash
+UVM_TESTNAME=bus_agent_c_lift_test +pssvm.img=build/bus_agent_c.zbc +psslift.export=bus_agent_c::write_seq_a
```

`flow.yaml` passes all three for you, with `+psslift.count=` and
`+pssvm.seed=` from its `count` and `seed` parameters: `dfm run -D count=20
run` runs the export 20 times. Its `root` parameter sets `+psslift.root=`
(empty: the lifted root). Its `test` parameter sets `+UVM_TESTNAME=`,
so a test of your own bench runs natively on the same build (`dfm run -D
test=my_test run`); a run whose parameters alone changed does not rebuild.
Its `pss` parameter adds PSS files to the lifted model, such as a scenario
of your own written against the lifted actions: `dfm run -D
pss=/path/to/scenario.pss -D export=my_comp_c::my_scenario_a run` (leave
`pss` out rather than set it empty).

Each run of the export within one simulation currently gets the same PSS
values: the VM seeds every top-level traversal alike. For other values, run
again with another seed: `dfm run -D seed=2 run`.

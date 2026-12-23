# The SV glue

`psslift uvm` writes, beside the PSS model, the SystemVerilog that connects
it to the bench (`<comp>` is the `--comp` name, or `<env>_c` with `--env`):

| File | What it holds |
|---|---|
| `<comp>_lift_glue_pkg.sv` | `<comp>_lift_imp`, which starts the bench's sequences for the PSS model, and `<comp>_lift_host_seq`, which runs the model |
| `<comp>_lift_test.svh` | `<comp>_lift_test`, a test that starts the host sequence |
| `<comp>_lift_test_pkg.sv` | the test in a package, for a flow to compile |

They are built on [pss-uvm-pkg](https://github.com/psstools/pss-uvm-pkg), the
UVM library for PSS: the import object is a `pss_uvm_imp` and the host
sequence a `pss_uvm_host_seq`, so what its user guide says about both holds
here too. They also need pssc's SV runtime and the `<comp>_rt_pkg.sv` that
`pssc sv-api` writes for the lifted model. The generated `flow.yaml` builds the
model with `pss_uvm_pkg.pss` and compiles all of this in order;
[`--pss-uvm`](cli.md#psslift-uvm) says where pss-uvm-pkg is.

The runtime is pssc's C engine, a DPI library with no Python in the simulator.
With `--engine py` it is pssc's Python VM instead: `flow.yaml` also compiles
pyhdl-if's `pyhdl_if.sv` first, links its library and puts pssc on the
simulation's `PYTHONPATH`, so pyhdl-if must be installed beside pssc. The
Python VM [cannot run a model lifted with `--env`](cli.md#the-python-engine).

## One task per lifted sequence

Each lifted sequence becomes a PSS action whose `exec body` calls an import
named after the class, with the handle of the component's UVM
component first and then each field the action randomized:

```pss
# tests/golden/pss/bench_a_actions.pss
    action write_seq_a : bus_base_seq_a {
        rand bit[32] wdata;
        exec body {
            psslift_write_seq(comp.component_h, base_addr, count, wdata);
        }
    }
```

The glue implements that import as a task of `<comp>_lift_imp`:

```systemverilog
# tests/golden/sv/bench_a_glue.sv
    virtual task psslift_write_seq(input chandle component_h, input bit [31:0] base_addr, input bit [31:0] count, input bit [31:0] wdata);
      bench_a::bus_sequencer seqr;
      bench_a::write_seq seq;
      uvm_sequence_base seq_base;  // a field named start hides seq.start
      seqr = pss_uvm_handle #(bench_a::bus_sequencer)::get(psslift_seqr(component_h, "", "write_seq"));
      if (seqr == null) return;  // the fatal is out; $finish may return
      seq = bench_a::write_seq::type_id::create({"psslift_", seqr.get_full_name(), "_write_seq"});
      if (!seq.randomize() with {
            base_addr == local::base_addr;
            count == local::count;
            wdata == local::wdata;
          }) begin
        `uvm_error("PSSLIFT", $sformatf("a constraint of write_seq refused the PSS values (base_addr='h%0h count='h%0h wdata='h%0h); see lift-report.md", base_addr, count, wdata))
        return;  // not started: its values are not PSS's
      end
      seq_base = seq;
      seq_base.start(seqr);
    endtask
```

- **`component_h` is the handle of a UVM component.** Every lifted component
  extends pss-uvm-pkg's `uvm_component_c`, which looks up the component its
  `fullname` names when the model is created and keeps the handle. The glue
  casts it to the sequence's `p_sequencer` type (or `uvm_sequencer_base` when
  it declares none); a component of the wrong type is a `uvm_fatal`.

  With `--env`, `comp` is the agent the action sits in (see
  [Component tree](rules.md#component-tree)), and `psslift_seqr` finds the
  sequencer below it by name:

  ```systemverilog
  seqr = pss_uvm_handle #(bench_a::bus_sequencer)::get(psslift_seqr(component_h, "seqr", "write_seq"));
  ```

  Each `fullname` is relative to the env given to `set_root()`. The host
  sequence gives it the env at `+psslift.root=<path>`, or the lifted one
  (`--root-inst`, here `uvm_test_top.env`) without that plusarg, so one lifted
  model runs on another instance of the same env. The root component's own
  `fullname` stays empty and its `component_h` null, which the glue takes as
  that env.

  Without `--env` there is one component and nothing sets its `fullname`: set
  it to the sequencer's path in PSS you add (`exec init_down` of a component
  that holds it, or of the component itself).

  An action placed in the root component because its sequence is unbound, or
  runs on more than one agent, and any action without `--env`, can instead get
  its sequencer from `psslift.toml`. An action whose sequence (or a base of
  it) has an entry passes `pss_uvm_find("<path>")` instead of
  `comp.component_h`, and `"*"` covers every such sequence:

  ```toml
  [sequencer]
  "*" = "uvm_test_top.env.agent.seqr"
  ```
- **A component the env did not create.** psslift gives a component created
  under a condition its name through `psslift_optional_s("<path>")`, a function
  of the import object that returns `""` when the env has no such component.
  The model is created all the same, and an action that runs on the missing
  component is a `uvm_fatal` naming its sequence. PSS does not know which
  components are missing: when you leave one out, constrain `comp` to one that
  exists. Any other `fullname` that finds nothing stops the model from being
  created.
- **The sequence comes from the factory**, so the bench's type overrides
  still apply.
- **Randomize is pinned.** Every value PSS chose is pinned with
  `field == local::field`, and the rest of the sequence's own constraints
  stay in force, lifted or not. When the bench's constraints refuse the PSS
  values (a residual the PSS model could not express, or a constraint that
  differs between the two), the task reports a `uvm_error` naming the class
  and the values, and does not start the sequence: after a failed `randomize`
  its fields hold values that neither PSS nor the bench chose. The action
  ends, its outputs read as 0, and the scenario goes on.
  Array elements and struct members are pinned one by one; enums compare as
  integers.
- **Settings are assigned.** A field that is not `rand` but that PSS can set
  (see [Settings](rules.md#actions)) is assigned before `randomize()`,
  so the sequence's constraints see its value. It is not pinned, and the
  `uvm_error` above does not list it. When PSS does not set it, the value
  passed is the SystemVerilog default:

  ```systemverilog
  seq.n_req = n_req;
  void'($cast(seq.gap, int'(gap)));  // an enum
  ```
- **Objects are created.** For an
  [object the sequence holds](rules.md#actions) the glue makes one with the
  factory, assigns its settings and randomizes it with the PSS values pinned,
  all before the sequence's own `randomize()`. When a constraint of the object
  refuses the values, the `uvm_error` names the object's class. What the
  object's `post_randomize` changes, stays changed; the report warns of a field
  that it writes:

  ```systemverilog
  psslift_obj_xfer = bench_b_seq_pkg::dma_xfer::type_id::create("xfer");
  seq.xfer = psslift_obj_xfer;
  psslift_obj_xfer.num_ch = xfer_num_ch;
  if (!psslift_obj_xfer.randomize() with { ch == local::xfer_ch; ... })
  ```
- **Fields that cannot be passed** (wider than 64 bits, `protected` or `local`, strings, queues) are
  left to the sequence's own randomize; the [lift report](report.md) lists
  each one.

A sequence with more fields than one import can carry gets
`psslift_<cls>_args<k>` imports that store values in the imp until the
`psslift_<cls>` call that starts it. The first returns an id of this set of
values, which the later calls pass on as `psslift_args`.

## Output fields

A public field the sequence sets in its body (`rdata` of a read) comes back
through a getter, `psslift_<cls>_get_<field>()`; in SV it is a task with the
value as its output `status`, as pssc declares it. For such a sequence the
`psslift_<cls>` import returns an id of the run it made, and the getter
reads the sequence of that run:

```pss
# tests/golden/pss/bench_a_actions.pss
            bit[64] psslift_seq = psslift_read_seq(comp.component_h, addr);
            rdata = psslift_read_seq_get_rdata(psslift_seq);
```

The getter of the last output also drops the sequence, so an id is good for
one round of getters. A later call, or an unknown id, is a `uvm_error`.

Because of these ids, runs of one sequence may overlap, on one sequencer or
on several: each keeps its own inputs and results.

To make actions overlap, put them in a PSS `parallel`; if they must not share
something, such as a DMA channel, give each its own with a [PSS
resource](rules.md#resources-of-your-own). UVM's arbitration, and
`lock()` or `grab()` in a sequence, then decide the order of their items. Two
actions started from SystemVerilog on one model, such as two host sequences
that share `pss`, overlap in the same way. Each works on a PSS state of its
own, so a PSS resource does not keep them apart: only a `parallel` in one
action does that.

## Memory accesses

The lifted model makes no memory accesses yet. PSS you add to it may:
`<comp>_lift_imp` sends them through pss-uvm-pkg's router, to the register
block, bus or backend you name with `use_reg_block()`, `use_bus()` or
`add_backend()` on the import object. Override `new_imp()` of the host
sequence to do that; an access that nothing takes is a `uvm_fatal`.

## The host sequence and test

`<comp>_lift_host_seq` runs one export of the lifted model, `count` times:

1. takes the action to run from `action`, else from
   `+psslift.export=<action>` (an action of the model, such as
   `bus_agent_c::write_seq_a`);
2. calls `new_model()`, unless you have set `pss` to a model of your own. That
   makes the import object (override `new_imp()` to give it more), gives it
   the env to run in (with `--env`: `root_inst`, else `+psslift.root=`, else
   the lifted env), loads the PSS image named by `+pssvm.img=<image.zbc>` and
   creates the model. An env that does not exist is a `uvm_fatal`;
3. runs the action `count` times (set it, else `+psslift.count=<n>`,
   default 1). A PSS failure is a `uvm_error` with id `PSSVM`, is kept in
   `failures`, and stops the loop.

`passed()` is the verdict: the run finished and `failures` is empty.

It drives no items itself, so start it on a null sequencer:
`seq.start(null)`. `<comp>_lift_test` does that in `run_phase` with an
objection held, and reports a `uvm_error` unless `passed()`. It extends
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
`pss` out rather than set it empty). Every run compiles the PSS files again
(seconds), so an edit of the scenario or of the lifted model takes effect on
the next run. With Verilator, the simulator is rebuilt only if the edit
changes the SV API of the model, such as its exported actions or imports.

Each run of the export within one simulation gets its own PSS values, and the
same `seed` gives the same series of them again. For another series, use
another seed: `dfm run -D seed=2 run`. The `seed` parameter also
seeds the simulator (Verilator: `+verilator+seed+`), because a sequence's
`body()` makes choices the VM never sees: a `randcase`, or the `randomize`
of an item. `+pssvm.seed=` alone would repeat those in every run.

### Build options

If your own flow builds the bench with extra simulator options, give psslift the
same ones with `--build-arg`, written with `=` because they start with a dash.
For example, Verilator turns the `parallel_case` and `full_case` comments of
older RTL into assertions, which can stop the simulation at time 0, before reset:

```bash
psslift uvm -f bench.f --env my_env --build-arg=--no-assert-case -o lifted
```

### Setup and cleanup

The generated `run_phase` starts the PSS action at time 0 and does not call
`super.run_phase`. If your bench has to wait for reset first, or needs an
interrupt service running beside the scenario, pass those statements with
`--test-before` and `--test-after`. They run in the generated `run_phase`, with
the objection held, and can use every member of the test base:

```bash
psslift uvm -f bench.f --env my_env --test-base my_base_test --test-import my_test_pkg \
    --test-before 'vif.wait_released()' --test-before 'start_isr()' \
    --test-after 'stop_isr()' -o lifted
```

A `--test-after` statement also runs when the PSS action failed.

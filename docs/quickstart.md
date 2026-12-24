# Quickstart

This page lifts the dual-port RAM example in `examples/dpram` with
`psslift uvm`, and runs a lifted sequence on it under Verilator. The
example's walkthrough, `examples/dpram/README.md`, does the same steps
through `dfm run` tasks; this page shows the `psslift` command those
tasks run.

## Install

psslift is not on PyPI yet. This page uses a checkout, set up with
[ivpm](https://github.com/fvutils/ivpm) and
[uv](https://docs.astral.sh/uv/). It needs Python 3.12: pyhdl-if, one of the
packages it installs, has no wheel for a later one.

```bash
git clone https://github.com/psstools/psslift
cd psslift
UV_PYTHON=3.12 ivpm update -a
uv pip install -p packages/python --no-deps -e .
```

The third command makes a virtual environment in `packages/python`, with pssc
checked out in `packages/pssc`, the Accellera UVM library in
`packages/uvm/src`, and Verilator in `packages/verilator`; it takes a few
minutes and about 1 GB. The last one adds the `psslift` command. The runs below
need both `bin` directories on `PATH`:

```bash
export PATH=$PWD/packages/python/bin:$PWD/packages/verilator/bin:$PATH
```

### Without a checkout

To lift a bench of your own, psslift and pssc are enough:

```bash
pip install "psslift @ git+https://github.com/psstools/psslift" pssc
git clone https://github.com/psstools/pss-uvm-pkg
psslift uvm -f bench.f --uvm /path/to/uvm/src --env my_env --pss-uvm pss-uvm-pkg -o lifted
```

`--uvm` names the `src` directory of your UVM library. To run the result with
the generated `flow.yaml` you also need Verilator and dv-flow (`dfm`), which
the checkout brings.

## The bench

The bench has two agents, one per RAM port, under `dpram_env`, and a
scoreboard that checks every read. Its sequences' fields and constraints
are what psslift lifts:

```systemverilog
# examples/dpram/tb/dpram_tb_pkg.sv
  class write_seq extends uvm_sequence #(dpram_item);
    rand bit [9:0]  waddr;
    rand bit [31:0] wdata;
    rand bit [3:0]  wbe;
    `uvm_object_utils(write_seq)
    constraint c_waddr { waddr[1:0] == 0; }
    constraint c_wbe   { wbe != 0; }
    function new(string name = "write_seq"); super.new(name); endfunction
    virtual task body();
      `uvm_do_with(req, { we == 1; addr == waddr; data == wdata; be == wbe; })
    endtask
  endclass
```

## Lift

`--env dpram_env` names the env whose component tree becomes the PSS
root, `dpram_env_c`; its instance path is `uvm_test_top.env` (change it
with `--root-inst`). psslift finds which sequencer each sequence starts on
from the bench itself; a `psslift.toml` is only needed for what it cannot
find, and the report says when.

```bash
cd examples/dpram
psslift uvm -f dpram.f --env dpram_env --top dpram_tb_top \
    --test-base dpram_tb_pkg::dpram_base_test --test-import dpram_tb_pkg \
    -o out
```

It prints one line:

```text
psslift uvm: 6 actions, 0 errors, 0 warnings; see out/lift-report.md
```

Every sequence of this bench lifts. A bench with parts that do not lift
still gets its model; [the report](report.md) lists each refused part with
its source line. `out` now holds:

| file | what |
|---|---|
| `dpram_env_c_lift.pss` | the PSS model: the env's components, one action per sequence in the agent it runs on |
| `dpram_env_c_lift_glue_pkg.sv` | the SV tasks that start each sequence with PSS values ([glue](glue.md)) |
| `dpram_env_c_lift_test.svh`, `dpram_env_c_lift_test_pkg.sv` | a UVM test, derived from `--test-base`, that runs the export |
| `flow.yaml` | a dv-flow flow that builds and runs it all |
| `lift-report.md`, `lift-report.json` | the [lift report](report.md) |
| `psslift.toml.suggested` | settings that would clear some report rows |

`write_seq` becomes an action with the same fields and constraints, whose
body starts the sequence through the glue:

```pss
# tests/golden/examples/dpram/dpram_env_c_lift.pss
    action write_seq_a {
        rand bit[10] waddr;
        rand bit[32] wdata;
        rand bit[4]  wbe;
        constraint c_waddr { waddr[1:0] == 0; }
        constraint c_wbe { wbe != 0; }
        exec body {
            psslift_write_seq(comp.component_h, waddr, wdata, wbe);
        }
    }
```

## Run

In `out`, run the flow's `run` task; `-D export=` names the lifted action
and `-D count=5` runs it five times:

```bash
cd out
dfm run -D export=dpram_env_c::vseq_fill_check_a -D count=5 run
```

The first run builds pssc's image, the SV API and the Verilator model, which
takes one to two minutes and a few GB of memory. A rerun with a new `count`,
`seed` or `test` only reruns the simulation (seconds).
The flow's parameters are:

| parameter | default | what |
|---|---|---|
| `export` | the `--export` action, if any | the lifted action to run |
| `count` | 1 | how many times to run it |
| `seed` | 1 | the seed of the PSS solver and of the simulator's own randomization (with Verilator, 0 picks a random simulator seed) |
| `root` | the lifted env | the UVM path of another instance of the env to run in |
| `test` | `dpram_env_c_lift_test` | the UVM test; a bench test runs the bench natively |
| `pss` | none | more PSS files to compile with the model, such as a scenario |

## Check the result

**dfm exits 0 even when the simulation ends in `UVM_FATAL`.** Read the
simulation log, `rundir/dpram_env_c_lift.run/sim.log`:

```text
UVM_INFO .../dpram_tb_pkg.sv(165) @ 415: uvm_test_top.env.sb [SB_REPORT] 20 writes, 20 reads checked, 0 mismatches
...
UVM_ERROR :    0
UVM_FATAL :    0
```

A passing run ends with `0 mismatches` from the bench's own scoreboard and
no errors; how many writes and reads there are depends on the values the solver
picks. An error to look for is `PSSLIFT`: the sequence's own SV
constraints refused the values the PSS model picked, so the lifted model
allows something the bench does not. The message names the values and
the sequence.

## Next

- The dpram walkthrough, `examples/dpram/README.md`: a new scenario
  written in PSS against the lifted model.
- [Examples](examples.md): every example and what it shows.
- [Rules](rules.md): how SV types and constraints map to PSS.
- [Glue](glue.md): what the generated SV does with the PSS values.
- [CLI](cli.md): every `psslift uvm` option.

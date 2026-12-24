# Command line

```bash
psslift --help
psslift --version
```

`psslift uvm` is the command that lifts a bench. `observe` and `explore` are
listed by `--help` but are not built yet: they only print a message and exit
with status 2.

Every subcommand reads a bench the same way:

| Option | Meaning |
|---|---|
| `FILE ...` | SystemVerilog source files |
| `-f FILELIST` | source files and options (`+incdir+`, `+define+`, and those below) |
| `--uvm PATH` | the UVM library source tree (default `packages/uvm/src`) |
| `--keep-going` | report errors in the SystemVerilog as warnings and lift what remains; syntax errors and missing files still stop |
| `--config TOML` | `psslift.toml` with names and choices (default `./psslift.toml`); a file that does not exist is ignored without a message |

A filelist can also hold `+1364-2001ext+v` (or another IEEE 1364 or 1800
version), which reserves only that version's keywords in `.v` files, and
`--timescale 1ns/1ps`, for design elements that set none (that is also the
default). `psslift uvm` passes both on to Verilator in `flow.yaml`; for another
`--sim` it warns, and you give that simulator's options with `--build-arg`.
Other options are ignored, each with a warning row.

slang is stricter than some simulators: it refuses, for example, a covergroup
bin named `stop`, or a name that reaches a package only through another
package's import. If your simulator accepts the bench, use `--keep-going`. Each
error stays in the report as a warning with its location, and a constraint that
contains one is left to SV.

## `psslift uvm`

Lift a UVM bench into PSS and SV glue.

```bash
psslift uvm -f bench.f --uvm packages/uvm/src --env bench_a_env --out lifted
```

| Option | Meaning |
|---|---|
| `-o DIR`, `--out DIR` | where the outputs go (default `psslift-out`) |
| `--comp NAME` | without `--env`, the one PSS component that holds the actions; every output is named after it (default `lift_c`) |
| `--top MODULE` | a top module for `flow.yaml`; repeat for several (default: the bench's top modules) |
| `--export ACTION` | the action `flow.yaml` runs, such as `bus_agent_c::write_seq_a`; a lifted SV class (`bench_a_tb::vseq_mix`) names its action |
| `--test-base CLASS` | the class the generated test extends (default `uvm_test`) |
| `--test-import PKG` | a package the test package imports; repeat for several |
| `--test-before STMT`, `--test-after STMT` | an SV statement the generated test runs before or after the PSS action ([setup and cleanup](glue.md#setup-and-cleanup)); repeat for several, in order |
| `--sim SIM` | the dv-flow simulator `flow.yaml` uses (default `vlt`, Verilator) |
| `--build-arg=ARG` | an option for the simulator's build, passed on in `flow.yaml`; repeat for several ([an example](glue.md#build-options)) |
| `--engine {c,py}` | the PSS engine in the simulation: `c` (default), pssc's C engine over DPI-C, with no Python in the simulator, or `py`, pssc's Python VM over pyhdl-if ([limits](#the-python-engine)) |
| `--pss-uvm DIR` | the [pss-uvm-pkg](https://github.com/psstools/pss-uvm-pkg) source tree `flow.yaml` compiles (default: `$PSS_UVM`, else `packages/pss-uvm-pkg` in the current directory or one above it, else in psslift's own checkout) |
| `--activities` | lift a sequence that only starts other sequences to a PSS activity of their actions, instead of one action that runs its body in SV ([virtual sequences](rules.md#virtual-sequences)); `activities = true` in `psslift.toml` does the same |
| `--strict` | exit 1 when the report has a `constraint` or `body` row to answer |
| `--env CLASS` | the env (or test) whose component tree becomes the PSS root, `<env>_c`; each action goes in the component of the agent it runs on, and every output is named after the root |
| `--root-inst PATH` | the UVM instance path of `--env` (default `uvm_test_top.env`) |

It writes, in `DIR`:

| File | What it is |
|---|---|
| `<comp>_lift.pss` | the lifted actions ([rules](rules.md)) |
| `<comp>_lift_glue_pkg.sv`, `<comp>_lift_test.svh`, `<comp>_lift_test_pkg.sv` | the [SV glue](glue.md), host sequence and test |
| `flow.yaml` | a dv-flow flow that builds the PSS image and runs the test |
| `lift-report.json`, `lift-report.md`, `psslift.toml.suggested` | the [lift report](report.md) |

`flow.yaml` is left out, with a message, when the bench has no top module
and no `--top` is given, when pss-uvm-pkg is not found, or when pssc (or, with
`--engine py`, pyhdl-if) is not installed to name its runtime.
`psslift.toml` is read from the current directory unless `--config` names
another; source locations in the outputs are relative to the current
directory.

Exit status: 0 when the outputs are written; 1 when the bench does not
elaborate (only the report is written), `psslift.toml` is not valid, `--env`
names a class the bench does not have, or `--strict` finds rows to answer; 2
when an option is not known or no command is given.

### The Python engine

`--engine py` cannot run a model lifted with `--env`, and `psslift uvm` prints
a warning when given both. The outputs are still written.

- No import can be called while the model is built. A component that sets the
  `fullname` of a `uvm_component_c`, as every lifted env does for its agents,
  or that reads `pss_uvm_cfg_int_s` in `init_down`, stops with
  `construct-yield`, and the model is not created.
- Without `--env`, a lifted model can run when every sequence it starts has a
  `[sequencer]` path in `psslift.toml` and nothing sets a `fullname`.
- The UVM verbosity does not decide which PSS messages are shown.

# psslift on pss-uvm-pkg, and the bench-up bench style

Status: plan, 2026-12-23. Working plan and status note for this packet: update
§1 as each step lands, so a fresh session can continue from this file alone.
Background: `docs/design/psslift-design.md` (what), `psslift-impl-plan.md`
(steps P0-P5, X1). This plan takes over P4 and P5 from that one.

## 0. Goals (owner, 2026-12-23)

1. What psslift generates is built on the constructs of **pss-uvm-pkg**
   (`packages/pss-uvm-pkg`), not on psslift's own equivalents.
2. psslift supports the **style of bench** in
   `/packets/pss-hands-on/pss-bench-up-setup` ("bench-up", a UVM bench for the
   OpenCores wb_dma core).

§2 and §3 were read from source on 2026-12-23; the "Today"
column of §3 was confirmed in Q0 (§5.3).

### 0.1 Owner decisions (2026-12-23, after the plan was written)

These win over anything below that says otherwise.

1. **Every sequence, virtual or not, lifts at its boundary to one leaf action**
   (its rand variables, constraints and so on); its body runs in SV. A body with
   register accesses, clock waits or event waits is the normal result, not a
   refusal or a warning; report it at most as information.
2. **Q4 and Q5 are deferred**, not part of this packet. Do not build them. The
   order is Q0, Q1, Q2, Q3, Q6. The effort goes into the boundary: descriptor
   objects held by a handle, non-rand knobs, residual constraints, the `env`
   handle, start on `null`.
3. **Lifting virtual sequences to activities (P3a) becomes opt-in**, by a CLI
   option / `psslift.toml` setting. Keep it working and keep its tests, run with
   the option on. Do not extend it. Run-time forks are not recognised.
4. **Report:** a virtual sequence lifted as a leaf gets an informational row:
   PSS does not know what else its body may use (such as DMA channels), so
   running it in parallel with other actions may conflict. Do not list
   sequencers as conflicts.
5. **Sequencer scheduling is left to UVM.** No `resource seqr_r`, no
   `pool [1] seqr_r` or its bind, no `lock seqr_r`, in the opt-in activity output
   either, and no option to bring them back. Parallel actions on one agent are
   legal PSS; UVM arbitration, lock/grab and priorities decide the order.
   Resource pools a user writes by hand are not affected.
6. **Simulation test for 5** (in Q1/Q2, early): two lifted actions in parallel on
   one sequencer overlap in time (the second sequence starts before the first
   ends) and both complete; include a sequence that uses `lock()` or `grab()`.
   Test two cases: branches of a PSS `parallel` on one component (from source,
   should overlap: `packages/pssc/docs/design/pssvm-plan.md`, ruling 2026-11-26;
   `_drive` in `packages/pssc/src/pssc/pssvm.py`; `zsp_rt_bc_common.svh`), and
   separate traversals started concurrently from SV (from source, one active per
   VM, the next waits in a FIFO:
   `packages/zuspec-be-bc/src/zuspec/be/bc/interp/host.py`). If either takes
   turns, the fix belongs in pssc's pssvm and its zuspec base, not in
   pss-uvm-pkg or psslift: put a reproducer in §7 with plain pssc/pssvm and no
   UVM or psslift if possible, for engines `py` and `c`, naming the code that
   serializes, and tell the owner. Do not edit those packages here.
7. **Q6's new PSS scenario** replaces `wb_dma_parallel_vseq`: transfers in
   parallel from the lifted transfer action, on distinct channels through a PSS
   resource pool written by hand in the scenario (psslift does not infer it).
   `wb_dma_parallel_vseq` itself also runs, as a leaf action.
8. The default output of `examples/dpram` and Bench A changes. Regenerate those
   goldens in the same change and review the diff; update the dpram README,
   `docs/quickstart.md`, `docs/rules.md`; check that
   `examples/dpram/scenario.pss` still works against the leaf actions.
9. **The C engine is the default** (`--engine c`); running Python in the
   simulation was a temporary patch. `--engine py` stays, with the limits of
   §5.4.

## 1. Status

| Step | Deliverable | Status |
|---|---|---|
| Q0 | Baseline test results; static lift of bench-up; gap table (§5) | done |
| Q1 | Glue, host sequence, test and flow on pss-uvm-pkg | done |
| Q2 | Lifted components are `uvm_component_c`; handles replace `inst` strings | done |
| Q2b | Leaf by default, activities opt-in, no sequencer resource, parallel test (§0.1) | done |
| Q3 | Fixture bench B; bench-up sequence idioms | done; the gaps of §5.3 are closed, or refused with a report row |
| Q4 | Register model to PSS register groups (was P4) | deferred (owner, §0.1) |
| Q5 | Register-level bodies to `exec body` (was P5) | deferred (owner, §0.1) |
| Q6 | bench-up lifted and run end to end; docs | done (§5.5) |

Log (newest first):

- 2026-12-23: Q6 done. The lifted wb_dma bench runs software, handshake,
  configure-and-stop, `wb_dma_parallel_vseq` and channel-pool scenarios from
  PSS, with its scoreboard active and clean (§5.5). The style has a page,
  `docs/virtual-sequence-benches.md`.
- 2026-12-23: Q3 done. Bench B (`tests/fixtures/bench_b`) has the idioms of §3.
  Every lifted action of it runs in simulation, and a constraint removed from
  the lifted PSS is caught.
- 2026-12-23: Q2. Components extend `uvm_component_c`, imports take
  `component_h` (§2, marked "done"). A component the env creates under a
  condition may be missing (`psslift_optional_s`); simulated. `--engine py`
  stops with `construct-yield` on a lifted env (run on Bench A, as §5.4
  predicted), and `psslift uvm` warns about it.
- 2026-12-23: Q1, glue and flow on pss-uvm-pkg (§2, marked "done"); C engine
  the default (§0.1 item 9); `psslift_pkg.sv` deleted. One pssc defect: §7.
- 2026-12-23: Q1, engine check. Both engines run a lifted model; only `c` runs
  all of pss-uvm-pkg (§5.4). Changing the default is put to the owner.
- 2026-12-23: Q1, first part. Getters are tasks with an `output status`, as
  pssc 0.8.0 declares them; only public members are outputs; sequences start
  through a `uvm_sequence_base` handle. The four baseline failures of §5.2 and
  items 4 and 5 of §5.3 are closed.
- 2026-12-23: Q0 done. The frontend reads bench-up (`+1364-2001ext+v`,
  `--timescale`, `--keep-going`); 15 of its 16 sequence classes lift, with the
  gaps listed in §5.3. The simulation baseline is complete (§5.2).
- 2026-12-23: owner decisions recorded (§0.1). Q0 started: environment repaired,
  non-sim suite and part of the sim suite run, bench-up copied and tried (§5).
- 2026-12-23: plan written. `ivpm.yaml` has pss-uvm-pkg in the `use` dep-set.

## 2. Goal 1: what maps to what

Read `packages/pss-uvm-pkg/docs/user-guide.md` first; its example
(`tests/bench/example.pss`, `example_pkg.sv`) is the target shape.

| psslift today | On pss-uvm-pkg |
|---|---|
| `<root>_lift_imp extends <root>_imp_base #(uvm_object)` | extends `pss_uvm_imp #(<root>_imp_base #(uvm_object))` (done) |
| `string inst` per component, set by the root's `init_down`, passed to every import | component extends `uvm_component_c`; parent sets `fullname`; imports take `chandle` (`comp.component_h`) (done) |
| `psslift_find #(T)::at(path)` | `pss_uvm_handle #(T)::get(handle)` (done) |
| `psslift_root::map`, `+psslift.root=` | `imp.set_root(env)`, with `fullname` relative to it. Keep the plusarg working: it selects the component given to `set_root` (done) |
| `read8`..`write64` stubs that `uvm_fatal` | the router in `pss_uvm_imp` (`use_reg_block`, `use_bus`, `add_backend`) (done) |
| generated `<root>_lift_host_seq` body (load, listener, create, traverse) | `pss_uvm_load` and `pss_uvm_host_seq #(<root>_exp_if)`; keep `+psslift.export=` and `+psslift.count=` (done) |
| `src/psslift/share/sv/psslift_pkg.sv` | removed (done) |

Known traps:

- **Engine.** (Settled: §0.1 item 9.) `psslift uvm --engine` defaulted to `py`
  (pyvm; owner decision of 2026-12-02). pss-uvm-pkg is tested with Verilator and pssc's **C engine
  only**. Try `py` in Q1. If it does not work, find out why; changing the
  default is the owner's decision, so ask, with the evidence, and go on with
  `--engine c` meanwhile. (Tried: §5.4.)
- **Handle of the root itself.** `pss_uvm_find_s("")` is fatal (an empty path
  finds nothing) and `uvm_component_c` leaves `component_h` null when
  `fullname` is empty. A lifted root env that needs its own handle must use the
  full name, or the glue uses `get_root()`.
- **Model creation time.** The root must be created when the UVM components
  exist: `end_of_elaboration_phase` or later. Lookups run inside `create`.
- **`init_up`.** `uvm_component_c` does its lookup in `exec init_up`. Check
  what pssc does when a derived component has its own `init_up` before
  generating one.
- **Finding the package.** The generated flow and CLI must locate pss-uvm-pkg's
  `src/pss` and `src/sv` for a user, not only in this checkout. It is not a
  Python package today. (Done: `--pss-uvm`, `$PSS_UVM`, then
  `packages/pss-uvm-pkg`; `docs/cli.md`.)

## 3. Goal 2: the bench-up style

Reference tree, **read-only**:
`/packets/pss-hands-on/pss-bench-up-setup`. HEAD on 2026-12-23 is `9549ae1`,
14 commits ahead of its GitHub remote, with 58 more files modified and not
committed. So it cannot be an ivpm dependency yet, and it may change. Never
build in it: work on a copy outside this repo's tracked files, and record which
state was copied. Its `docs/bench-design.md` §4 and §7 explain the bench.

What it does that the dpram example and Bench A mostly do not:

| Idiom | Where | Today (Q0, §5.3) | Direction |
|---|---|---|---|
| Virtual sequences started on `null`, reaching the bench through an `env` handle set by the caller or `pre_body` | `bench/seq/wb_dma_vseq_base.svh` | lifted into the root component; "no sequencer" row; the glue starts it on the env path and does not set `env` | the action belongs to the component of the class `env` points at; the glue sets `env` from the handle |
| Randomness in a descriptor object (`wb_dma_xfer`, a `uvm_object`) held by a **non-rand** handle of the sequence | `bench/seq/wb_dma_xfer.svh`, `wb_dma_xfer_seq.svh` | only `rand` handles get a §6.2 row; a non-rand handle such as `xfer` is dropped without a row | lift the descriptor's `rand` fields and constraints into the action or a struct; the glue creates it, pins it with `randomize() with`, assigns the handle |
| Constraints that depend on non-rand state, `pre_randomize`, `post_randomize`, `constraint_mode` | same; `wb_dma_parallel_vseq.svh` | non-rand members, `constraint_mode` and array sizes: residual with rows. The field is still pinned by PSS (§5.3 item 3). The descriptor itself is not read, so its hooks are not either | what cannot be lifted stays a residual constraint with a report row. `post_randomize` changing a pinned value must be detected and reported |
| Knobs that are non-rand sequence fields with defaults (`stop_after`, `poll_clks`, ...) | `wb_dma_xfer_seq.svh` | dropped without a row | action inputs with the SV default |
| Number of children known only at run time: `foreach` with `fork ... join_none`, then `wait fork` | `wb_dma_parallel_vseq.svh` | falls back to a leaf | a leaf action like any other (§0.1) |
| `unique` channel choice written by hand | same | residual: `chs` is a dynamic array, which has no PSS type | lift the constraint if the array gets a bounded form. Do **not** invent a PSS resource pool: that is lab 3 of the series. The report may suggest it |
| Register access through the RAL (`reg_wr(rg, v)` wrappers, `rg.write(...)`); generated `uvm_reg_block` with register banks | `wb_dma_ch_cfg_seq.svh`, `wb_dma_stop_seq.svh`; the RAL comes from PeakRDL (`bench/rdl`) | leaf, no row | leaf; the body stays in SV |
| `uvm_event_pool` completion, ISR sequence forked by the test | `wb_dma_isr_vseq.svh` | leaf; no row says that it runs until stopped | leaf; the body stays in SV |
| Clock waits (`clks(n)`) | `wb_dma_vseq_base.svh` | leaf | leaf; the body stays in SV |
| Configuration object in `uvm_config_db` (`wb_dma_dut_cfg`) | `bench/env/wb_dma_env.svh` | not read; the report's "cannot see" section says so | integers PSS needs go through `publish_int` and `pss_uvm_cfg_int_s` |
| Stimulus logic in the tests; test classes several levels deep | `bench/tests/` | P3b, todo | out of scope unless Q6 needs it; the lifted test extends `wb_dma_base_test` |
| Item sequences with `start_item`, `randomize() with`, `finish_item` on a real sequencer | `bench/agents/hs/*_seq.svh` | lifted, placed in `wb_dma_hs_agent_c`; the `rand` item handles are refused (§6.2) | first to make work |
| Parameterised VIP agents from another package (`fwvip_wb_initiator`), arrays of components (`m_pt[2]`) | `bench/env/wb_dma_env.svh` | `m_host0`, `m_host1`, `m_mon_s0`, `m_hs` lifted; `m_pt[2]` is not (created in a loop), with a row | component tree must survive them |

"Support the style" means a bench written this way lifts to a useful model with
an accurate report. It does not mean zero refusals: `wb_dma_xfer_seq`'s body
(allocation, backdoor fill, watchdogs) should stay SV and run as one leaf action
whose fields PSS chooses.

## 4. Steps

Each step: tests first where practical, docs in the same change, §1 and the log
updated, one or more local commits.

**Q0 Baseline and scout.** Run the existing suite and record the result here.
Lift bench-up statically from a copy (its file list can be taken from its dfm
flow). Fill §5: report rows counted by rule, each §3 *expected* and `?`
replaced by fact. Correct §3 and the order of Q3-Q5 if the facts say so.
*Exit:* §5 filled; baseline failures, if any, listed as pre-existing.

**Q1 Glue on pss-uvm-pkg.** The SV side of §2: import object, host sequence,
test, `flow_writer`, CLI. Bench A and dpram must still pass in simulation.
*Exit:* no generated file imports `psslift_pkg`; goldens regenerated in the same
change with the diff reviewed; engine question answered.

**Q2 Components on `uvm_component_c`.** The PSS side of §2: `fullname` and
`component_h` replace `inst`; imports take a `chandle`. Delete `psslift_pkg.sv`.
Update `docs/glue.md`, `docs/rules.md`, the design §6.5 and §7, and
`examples/dpram/scenario.pss` if it is affected.
*Exit:* `grep -rn psslift_find src examples tests` finds nothing; dpram and
Bench A simulations pass, including two instances of one agent class and
`+psslift.root=`.

**Q2b Leaf actions by default (§0.1, items 1, 3-6, 8).** Also amend the design
(6.4, 6.6, 6.7, 6.8) and `docs/rules.md` for §0.1.
*Exit:* default output has one leaf action per sequence and no sequencer
resource; P3a's tests pass with the option on; the overlap test passes, or §7
has the reproducer.

**Q3 Fixture bench B and the sequence idioms.** `tests/fixtures/bench_b`: a
small bench in the bench-up style (its own DUT stub or register file, one RAL
block, a descriptor object, `env`-handle virtual sequences, a run-time fork, an
event and an ISR sequence; its RAL block and register-writing sequences prove
that they lift at the boundary like any other). CI cannot see the reference tree, so every idiom is
proven here. Then implement the §3 rows that are not register work.
*Exit:* each row is lifted, or refused with a located reason, with a test;
lifted runs pass the bench's own checks; a constraint removed from the lifted
PSS is caught, as for Bench A.

**Q4 Register model (deferred, §0.1; not in this packet).** Design §6.7. The PSS shape must satisfy pssc's
`reg_layout.py`. Accesses go through `pss_uvm_imp`'s router; psslift generates
no memory adapter. Input must include PeakRDL-uvm output, which bench-up uses.
*Exit:* offsets, widths and access checked against the RAL for bench B and
against the generated wb_dma RAL; PSS register accesses appear on the bus in
simulation and the RAL mirror stays correct.

**Q5 Register-level bodies (deferred, §0.1; not in this packet).** Design §6.8, plus wrappers such as
`reg_wr(rg, v)`, clock waits and event waits as in §3. Anything else keeps the
body in SV as a leaf.
*Exit:* bench B's config and stop sequences run as `exec body` with the same
register trace as native; `wb_dma_ch_cfg_seq` and `wb_dma_stop_seq` lift, or
their refusals are explained in §5.

**Q6 bench-up end to end.** From a copy: lift, build, run at least
`wb_dma_xfer_seq` (software mode), one handshake sequence and
`wb_dma_parallel_vseq` as PSS exports over several seeds, all as leaf
actions (`wb_dma_ch_cfg_seq` and `wb_dma_stop_seq` lift too); add the
channel-pool scenario of §0.1 item 7. The bench's scoreboard and reference
model must report no errors, and must be shown to be active in those runs.
Write a docs page for the style, and update the README and `docs/rules.md`.
*Exit:* the above passes, with commands and results recorded in §5. Do not
vendor bench-up into this repo; propose how it becomes an example once its
commits are on GitHub.

## 5. Findings

### 5.1 Environment (Q0)

`ivpm update` had died partway through: pssc, dv-solve and most of the zuspec
set were not installed in the venv, so tests that need pssc were *skipped* and
an early run looked clean. Repaired with
`uv pip install --python packages/python/bin/python --no-deps -e <pkg>` for
dv-solve, zuspec-{ir-core,rt-core,solver,rt-eng,be-bc,be-py,be-sw,be-sv},
dv-flow-mgr, dv-flow-libhdlsim and pssc, in that order. `pssc --version`: 0.8.0.
covsight, svdep, the sphinx extensions and zuspec-dataclasses/-synth from
ivpm's list were left as they were (not checked).

### 5.2 Baseline (Q0, no source changed)

- `-m "not sim"`: 284 passed, 4 failed, 0 skipped, about 10 s. The four are
  pre-existing: `tests/lift/test_actions.py::test_pssc_builds_api` (all three
  cases) and `tests/lift/test_sv_writer.py::test_glue_elaborates[bench_a_glue]`.
  One cause: for `import target function T f()`, pssc 0.8.0's SV API declares
  `task f(output T status)`; psslift's glue and tests expect a function
  returning `T` (`psslift_read_seq_get_rdata`). Fixed in Q1.
- `-m sim`: all pass: `test_dpram_vlt.py` 8, `test_bench_a_vlt.py` 13,
  `test_dpram_readme.py` 2. About 2 minutes for each simulation that is built,
  so run them a few at a time.

### 5.3 bench-up static lift (Q0)

The copy is `build/bench-up` (git-ignored): `COPIED_FROM` records HEAD, status
and the diff's hash; `bench-A.f` is the file list for configuration A, taken
from the reference tree's `build.f`; `ral/<cfg>/` has the generated RAL. Lift it
there with

    python -m psslift uvm --keep-going -f bench-A.f --uvm <repo>/packages/uvm/src \
      --env wb_dma_env_pkg::wb_dma_env --root-inst uvm_test_top.env --engine c -o lift-A

**Elaboration.** 102 slang errors before. Now `+1364-2001ext+v` is honoured (the
RTL has a port named `int`), a default timescale is passed, and variables may be
used before declaration. 56 errors are left, all in code Verilator accepts: 52
in `bench/tests` (45 are names that the package uses without importing
`wb_dma_cfg_pkg` or `wb_dma_ral_pkg`), 4 in the env and sequences:

- `wb_dma_coverage.svh:124,235`: bins named `stop`, a built-in covergroup method;
- `wb_dma_coverage.svh:1230`: `flush` is protected, public in its base;
- `wb_dma_xfer_seq.svh:116`: `cfg.start(null)`, where `wb_dma_ch_cfg_seq` has a
  field `bit start` that hides the task `start`.

`--keep-going` (opt-in) reports semantic errors as warning rows and lifts the
rest; a constraint block containing one is residual.

**Result.** 16 sequence classes: 15 lifted, all as leaves, 1 not (reactive
`fwvip_wb_target_seq`). `pssc build` accepts the PSS. The glue has not been
compiled. 13 error and 78 warning rows:

| Rows | Severity | Rule |
|---|---|---|
| 56 | warning | slang errors kept by `--keep-going` |
| 8 | warning | component tree: created in a loop or conditionally, or name not a literal (`m_pt`, `hist`, `chm`, `m_hs`'s two) |
| 11 | warning | no sequencer found: the 10 `wb_dma_vseq_base` classes and `fwvip_wb_target_seq` |
| 3 | warning | body: 1 reactive, 2 not in the activities table |
| 5 | error | §6.2 type: 4 class handles, 1 dynamic array |
| 8 | error | §6.3 constraint: 3 non-rand member, 2 `chs` has no PSS type, 2 `constraint_mode`, 1 call to `size` |

**What is wrong or missing**, from reading the output (each with the step to fix it):

1. *Silent:* non-rand knobs and handles (`env`, `xfer`, `stop_after`, `poll_clks`,
   `en`, `line`, ...) get no row at all, so `wb_dma_xfer_seq` lifts as an action
   with no fields and a "lifted" status. (Fixed in Q3: settings are action
   inputs, an object the sequence only reads is a struct, the rest get a row)
2. The glue starts the `env`-handle sequences on `uvm_test_top.env`, which is not a
   sequencer, and never sets `env` or `xfer`. (Fixed in Q3)
3. A rand field whose constraints are all residual is still chosen by PSS over
   its full range and pinned: `n` of `wb_dma_parallel_vseq` is any 32-bit value,
   but SV needs `n <= num_ch`, so `randomize` almost always fails. Such a field
   needs a PSS bound or must be left to SV. The same holds for `long_min` in
   `wb_dma_long_ch2_vseq`. (Fixed in Q3: SV chooses such a field, unless `[pass]`
   in `psslift.toml` lists it; a constraint that reads a setting lifts)
4. Protected members are taken as outputs (`m_words`, `m_chunks`, `m_reading` of
   `wb_dma_ll_xfer_seq`); the getter reads them from outside the class, which is
   illegal. Skip `protected`/`local` members. (Fixed in Q1)
5. `seq.start(seqr)` is illegal where the class has a field named `start`
   (`wb_dma_ch_cfg_seq`). Start through a `uvm_sequence_base` handle. (Fixed in Q1)
6. `wb_dma_isr_vseq` loops until another thread sets `stop_req`, but is lifted as
   an ordinary leaf: run alone, the action never ends. Report it. (Fixed in Q3)
7. `wb_dma_vseq_base` has no `body`, yet becomes an action. (Fixed in Q3: it is an abstract
   action)
8. `flow.yaml` does not pass on `+1364-2001ext+v` (`Inputs.keywords`), so the RTL
   would not build from it. (Fixed in Q6: the build task gets it and
   `--timescale`)

### 5.4 Engines (Q1)

pssc 0.8.0, Verilator, 2026-12-23.

| | `py` (pyvm) | `c` |
|---|---|---|
| Lifted Bench A, before Q2 | all of `test_bench_a_vlt.py` (§5.2) | all of `test_bench_a_vlt.py` |
| pss-uvm-pkg's own tests, 98 | 83 pass, 15 fail | 97 pass, 1 fails |

The failure on `c` is `test_guide_shows_the_real_failure`, caused by running a
copy of the package: it expects pssc's paths to be below the package. `py` fails
that test too, for the first reason below. The 15 on `py`:

- **11: no import can be called while the model is built.** pyvm stops with
  `construct-yield: import pss_uvm_find_s with no linked handler ... during
  construction` (`_construct_yield`, zuspec-be-bc `interp/host.py`), and the root
  is not created. `uvm_component_c` does its lookup in `exec init_up`, and models
  read `pss_uvm_cfg_int_s` in `init_down`, so Q2 (lifted components found by
  handle) cannot run on `py` as pss-uvm-pkg is written.
- **4: `verbosity` is not known to pyvm**, which ignores it with a warning, so
  the UVM verbosity does not decide which PSS messages are shown.

Lookups in `post_solve` or `exec body`, memory, events and host sequences work
on `py`.

To repeat: copy pss-uvm-pkg's `src`, `tests` and `docs`, link `packages/uvm`, and
in the copy's `tests/conftest.py` drop `--native`; compile pyhdl-if's
`share/dpi/pyhdl_if.sv` and `pssc sv-pssvm-path --rt-bc py`; link
`libpyhdl_if.so`; run with `PYTHONPATH=$(pssc sv-pssvm-path --py)`. A plain
`verilator --binary` also needs `-Wl,-u,<symbol>` for the library's four DPI
exports (`pyhdl_pi_if_RegisterTimeCB`, `pyhdl_call_if_invoke_hdl_t`,
`pyhdl_call_if_invoke_hdl_f`, `pyhdl_call_if_response_py_t`); dv-flow's flow
does not.

### 5.5 bench-up end to end (Q6)

Verilator 5.055, pssc 0.8.0, C engine, configuration A, 2026-12-23. In the copy
`build/bench-up` (§5.3):

    python -m psslift uvm --keep-going -f bench-A.f --uvm <repo>/packages/uvm/src \
      --env wb_dma_env_pkg::wb_dma_env --root-inst uvm_test_top.env --top hvl_top \
      --test-base wb_dma_tests_pkg::wb_dma_base_test --test-import wb_dma_tests_pkg \
      --test-before 'env.rst_vif.wait_released()' \
      --test-before 'repeat (2) @(posedge env.rst_vif.clk)' \
      --test-before 'start_isrs()' --test-after 'stop_isrs()' \
      --build-arg=--no-assert-case -o lift-A
    cd lift-A
    dfm run -D export=wb_dma_env_c::<action> -D seed=<n> -D pss=<absolute path> run

`--no-assert-case` is needed because Verilator turns the RTL's `parallel_case`
comments into assertions that stop the simulation at time 0. `--top` is needed
because the detected tops include unused modules.

Each scenario ran on seeds 1, 2 and 3. The bench's reference model and
scoreboard were active: they report how many transfers they checked.

| Scenario (in `extend component wb_dma_env_c`) | Checked per run | Result |
|---|---|---|
| 20 random `wb_dma_xfer_seq_a`, software mode | 20 transfers; 6145, 2412 and 4502 words | 0 errors |
| `wb_dma_hs_withdraw_seq_a`, then 12 `wb_dma_xfer_seq_a` in handshake mode | 12 transfers; 40, 21 and 31 acks, all predicted | 0 errors |
| 8 `wb_dma_parallel_vseq_a` | 21 transfers | 0 errors |
| 8 rounds of 2 parallel transfers, channels from a PSS pool | 16 transfers | 0 errors |
| 6 rounds of 4 parallel transfers, channels from a PSS pool | 24 transfers | 0 errors |
| 5 parallel transfers on a pool of 4 channels (seed 1) | none | refused: unsatisfiable, as it must be |
| 4 times `wb_dma_ch_cfg_seq_a` with `start == 0`, then `wb_dma_recover_seq_a` | no transfer is started | 0 errors |
| `wb_dma_ch_cfg_seq_a`, `wb_dma_stop_seq_a`, `wb_dma_recover_seq_a` | 1 transfer, 1 STOP window | 0 errors |

What a scenario must know about this bench:

- `wb_dma_stop_seq` writes the whole CSR, so its `xfer` must agree with the one
  that programmed the channel. PSS chooses the two separately: constrain `ch`
  and every CSR field to be equal. Without that the reference model reports
  errors, rightly. STOP on an idle channel is an error for the bench too.
- `wb_dma_isr_vseq_a` never ends on its own; the generated test starts and stops
  the service instead. It was not run from PSS.
- `wb_dma_xfer_seq` counts its own handshake acks, so PSS cannot play the
  peripheral beside it when `hs_req_limit == 0`.

`wb_dma_ll_xfer_seq_a`, `wb_dma_stress_vseq_a` and `wb_dma_long_ch2_vseq_a` lift
and compile, but were not run. Only configuration A was built.

**Proposal: bench-up as an example** (not started). It waits until the bench's
local commits and modified files are on GitHub (§3). Then:

1. Add the bench to `ivpm.yaml` in a dep-set of its own, pinned to a commit, so
   the default install does not fetch it. Do not vendor it.
2. Add `examples/wb_dma` with the scenarios above, a `psslift.toml`, the lift
   command and a README. Keep no generated output as a golden: the bench changes.
3. Run it as a separate, optional CI job (lift, one build, a few seeds). Bench B
   stays the test that every change must pass.

## 6. Working rules

- **Memory.** A setup session on this packet probably died from using too much
  memory (owner, 2026-12-23). One Verilator build at a time, `-j` no higher than
  the job's CPUs, no parallel simulation builds, logs to files. If a build is
  killed, record it and reduce parallelism; do not just retry.
- **Other repositories.** Do not edit `packages/pss-uvm-pkg`, `packages/pssc` or
  the bench-up tree. If a step needs a change there, write it in §7 with a
  minimal reproducer and work around it or go on with another step.
- `packages/pssc` here is upstream `main` and does **not** contain
  `src/pssc/sources.py`, although the older plan calls P0 "built on branch
  `pssc-sources`". Nothing in this plan needs it. Do not rebuild it.
- `AGENTS.md` applies: layering, goldens, located refusals, dependency floors.
- Commit locally as steps land. Do not push; the owner reviews first.

## 7. Requests to other repositories

None sent. Found:

- **pssc 0.8.0, `pssc sv-api`: illegal SV for an import that returns a string.**
  The default body in `<root>_imp_base` says `status = 0;` (task) and
  `return 0;` (function) for a `string` result; it should be `""`. slang refuses
  it ("no implicit conversion from 'int' to 'string'"); Verilator accepts it.
  Seen on every model built with `pss_uvm_pkg.pss` (`pss_uvm_cfg_str`,
  `pss_uvm_cfg_str_s`). `test_glue_elaborates` ignores just that message, in
  just that file; remove the filter when pssc is fixed.
- **pssc 0.8.0 (pssvm): two actions started from SystemVerilog on one VM take
  turns**, on both engines (§0.1 item 6). Branches of a PSS `parallel` overlap.
  This is what the host ABI specifies (zuspec-be-bc `docs/spec/host-abi.md`,
  "One traversal at a time", ruled 2026-11-25), so it is a limit rather than a
  defect. The code that serializes: `zbrt_run` with `take_turn` (zuspec-rt-eng
  `share/rt/zbrt_host.c`) and `HostCall.run` with `CallTable.admit`
  (zuspec-be-bc `interp/host.py`). For lifted models: put actions that must
  overlap in a PSS `parallel`. The reproducer, without UVM or psslift
  (`pssc build -o t.zbc --root pss_top --api --export-action '*' t.pss`,
  `pssc sv-api -o rt.sv t.zbc`, `+pssvm.img=t.zbc`):

  ```pss
  import target function void hold(bit[32] id);
  component pss_top {
      action one { exec body { hold(1); } }
      action two { exec body { hold(2); } }
      action both { activity { parallel { do one; do two; } } }
  }
  ```

  ```systemverilog
  module top;
    import pssvm_pkg::*;
    import pss_top_rt_pkg::*;
    class imp_c extends pss_top_imp_base #();
      virtual task hold(input bit [31:0] id);
        $display("%0t start %0d", $time, id);
        #10;
        $display("%0t end %0d", $time, id);
      endtask
    endclass
    initial begin
      pssvm_if vm; pss_top_exp_if e; imp_c imp;
      imp = new; vm = pssvm::load(); e = pss_top_rt::create(vm, imp);
      e.both();                      // 0 start 1, 0 start 2, 10 end 1, 10 end 2
      fork e.one(); e.two(); join    // 10 start 1, 20 end 1, 20 start 2, 30 end 2
      $finish;
    end
  endmodule
  ```

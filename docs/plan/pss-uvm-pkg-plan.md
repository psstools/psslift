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

§2 and §3 were read from source on 2026-12-23; statements marked *expected* are
to be confirmed in Q0 (facts go in §5).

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

## 1. Status

| Step | Deliverable | Status |
|---|---|---|
| Q0 | Baseline test results; static lift of bench-up; gap table (§5) | in progress: baseline mostly recorded; bench-up does not elaborate yet (§5) |
| Q1 | Glue, host sequence, test and flow on pss-uvm-pkg | todo |
| Q2 | Lifted components are `uvm_component_c`; handles replace `inst` strings | todo |
| Q2b | Leaf by default, activities opt-in, no sequencer resource, parallel test (§0.1) | todo |
| Q3 | Fixture bench B; bench-up sequence idioms | todo |
| Q4 | Register model to PSS register groups (was P4) | deferred (owner, §0.1) |
| Q5 | Register-level bodies to `exec body` (was P5) | deferred (owner, §0.1) |
| Q6 | bench-up lifted and run end to end; docs | todo |

Log (newest first):

- 2026-12-23: owner decisions recorded (§0.1). Q0 started: environment repaired,
  non-sim suite and part of the sim suite run, bench-up copied and tried (§5).
- 2026-12-23: plan written. `ivpm.yaml` has pss-uvm-pkg in the `use` dep-set.

## 2. Goal 1: what maps to what

Read `packages/pss-uvm-pkg/docs/user-guide.md` first; its example
(`tests/bench/example.pss`, `example_pkg.sv`) is the target shape.

| psslift today | On pss-uvm-pkg |
|---|---|
| `<root>_lift_imp extends <root>_imp_base #(uvm_object)` | extends `pss_uvm_imp #(<root>_imp_base #(uvm_object))` |
| `string inst` per component, set by the root's `init_down`, passed to every import | component extends `uvm_component_c`; parent sets `fullname`; imports take `chandle` (`comp.component_h`) |
| `psslift_find #(T)::at(path)` | `pss_uvm_handle #(T)::get(handle)` |
| `psslift_root::map`, `+psslift.root=` | `imp.set_root(env)`, with `fullname` relative to it. Keep the plusarg working: it selects the component given to `set_root` |
| `read8`..`write64` stubs that `uvm_fatal` | the router in `pss_uvm_imp` (`use_reg_block`, `use_bus`, `add_backend`) |
| generated `<root>_lift_host_seq` body (load, listener, create, traverse) | `pss_uvm_load` and `pss_uvm_host_seq #(<root>_exp_if)`; keep `+psslift.export=` and `+psslift.count=` |
| `src/psslift/share/sv/psslift_pkg.sv` | removed once nothing uses it |

Known traps:

- **Engine.** `psslift uvm --engine` defaults to `py` (pyvm; owner decision of
  2026-12-02). pss-uvm-pkg is tested with Verilator and pssc's **C engine
  only**. Try `py` in Q1. If it does not work, find out why; changing the
  default is the owner's decision, so ask, with the evidence, and go on with
  `--engine c` meanwhile.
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
  Python package today. Decide the mechanism in Q1 and document it.

## 3. Goal 2: the bench-up style

Reference tree, **read-only**:
`/packets/pss-hands-on/pss-bench-up-setup`. HEAD on 2026-12-23 is `9549ae1`,
14 commits ahead of its GitHub remote, with 58 more files modified and not
committed. So it cannot be an ivpm dependency yet, and it may change. Never
build in it: work on a copy outside this repo's tracked files, and record which
state was copied. Its `docs/bench-design.md` §4 and §7 explain the bench.

What it does that the dpram example and Bench A mostly do not:

| Idiom | Where | Today (*expected*) | Direction |
|---|---|---|---|
| Virtual sequences started on `null`, reaching the bench through an `env` handle set by the caller or `pre_body` | `bench/seq/wb_dma_vseq_base.svh` | no sequencer to place the action on | the action belongs to the component of the class `env` points at; the glue sets `env` from the handle |
| Randomness in a descriptor object (`wb_dma_xfer`, a `uvm_object`) held by a **non-rand** handle of the sequence | `bench/seq/wb_dma_xfer.svh`, `wb_dma_xfer_seq.svh` | class handles are refused (design §6.2) | lift the descriptor's `rand` fields and constraints into the action or a struct; the glue creates it, pins it with `randomize() with`, assigns the handle |
| Constraints that depend on non-rand state, `pre_randomize`, `post_randomize`, `constraint_mode` | same; `wb_dma_parallel_vseq.svh` | partial or refused | what cannot be lifted stays a residual constraint with a report row. `post_randomize` changing a pinned value must be detected and reported |
| Knobs that are non-rand sequence fields with defaults (`stop_after`, `poll_clks`, ...) | `wb_dma_xfer_seq.svh` | ? | action inputs with the SV default |
| Number of children known only at run time: `foreach` with `fork ... join_none`, then `wait fork` | `wb_dma_parallel_vseq.svh` | falls back to a leaf | a leaf action like any other (§0.1) |
| `unique` channel choice written by hand | same | ? | lift the constraint. Do **not** invent a PSS resource pool: that is lab 3 of the series. The report may suggest it |
| Register access through the RAL (`reg_wr(rg, v)` wrappers, `rg.write(...)`); generated `uvm_reg_block` with register banks | `wb_dma_ch_cfg_seq.svh`, `wb_dma_stop_seq.svh`; the RAL comes from PeakRDL (`bench/rdl`) | black box | leaf; the body stays in SV |
| `uvm_event_pool` completion, ISR sequence forked by the test | `wb_dma_isr_vseq.svh` | ? | leaf; the body stays in SV |
| Clock waits (`clks(n)`) | `wb_dma_vseq_base.svh` | ? | leaf; the body stays in SV |
| Configuration object in `uvm_config_db` (`wb_dma_dut_cfg`) | `bench/env/wb_dma_env.svh` | ? | integers PSS needs go through `publish_int` and `pss_uvm_cfg_int_s` |
| Stimulus logic in the tests; test classes several levels deep | `bench/tests/` | P3b, todo | out of scope unless Q6 needs it; the lifted test extends `wb_dma_base_test` |
| Item sequences with `start_item`, `randomize() with`, `finish_item` on a real sequencer | `bench/agents/hs/*_seq.svh` | closest to what lifts | first to make work |
| Parameterised VIP agents from another package (`fwvip_wb_initiator`), arrays of components (`m_pt[2]`) | `bench/env/wb_dma_env.svh` | ? | component tree must survive them |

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
  returning `T` (`psslift_read_seq_get_rdata`). Fix in Q1 with the glue.
- `-m sim`: `test_dpram_vlt.py` 8 of 8 passed; the first 4 tests of
  `test_bench_a_vlt.py` passed, then a 580 s limit stopped the run. **Not run
  yet:** the rest of `test_bench_a_vlt.py`, and `test_dpram_readme.py`. Run them
  one test at a time, each with its own time limit.

### 5.3 bench-up static lift (Q0, unfinished)

The copy is `build/bench-up` (git-ignored): `COPIED_FROM` records HEAD, status
and the diff's hash; `bench-A.f` is the file list for configuration A, taken
from the reference tree's `build.f`; `ral/<cfg>/` has the generated RAL.

It does not elaborate in slang: 102 error rows, so no sequence is read. Causes:

1. The RTL has a port named `int`; the bench passes `+1364-2001ext+v`, which
   psslift ignores. slang's `--map-keyword-version` leaks into later files under
   `--single-unit`. What works: bracket the `.v` files with two files holding
   `` `begin_keywords "1364-2001" `` and `` `end_keywords `` (`bench-A-kw.f`).
2. Missing timescale on some design elements: `--timescale 1ns/1ps` clears it.
3. Use before declaration in class scope: `--allow-use-before-declare`.
4. Left after 1-3, all accepted by Verilator: in the env and sequences,
   `wb_dma_coverage.svh:124,235` (redefinition of `stop`), `:1230` (visibility of
   `flush`), `wb_dma_xfer_seq.svh:116` (expression not callable); the others
   seen are in `bench/tests` (names such as `F_ED` that no import makes visible).
   The listing was cut off, so it may not be complete.

`build/sl.py <slang options>`, run in `build/bench-up`, lists the errors.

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

(none yet)

# Component and action lifecycle in pssvm

**Goal.** Creating the export API builds the component tree. Each root action started from SV then runs on its own, with its own runtime data. SV code names a running scenario by a `chandle` context.

Agreed with the owner on 2026-12-23. This file is the hand-over between sessions: keep the status, findings and log at the end current.

## Status
- [x] 1. Lifecycle written into the specs
- [x] 2. Tree per scenario, `run_start`/`run_end`, no queue
- [x] 3. Context on function calls, `null` rules
- [x] 4. `get_context()` in PSS, `sv-api` argument, component-write refusal
- [x] 5. Process-to-context map, `pssvm::get_context()`, `stim_id()`
- [x] 6. pss-uvm-pkg, psslift, wb_dma example
- [x] 7. Full regressions and wb_dma scenarios

## Lifecycle
1. **`create()`** builds and initializes the component tree: register bases, probed configuration, handles into the bench. The result is the **initial tree**, and actions never change it.
2. **`e.A()`** starts a **scenario**: a private copy of the initial tree, plus its own resources, flow objects, solver state, channels and executor contexts.
3. **`exec run_start`** is the first thing the scenario runs, on its own copy.
4. **The action runs**, making its own decisions. Other scenarios may run at the same time.
5. **`exec run_end`** runs after the last body of the scenario. Then the copy is dropped.

Actions run one after another follow the same rule, so each starts from clean component state.

## What the 3.1 LRM says
- **Independent scenarios:** each call to an exported action gets its own tree of actions, components and resources, and allocation is not considered across calls (20.10.1 b, c).
- **`run_start` and `run_end`** run before the first and after the last body of the *scenario* (20.1.2). Their order is execution unit, executor, then components top down; `run_end` is the reverse (20.1.5.1.1).
- **Component fields are immutable after construction** (9.1.4.1 e). Only `mutable` fields change, and only from solve-time code (9.1.6). So for legal models a scenario's private data is its `mutable` fields and its channels.
- **Context:** `get_context()` returns the handle used to call exported functions (21.7.1.1.1). It is a `chandle` and the first argument in SV (D.5.8).
- **Example 300** is our interrupt case: `run_start` passes `executor().get_context()` to an import, and the handler calls `dma_isr(ctxt, chan)`, which does a `try_put` on a component channel.
- **Not covered:** a `null` context, several scenarios at once on one bench, and `pssvm::get_context()`. Those rules are ours.

## Naming a scenario: the context
- A context is an opaque `chandle` standing for **one executor in one scenario**, so one handle answers both "which scenario" and "which executor".
- **PSS side:** `executor().get_context()` returns it, and the model passes it to an import, for example `irq_enable(executor().get_context(), ch)`. pssc does not support `get_context()` yet. Every model has at least a default executor, so there is always a context.
- **SV side:** the bench keeps the handle and passes it back: `e.irq(ctxt, ch)`. The function runs on that scenario's tree and executor.
- This replaces two of the owner's earlier rulings: one traversal at a time (2026-11-25), and "the user passes no extra handle" (2026-11-26).

## What a `null` context means
- **Called from inside an import or bus access:** the context mapped to that thread, whatever else is running. Otherwise:
- **One scenario running:** that one. Benches that run actions in sequence can always pass `null`.
- **Several running:** an error that lists them. It never guesses.
- **None running:** the function runs on a temporary copy of the initial tree. An interrupt between actions is then harmless, and leaves nothing behind.
- **A context whose scenario has ended:** an error, never a different scenario, because handles are not reused. `pssvm::is_live(ctxt)` lets a bench check first.

## Decided
- **The `null` rules above** are approved.
- **The context is the first argument** of every exported function, as in the LRM, with no default: `e.irq(ctxt, ch)`, or `e.irq(null, ch)`.
- **No backward compatibility.** Old signatures, `$run_end` and the queue are removed outright, with no options or shims.
- **SV can ask for the context** inside an import or bus access, with `pssvm::get_context()` (first agreed as `context()`, but `context` is a reserved word in SV).
- **No lasting SV threads.** Each call still gets its own process, which is mapped to its context while the task runs.

## Design

### Engines (C and pyvm)
- Remove the traversal slot, the queue, `WAIT TURN` and the self-wait error.
- **Tree per scenario.** C: component fields are one array hung on the image (`img.cobj`), so move it to the call. pyvm: give the root frame a copied `cobj`. Channels are in the same slots and are copied too. Collection fields need a deep copy if their slots refer to the heap (to confirm).
- **`run_start` and `run_end`** run in every traversal. The reserved `$run_end` entry goes away.
- **Executor contexts.** Links from an API to an SV handler stay per executor in the model. Access ordering becomes per scenario and executor.
- **Function calls** take a context, which selects the tree and the starting executor. A tree is freed when its action and all calls into it have ended.
- **Deadlock detection** covers a scenario and the calls into it.
- **pyvm** restores per-traversal state when a call resumes but does not save it when it yields; fix that.
- **ABI version** goes from 2 to 3: a context on calls and on requests.

### SV runtime (`zsp_rt_bc_common.svh`, `pssvm_pkg.sv`)
- To call a task: fork a process, register process -> context, call the task, remove the entry. `run_call` already forks per request and keeps such a map for the self-wait check (`serving_h`, `serving_rid`); this extends it.
- `pssvm::get_context()` looks up the calling process. `stim_id()` moves from one static to the same map.
- A process that the task itself forks is not in the map, so there `get_context()` returns `null`. The task reads the context before forking and passes it on.
- A trace closes when the last overlapping scenario ends, not the first.

### pssc
- Support `get_context()` in the front end and both engines.
- `sv-api` adds `input chandle ctxt` as the first argument of every exported function. The LRM's example names it `context`, which is a reserved word in SV.
- An exported function that returns a value becomes a task with an `output` first (D.5.2 b). The LRM does not say how that combines with the context; the owner chose context first, then the output: `e.get_count(ctxt, count, ...)`.
- Refuse target code that writes a component field, as 9.1.4.1 and 9.1.6 require. The engines accept it today.
- Known gap: the LRM runs `run_start` only for components that have an action in the scenario. Our engines solve as they go and cannot know that in advance, so every component's block runs.
- Exported actions take no context: starting one creates it.

## Steps
Each step ends with its tests passing.

1. Write the lifecycle into `host-abi.md` and `pssvm-in-practice.md` as dated rulings, with the LRM clauses.
2. Tree per scenario, `run_start` and `run_end`, no queue. C and pyvm together, because parity tests compare them.
3. Context on function calls, with the `null` rules.
4. `get_context()` in PSS, the `sv-api` argument, and the refusal of target code that writes a component field.
5. The process-to-context map, `pssvm::get_context()` and `stim_id()`.
6. pss-uvm-pkg, psslift and the wb_dma example: remove the "take turns" text and update the tests that assume it. Update every call to an exported function.
7. Full regressions in all five repos, then rerun the wb_dma scenarios.

## Tests that show it works
- `fork e.A(); e.A(); join`: both tasks are active at once, and each scenario sees only its own field writes.
- `e.A(); e.B();`: B sees the values from `create()`, not A's writes.
- `run_start` runs once per root action, before its first body.
- LRM Example 300, with an SV version of Example 301, runs as written.
- Two scenarios each wait for an interrupt; a call with one context wakes only that one.
- `null` with one, several and no scenarios running; a context used after its scenario ended.
- Two overlapping scenarios call back from inside an import, with `null` and with `get_context()`: each reaches its own scenario, also after the task has consumed time.
- One scenario fails while another runs: only the failing one reports it.

## Risks
- **`run_start` repeats.** A model that resets the device there will reset it for every root action, including while another scenario is running. One-time setup belongs in `create()` or in the bench.
- **Shared hardware.** Two scenarios can pick the same DMA channel or memory region. Exclusion needs one PSS `parallel`, or arbitration in the bench.
- **One interrupt line, several scenarios.** The bench must call the handler for each context that registered.
- **pssunit `session` functions** run once before the tests, and may rely on their field writes lasting. They probably need to run on the initial tree, as part of setup.
- **Existing benches** that rely on turns, or on fields kept between actions, will change behaviour. That is accepted; the benches in our repos are updated in step 6.

## Later (not part of this work)
- **Benchmark a fork per call against a pool of reused threads.** Measure calls that take no time and calls that wait, with 1, 10 and 100 active at once, on Verilator and at least one other simulator, since the cost of a fork depends on the simulator.
- To keep that choice open, the fork, map, call and unmap sequence stays in one place in `run_call`, and nothing else may assume a new process per call. A pool would have to clear the mapping between calls, and handle a task that leaves its own forked processes running.

## Where things are
Paths are under `packages/` unless they start with `docs/`. These are git repos of their own.
- **LRM:** `Portable_Test_Stimulus_Standard_v3.1.md` (and `.pdf`) in the root of this repo. Accellera copyright: do not commit it or copy long passages. Useful lines in the `.md`: 5336 and 5631 (component fields), 15711 and 16034 (`run_start`), 16888 (Example 300), 17922 (exported actions), 18682 (`get_context`), 24071 and 24147 (SV mapping).
- **C engine:** `zuspec-rt-eng/src/zuspec/rt/eng/share/rt/`. `zbrt_host.c`: `take_turn`, `run_call`, `take_notes`, `chan_put`, `run_started`. `zbc_interp.c`: every use of `img->cobj`, `actrun_new`. `zbrt_dpi.c`: the DPI layer.
- **pyvm:** `zuspec-be-bc/src/zuspec/be/bc/interp/`. `host.py`: `CallTable.admit`, `self_wait`, `_TRAVERSAL_STATE`, `_enter`, `_leave`. `handles.py` and `vm.py`: `cobj`.
- **SV run loop:** `zuspec-be-bc/src/zuspec/be/bc/share/sv/zsp_rt_bc_common.svh`. `zsp_rt_bc_if.svh` and `zsp_rt_bc_defaults.svh` are generated.
- **Facade and glue:** `pssc/src/pssc/share/sv/pssvm_pkg.sv`, `pssc/src/pssc/sv_api.py`.
- **Specs:** `zuspec-be-bc/docs/spec/host-abi.md` ("Concurrent calls"), `pssc/docs/design/pssvm-in-practice.md` §4.1 and its executor rulings of 2026-11-26, `pssc/docs/simulation.rst`.
- **Tests that pin the old rules:** `zuspec-be-bc/tests/unit/interp/test_concurrent_calls.py`; `zuspec-rt-eng/tests/test_native_host.py`; in `pssc/tests/unit`, `test_c_engine_concurrency.py`, `test_c_engine_handles.py` (`_hooks_script`) and `test_pssvm_shim.py`. Rewrite them to the new rules.
- **"Take turns" text:** `pss-uvm-pkg/docs/user-guide.md` (Limits), `docs/glue.md`; also the `forked` and `parallel` cases in `pss-uvm-pkg/tests/bench/tests_pkg.sv`.
- **wb_dma:** the interrupt path is `pssc/examples/fw_wb_dma_uvm/src/pss-env/wb_dma_irq.pss` and `tests/uvm/env/wb_dma_env.svh`. The bench-up scenarios and commands are in `docs/plan/pss-uvm-pkg-plan.md` §5.5.

## Measured before the change (C engine, Verilator)
- `parallel { do A; do A; }`, where A's task waits a random time: both tasks are active at once. This must keep working.
- `fork e.one(); e.two(); join`: the second action starts only when the first ends. The reproducer and its commands are in `docs/plan/pss-uvm-pkg-plan.md` §7.
- Two actions that lock a `pool [1]`, started that way, also run in turn. Afterwards they overlap, by design.

## Findings
- **Where the rulings are** (step 1): be-bc `docs/spec/host-abi.md`, "Scenario lifecycle", with its "Contexts" part; pssc `docs/design/pssvm-in-practice.md` §4.1 (lifecycle) and §3.0.2 (the context argument). The old text is kept and marked superseded. "Concurrent calls" in `host-abi.md` still says what the engines do today: step 2 rewrites it, and also the other mentions of `$run_end`, `WAIT` `TURN` and self-wait in that file and in `pssc/docs/simulation.rst`.
- **A failed scenario** ends itself and the calls into it, not the others (decided in step 1; the plan only said that the failing one reports).
- **pssc's compliance suite cannot run here:** it needs pss-corpus, which is not in `packages/`.
- **Old test failures, before any engine change** (passed / failed; logs and lists in the git-ignored `build/baseline/`):
  - be-bc 648 / 4: three need `zuspec.dataclasses`, which is not installed; one compares a list of 63 API functions with 64.
  - rt-eng 394 / 4: three in `test_events.py` (`'VM' object has no attribute 'cobj'` for a model with no component tree); one shim method list.
  - pssc: C engine files 1061 / 14 (eight files do not import: no `pssvm_dpi_shim` or `abi_script` on the path), other unit tests 4563 / 91 (mostly no `zuspec.dataclasses`; also no `covsight`, no pss-corpus), pssunit, dvflow, sv and sim 132 / 4, progseq 4231 / 22 (12 are two error-message cases on six targets).
  - pss-uvm-pkg 97 / 1: an unexpected `UVM_ERROR` in the bench example.
  - psslift 376 / 0, and its simulations 36 / 0.
  - The eight C engine files that do not import include `test_c_engine_concurrency.py` and `test_c_engine_handles.py`, which this work must rewrite: get them to import first.
- **A test runner needs one shared tree** (step 2): pssunit's count of failed checks, and what set-up writes, are component fields. With a private copy per call both are lost, and a failed check goes unseen (seen in pssc's `test_pssvm_shim.py`: `checks_failed()` gave 0, not 1). So both engines have a switch, `share_tree`, off by default: while on, every call runs on the initial tree. pssc's test runners turn it on; a bench that starts scenarios does not. In host-abi.md, "Scenario lifecycle".
- **Two more users of one shared tree** (step 2): be-bc's Python `Session` (one tree whose functions a host calls in turn, so an interrupt handler must run on that tree too), and the `op-model-sv-vm` facade, which calls functions only and must keep the model's fields between calls, as op-model-sv's object does. Without it the constructor's writes were lost and the facade accessed address 0.
- **Test failures after step 2, compared with the old ones:** none new in any of the five repos. `test_the_suite_passes_on_the_fake_in_under_a_second` (pssc) has a 1 s limit and can miss it on a loaded machine; alone it passes. Fewer pssc failures than before: the eight C engine files import now.
- **What a context is** (step 3): `call_id << 32 | (executor + 1)`, opaque to hosts. Call ids are never reused, so no table of handles is needed and both engines can give the same values.
- **A context lives as long as its tree** (step 3): a handler can outlast the action it was called into, and its imports may call back. So the context works until the last call into the scenario ends, and is refused after that.

## Log
- 2026-12-23: plan agreed; nothing implemented.
- 2026-12-23: step 1 done, in be-bc and pssc. No engine code changed.
- 2026-12-23: old test failures recorded for all five repos. Step 2 designed for pyvm, not started.
- 2026-12-23: the SV run loop and both engines start actions side by side: no TURN, `call_inside` or `$run_end`. pssc's benches and test runners still use the old calls.
- 2026-12-23: step 2 done: all five repos' tests compared, nothing new fails.
- 2026-12-23: step 3 done in the Python engine; the C engine and the SV run loop are next.
- 2026-12-23: step 3 done in both engines and the SV run loop: a call from the process serving a request reaches that request's scenario.
- 2026-12-23: step 6 done for pss-uvm-pkg and psslift: component handles are `chandle` in SV, and sequences sharing one model overlap. The lifted benches' simulations all pass. The wb_dma example is next.
- 2026-12-23: step 6 done: each scenario of pssc's wb_dma example registers its context, and the bench calls `irq(ctxt)` in every running one. Tested with a device stub on both engines; the example's UVM bench cannot be built on this host, so its env, adapter and sequence edits are uncompiled. Step 7 is next.
- 2026-12-23: step 7 done. All five repos have no failure the baseline lacks, except pssc's `test_the_same_seed_reproduces_the_same_run`, which compares printed run times (0.00s against 0.01s) and fails by chance. The lifted wb_dma bench gives the same transfer and word counts as before the change on all 22 runs of pss-uvm-pkg-plan.md §5.5.

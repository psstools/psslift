# psslift: implementation, test and documentation plan

Status: plan, 2026-12-02. Nothing is built. This file is the working plan and
status note for the psslift repo (`psstools/psslift`). Update the status table
in §1 as each step lands, so a fresh session can pick up from this file
alone.

Design (source of truth for *what*):
`../pssc-debug/docs/design/psslift-design.md` (978 lines; cited below as
"design §N"). This plan covers *how, in what order, and how it is proven*.
Step S0 copies the design into this repo so the two travel together.

## 0. How to use this plan

- Each step has: **Build** (files and functions), **Test** (what proves it),
  **Doc** (what the user-facing docs gain), **Exit** (done means all of these
  hold). A step is not done until its Test and Doc items are.
- Commands run inside the ivpm venv: `direnv exec . <cmd>`, or
  `packages/python/bin/python` with `PYTHONPATH=src` as the fallback (pssc's
  AGENTS.md convention).
- Build, sim and test output goes to a log file; read `tail` or a grep, not
  the whole log.
- Commits and pushes: only when the owner says so in that message.

## 1. Status

| Step | Deliverable | Repo | Depends on | Status |
|---|---|---|---|---|
| S0 | Repo scaffold: ivpm, pyproject, CLI stub, test harness, docs skeleton, CI | psslift | — | done |
| P0 | `pssc.sources` entry-point group | pssc | — (parallel with S0/P1) | built on branch `pssc-sources` in packages/pssc, not committed; owner review pending |
| P1a | Input layer: pyslang `Driver` compilation, psslift's own UVM class model, `LiftModel` for sequences | psslift | S0 | done (P1a.1 frontend, P1a.2 class classification, P1a.3 sequence discovery `model/uvm/sequences.py`) |
| P1b | Type and constraint lifting, PSS writer for leaf actions | psslift | P1a (writers testable from hand-built models earlier) | done |
| P1c | SV glue, host sequence/test, flow template, report | psslift | P1b | done |
| P1d | Fixture bench A (P1 subset), differential and mutation tests under Verilator | psslift | P1c | done on Verilator: write_seq and read_seq run lifted (pyvm), N times each, and every item passes the bench's constraint check; lifted runs (one per seed) spread each field's values like native runs; a constraint deleted from the lifted PSS is caught as a PSSLIFT refusal; quickstart walks it. xezim leg dropped (ruling 14) |
| P2 | Env tree → component tree, resource per sequencer, instance paths, `comp` steering | psslift | P1 | done |
| P3a | Virtual sequences → activities (psslift's own body walker, `randcase` included) | psslift | P2 | done: compositional bodies (start, fork/join, repeat, for, foreach, if, case, randcase) lift to compound actions in the env component, steered to agents; others fall back to a leaf with a `body` row; lifted vseq_mix matches native start order per sequencer over 20 seeds under Verilator |
| P3b | Tests/component phases: lift-and-shift; `psslift explore`; first-hour demo | psslift | P3a | todo |
| O1 | `psslift observe`: observer package and suite report | psslift | P1d | todo |
| P4 | `uvm_reg_block` → PSS register groups | psslift | P2 | deferred (owner, 2026-12-23; `pss-uvm-pkg-plan.md` §0.1) |
| P5 | `uvm_reg_sequence` → `exec body`; op-model-c proof | psslift | P4 | deferred (owner, 2026-12-23; `pss-uvm-pkg-plan.md` §0.1) |
| O2 | Trace-to-activity induction, observed-vs-allowed, three-tier suite | psslift | P3b, O1 | todo |
| O3 | Coverage-closure loop through M9 inference | psslift, pssc | O2 | todo |
| P6 | (dropped: psslift does not depend on sphinx-systemverilog; see §2.0) | — | — | dropped |
| X1 | `examples/dpram/`: self-contained example bench that lifts with no errors, runs native and lifted under Verilator, plus a PSS scenario written against the lifted actions (§12) | psslift | P3a | todo |
| X2 | `examples/fwvip_wb/`: lift of the fwvip-wb UVM env (ivpm dep, not vendored); scout first (§12) | psslift | X1; full run after P3b | todo |
| R2/R4/R5 | Ladder rungs 2 (fwvip), 4 (ubus), 5 (OpenTitan) | psslift | see §8 | todo |

Log (newest first):

- 2026-12-23: next work is `docs/plan/pss-uvm-pkg-plan.md` (steps Q0-Q6):
  generated output on pss-uvm-pkg, and the bench-up bench style. It takes
  over P4 and P5.
- 2026-12-02: examples planned (§12, rows X1/X2): `examples/dpram` first,
  then `examples/fwvip_wb`. Owner decisions E1-E4 taken as recommended;
  X1 is next, before P3b.
- 2026-12-02: P0 built on branch `pssc-sources` of packages/pssc (not
  committed): `src/pssc/sources.py` (`SOURCE_GROUP`, `register`,
  `discover`, `expand_sources(paths, opts) -> (paths, {path: units})`,
  `source_errors`, `source_error_report`); `Parser.parse(units=)` parses a
  claimed path's units in its place (order kept, so the units map is keyed
  by path rather than a separate list); `translate(opts=)` asks the
  contributors, so compile, parse, `pssc.Check` and `pssc.testing` all see
  them; warnings in `pssc compile`, `pssc targets` and Check markers.
  Fixture plugin gains `txt` and `broken` contributors; tests in
  `tests/unit/test_sources.py` (8) and `test_plugin_integration.py` (5).
  Docs: custom-generator-styles.md section, extension-stability.md row,
  release-notes "Unreleased". pssc unit suite: 8 failures + 1 collection
  error, all also failing on unmodified main.
- 2026-12-02: S0 finished: `ivpm update -a` builds the repo's own
  environment (pssc at packages/pssc, UVM, verilator, xezim); in it
  `pytest -m "not sim"` gives 35 passed, 1 skipped and `make -C docs html`
  is clean. `.gitignore` now ignores the skill links ivpm writes
  (`.agents/`, `.claude/`, `.codex/`, `.cursor/`). psslift itself is not
  pip-installed by ivpm; tests run with `PYTHONPATH=src`.
- 2026-12-02: S0 built (not committed). ivpm.yaml (pssc editable at
  packages/pssc, UVM, verilator, xezim), pyproject, `psslift` CLI with
  `uvm`/`observe`/`explore` stubs (exit 2), layering, package-layout,
  doc-example, dependency-floor and CLI tests, Sphinx+myst docs (10 pages),
  GitHub CI with a test job, Forgejo ci/docs copied, AGENTS.md, NOTICE.
  Design copied to docs/design/ and amended (§0, §3, §3.1, §3.2, §4, §5,
  §10, §12) for pyslang-only. Checked with pssc-debug's venv
  (`PYTHONPATH=src .../python -m pytest`: 35 passed, 1 skipped;
  `make -C docs html` clean). Not yet: `ivpm update` in this repo; the
  pointer stub in pssc-debug's copy of the design (that repo is not this
  task's).
- 2026-12-02: all remaining opens decided as recommended (ruling 7, items
  8-13; §9). Nothing blocks S0.
- 2026-12-02: owner rulings 1-4 and 6 (provisional) decided (§9); §11
  added (pssc requests: executor routing, solve ordering); psslift's
  `ivpm.yaml` carries a local editable pssc checkout (S0).
- 2026-12-02: owner direction: psslift is built on **pyslang directly, not
  sphinx-systemverilog**. Changed: §2.0 (new), P1a, P2, P3a own the UVM
  model; `randcase` lands in psslift (sphinx-systemverilog only notified);
  P6 dropped; filelists through `pyslang.driver.Driver`. The design's §3.1
  and P6 row are amended when S0 copies the design in.

- 2026-12-02: plan written from the design plus three surveys of
  pssc-debug (infra, sphinx-systemverilog model API as reference, pssc seams and the WB
  DMA UVM glue). Survey findings that change the design's assumptions are
  in §2.

## 2. Survey findings that shape the plan

These are facts from pssc-debug (2026-12-02) that the design either assumes
differently or leaves open. Each is handled in the step named.

0. **psslift is built on pyslang, not on sphinx-systemverilog** (owner,
   2026-12-02). It does not import `sphinx_systemverilog`. The facts below
   about sphinx-systemverilog's `model/uvm.py` are **reference material**:
   it is Apache-2.0 like psslift, so an algorithm can be ported with
   attribution (a `NOTICE` entry and a header comment naming the source
   file), but psslift owns the result and its tests. Where psslift adds
   something sphinx-systemverilog lacks (`randcase`, register model), it
   lands here, and a to-do is filed for sphinx-systemverilog to consider it.
1. **Filelists: `pyslang.driver.Driver`.** pyslang 12.1 ships `Driver`
   (`addStandardArgs`, `parseCommandLine`, `processCommandFiles`,
   `processOptions`, `parseAllSources`, `createCompilation`,
   `sourceManager`), which reads `-f`/`-F`, `+incdir+`, `+define+` exactly as
   slang's own CLI does. psslift passes the user's `-f bench.f` and `--uvm`
   paths to it and needs no filelist parser. (sphinx-systemverilog has none
   either; its `examples/cva6/flist.py` docstring names `Driver` as the
   intended route.)
2. **psslift keeps the Compilation and SourceManager itself**, from
   `Driver.createCompilation()` and `Driver.sourceManager`, alive for the whole
   lift. Diagnostics from `Driver.reportCompilation` go into the report as
   `elaboration` rows rather than aborting, so a bench that elaborates with
   warnings still lifts.
3. **What psslift must build that the design expected to borrow**
   (sphinx-systemverilog `model/uvm.py`, 4,394 lines, is the reference):
   - UVM class classification (component/agent/sequencer/sequence/item/test/
     reg_block) by walking `ClassType.baseClass` to the `uvm_pkg` classes;
   - the component tree from `build_phase` creation sites
     (`type_id::create("name", this)` and `new`), with factory overrides
     visible in the text (reference: `uvm_tree`, `UvmOverrides` :1137–1201);
   - the body walker producing an activity tree with node kinds
     (reference: `ACT_*` :283–293, `UvmActivity` :829), including macro
     provenance (reference: `_macro_key` :3644, expansion-site keyed so
     adjacent macros stay distinct);
   - sequencer resolution of `start()` arguments
     (reference: `uvm_catalog.resolve_sequencers` :336: `""`, `m_sequencer`,
     `get_sequencer()`, `p_sequencer` are the own sequencer; `p_sequencer.x`
     a handle path);
   - config_db `set`/`get` sites (reference: `config_db_action` :4086,
     `UvmConfig` :1071), only as far as §6.9 rule 6 needs.
   This is scoped to what the lift rules read, not a general UVM model.
4. **`randcase`** (`RandCaseStatement` in slang) is in psslift's walker from
   the start (P3a). sphinx-systemverilog does not handle it (it lands in
   `UvmSequence.other`); P3a files a to-do for that repo, nothing more.
5. **No reg-model extraction** exists in sphinx-systemverilog either
   (`uvm_reg_block` is black-boxed). P4 is entirely psslift, as before.
6. **pyslang**: the venv has 12.1.0. psslift pins `pyslang>=12.1,<13` and a
   dependency-floor test lists every pyslang API it calls.
7. **P0 seam.** `driver.compile` sets `opts.sources = paths` at L274–275, but
   `Parser.parse(paths, prelude=prelude)` is called in `translate()` (L230),
   which `pssc.Check` and `pssc.testing` call directly. The parser already
   takes text units through `prelude=`. So the hook belongs in
   `translate()` (or a helper both call): claimed paths are removed from
   `paths` and their `(name, text)` units are appended to the units passed
   to the parser. No temp files.
8. **`sv-api` limits** (`src/pssc/sv_api.py`): struct/array/float types raise
   `SvApiError` (L72); a string import *result* raises (L240); every value
   crosses as a 64-bit word. A **blocking** import becomes an SV `task` with
   `output status` first. Sequence starts consume time, so every psslift
   import must be blocking — P1b verifies that `import target function`
   gives `"blocking": true` in the image and adjusts the PSS form if not.
9. **Glue template** is `examples/fw_wb_dma_uvm/tests/uvm/`:
   `wb_dma_par_xfer_seq.svh` (imp extends `<root>_imp_base #(uvm_object)`,
   `<root>_rt::create(vm, imp, ...)`, null check with `vm.error()`),
   `env/wb_dma_pss_mem_adapter.svh` (`pssvm::load()`,
   `vm.add_listener(pssvm_uvm_pkg::pssvm_uvm_listener::get())`). The command
   sequence is in `src/pss/pssvm_gen.py`: `pssc compile -t op-model-sv-vm
   --with-gen ...`, `pssc build --api --image X.zbc`, `pssc sv-api X.zbc
   --package <root>_rt_pkg`, then Verilator with `+pssvm.impl=vm
   +pssvm.img=...`. Runtime SV: `pssc sv-pssvm-path`, `pssvm_pkg.sv`,
   `pssvm_uvm_pkg.sv`, `zsp_rt_bc_pkg.sv`.
10. **Plusarg shape**: `pssvm_plusargs` (`pssvm_pkg.sv:84`) reads
    `+pssvm.[<engine>.]<key>=`. psslift uses `+psslift.<key>=` and, where it
    is a VM setting, the existing `+pssvm.*` keys.
11. **`pssc test`** selects tests by deriving from `pssunit_pkg::test_a`, not
    by export; `--cov X.cdb` writes UCIS. O2's tier-suite is generated as
    `test_a`-derived actions.
12. **Infra**: pssc CI does **not** run pytest (it only builds and publishes);
    psslift CI must. pssc `docs/conf.py` does not enable `myst_parser` (its
    `.md` pages are not built); psslift enables it. UVM 1800.2-2020.3.1 is at
    `packages/uvm/src`; xezim at `packages/xezim/bin/xezim`, wrapped by
    dv-flow-libhdlsim. fwvip repos are at `/repos/featherweight-vip/*.git`.

## 3. Reuse map (what comes from pssc-debug and how)

| Need | Reuse from | How |
|---|---|---|
| venv, packages/ layout, `.envrc` | `pssc-debug/ivpm.yaml`, `packages/packages.envrc` | copy shape; dev deps below |
| pyproject shape, version scheme | `pyproject.toml`, `src/pssc/__version__.py` | copy: setuptools>=77, `dynamic version = {attr = "psslift.__version__.version"}`, BASE/SUFFIX |
| CI release + forgejo guard + docs | `.github/workflows/ci.yml`, `.forgejo/workflows/{ci,docs}.yml` | copy, add a pytest job (§2.12); docs artifact `docs-psstools-psslift` |
| pytest config | `pytest.ini` | copy `addopts` and markers `sim`, `golden`, `plugin`, `slow`, `integration`; add `xezim`, `uvm` |
| layering test | `tests/unit/test_layering.py` | adapt: no `import pssc` or `import sphinx_systemverilog` anywhere; no `import pyslang` under `psslift/lift/` |
| plugin test harness | `tests/unit/test_plugin_integration.py` `install_plugin`, `discovering` | P0 tests (in pssc) and psslift's own plugin test |
| doc-example test | `tests/unit/test_doc_examples.py` | copy: verbatim blocks, real CLI flags, links resolve |
| dependency floors test | `tests/unit/test_dependency_floors.py` | copy: every pyslang and pssparser API used |
| goldens | `tests/progseq/golden_util.py`, `scripts/regen_golden.py` | copy as `PSSLIFT_GOLDEN_REGEN=1 python scripts/regen_golden.py` |
| Verilator sim helper | `tests/progseq/test_sv_op_model_sim.py:22–167` | `shutil.which("verilator")` skip; `--binary` build helper in `tests/simutil.py` |
| xezim / multi-sim | `tests/sim/sv/conftest.py` `run_sim` (dv-flow `hdlsim.<sim>.SimImage`) | used for the Bench A xezim leg |
| UVM model test fixtures | sphinx-systemverilog `tests/fixtures/uvm_stub/mini_uvm.sv(h)` (~200-line UVM stand-in), `tests/fixtures/uvm_tb/*` (small benches) | port with attribution into `tests/fixtures/`: fast Level-1 tests use the stub; real-UVM tests use `packages/uvm/src` with a `requires_uvm` skip |
| UVM model algorithms | sphinx-systemverilog `model/uvm.py`, `model/uvm_catalog.py` (§2.3) | reference only; port pieces with attribution into `psslift/model/uvm/` |
| UVM library | sphinx-systemverilog `ivpm.yaml:35` (`UVM-1800.2-2020.3.1.tar.gz`) | same entry in psslift's `ivpm.yaml` |
| filelist parsing | `pyslang.driver.Driver` | used directly (§2.1); no psslift code |
| glue, host seq, flow | `examples/fw_wb_dma_uvm/tests/uvm/*`, `src/pss/pssvm_gen.py` | templates for §7 writer and `flow.yaml` |
| write-only scan idea | `src/pssc/targets/body_walker.py:59 scan_write_only` | re-implemented over slang statements (psslift must not import pssc) |
| reg shape | `src/pssc/targets/reg_layout.py` | P4 output must satisfy `collect_accessors`; tested by running pssc |
| conventions | `AGENTS.md` | copy the relevant rules into psslift `AGENTS.md` (located refusals, golden policy, plugin testing, checked docs) |

## 4. Repository layout (target)

```
psslift/
  ivpm.yaml  pyproject.toml  pytest.ini  .envrc  AGENTS.md  README.md
  src/psslift/
    __init__.py  __version__.py  __main__.py
    cli.py                 # argparse: uvm, observe, explore, report subcommands
    config.py              # psslift.toml load/validate; .suggested writer
    frontend.py            # pyslang Driver: -f/+incdir+/+define+, --uvm; Compilation + SourceManager
    loc.py                 # Loc(file,line,col,macro,expansion)
    diag.py                # Row(category, loc, reason, rule, suggest), Refusal
    model/                 # with frontend.py, the only code that imports pyslang
      __init__.py          # LiftModel dataclasses (design §5)
      build.py             # Compilation -> LiftModel
      uvm/                 # psslift's own UVM reading (§2.3)
        classes.py         # classify by base class: component/agent/seqr/seq/item/test/reg
        tree.py            # build_phase creation sites -> Env/Inst; overrides in the text
        walker.py          # body -> activity tree (node kinds incl. RANDCASE), macro provenance
        seqr.py            # start() argument -> sequencer path
        configdb.py        # config_db set/get sites (for §6.9 rule 6)
      types.py             # slang Type -> PssType | refusal  (§6.2)
      constraints.py       # slang Constraint -> lifted IR | Residual (§6.3)
      bodies.py            # BodyClass, outputs scan, segments (§6.6, §6.9)
      regs.py              # build() interpreter (§6.7)
    lift/                  # never imports pyslang
      ir.py                # PSS-side IR: PssType, PExpr, PConstraint, PAction, PComp, PActivity
      naming.py            # ruling 1 conventions + toml renames
      actions.py           # LiftModel -> PSS IR (leaf, compound, shifted)
      components.py        # env tree -> components, pools, inst paths
      pss_writer.py        # PSS IR -> text
      sv_writer.py         # glue pkg, host seq, test, segment classes
      flow_writer.py       # flow.yaml template
      report.py            # lift-report.json/.md, schema version
      explore.py           # §13 explore.pss
    pssc_plugin.py         # pssc.sources contributor (§7.3)
    share/sv/              # static SV: observer pkg (O1)
    observe/               # O1/O2 python side: trace reader, report, induction
  tests/
    unit/  model/  lift/  golden/  sim/  plugin/  docs/
    fixtures/bench_a/      # the synthetic bench (§9 of design)
  scripts/regen_golden.py
  docs/  (conf.py, index.rst, quickstart, cli, rules, report, glue, observe, design/, plan/)
```

## 5. Steps

### S0 — Repo scaffold

**Build**
- Copy `../pssc-debug/docs/design/psslift-design.md` to
  `docs/design/psslift-design.md`; from then on that copy is the one the
  builder updates (design §0 table mirrors §1 here — keep only one status
  table: this plan's; replace the design's §0 table with a pointer). Amend
  the copy's §3.1 and P6 row for the pyslang-only decision (§2.0). Replace
  `../pssc-debug/docs/design/psslift-design.md` with a one-line pointer to
  this repo (decision 13).
- `ivpm.yaml` (psslift's own; owner, 2026-12-02): dep-sets `use` (python
  from pyproject), `dev` (`uses: [use, dev-tools]`): **`pssc` as a local
  source checkout** (git `psstools/pssc`, cloned into `packages/pssc` and
  installed editable, as pssc-debug does with pssparser), so P0 and any
  other pssc change (§11) is developed and tested in place against psslift;
  pssc's own deps (pssparser, zuspec-*, dv-solve) come through it; `uvm`
  (the Accellera tarball, §3), pytest, sphinx, myst-parser; `dev-tools`:
  verilator-bin (gh-rls, cache) and xezim-bin (gh-rls, cache). P0 lives on a
  branch in `packages/pssc` until the owner merges it; nothing in psslift
  waits on the merge.
- `pyproject.toml`: name `psslift`, `requires-python >=3.12`,
  `license = "Apache-2.0"`, deps with commented floors: `pyslang>=12.1,<13`,
`pssparser>=3.6`. Optional `test` =
  `pssc`, pytest, mypy. Console script `psslift = "psslift.cli:main"`.
  Entry point `[project.entry-points."pssc.sources"] psslift =
  "psslift.pssc_plugin:lift"` (inert until P0 lands).
- `__version__.py` BASE/SUFFIX scheme; `pytest.ini` (§3); `.envrc` sourcing
  `packages/packages.envrc` and `PYTHONPATH=src`.
- `cli.py` with `uvm`, `observe`, `explore` subcommands registered and
  returning "not implemented" (exit 2) so the docs test can see real flags.
- `AGENTS.md` with the conventions from §3 plus psslift's two layering rules.
- CI: `.github/workflows/ci.yml` (release, gated as pssc), a **test job**
  (`ivpm update -a`, `pytest -m "not sim"` on every push; `pytest -m sim`
  with Verilator and xezim on PRs and a nightly schedule), `.forgejo/workflows/{ci,docs}.yml` copied with names changed.
- `docs/`: Sphinx, `myst_parser` enabled, `index.rst`, stub pages
  (quickstart, cli, rules, report, glue).

**Test**: `tests/unit/test_layering.py` (three rules: no `pssc`, no
`sphinx_systemverilog`, no `pyslang` under `psslift/lift/`; with the scanner
self-test), `test_package_layout.py` (import psslift does not import pyslang
eagerly at CLI import), `test_doc_examples.py`, `test_dependency_floors.py`,
CLI `--help` smoke.
**Doc**: README (what psslift is, install, one-line usage), docs build.
**Exit**: `ivpm update` + `pytest` green; `make -C docs html` builds ≥3 pages.

### P0 — `pssc.sources` (in pssc, separate PR)

**Build** (`pssc` repo)
- `src/pssc/sources.py` modelled on `preludes.py`: `SOURCE_GROUP =
  "pssc.sources"`, `register`, `contributors`, `discover(force)` honouring
  `PSSC_NO_PLUGINS`, `_LOAD_ERRORS`/`_CALL_ERRORS`, `source_errors()`,
  `source_error_report()`. Contributor signature:
  `fn(path: str, opts) -> Optional[list[tuple[str, str]]]`.
- `expand_sources(paths, opts) -> (pss_paths, units)`: for each path ask
  contributors in entry-point-name order; first non-None wins; result is
  checked `list[(str,str)]` (reuse `_checked`).
- Call it inside `translate()` before `parser.parse` (§2.7) so `compile`,
  `Check` and `testing` all see it; claimed units go to `Parser.parse`
  through a new `units=` argument (decision 9), so their diagnostics are
  not labelled as prelude errors. Report errors alongside
  `prelude_error_report()`.
**Test** (pssc): extend `tests/plugins/pssc_fixture_plugin` with a
`pssc.sources` contributor claiming `.txt` (returns a tiny PSS component) and
a broken one; tests in `test_plugin_integration.py` with
`install_plugin`/`discovering`: claimed file compiles, unclaimed `.txt` still
fails as today, broken contributor reported not fatal, `PSSC_NO_PLUGINS=1`
disables it. A unit test with `sources.register` for the fast path.
**Doc** (pssc): a section in pssc's plugin docs next to `pssc.preludes`.
**Exit**: pssc PR reviewed by owner; psslift's ivpm dep can point at it.

### P1a — Input layer and sequence model

**Build**
- `frontend.py`: `load(argv_like) -> Frontend(compilation, source_manager,
  diags)` over `pyslang.driver.Driver` (§2.1): user `-f`, `+incdir+`,
  `+define+`, and `--uvm PATH` added as `+incdir+PATH` plus `PATH/uvm_pkg.sv`;
  default `packages/uvm/src` when present. Elaboration diagnostics become
  `elaboration` report rows.
- `loc.py`: `Loc` from a slang `SourceLocation`, with macro name via
  `SourceManager.isMacroLoc`/`getMacroName` and the expansion site (port
  the idea of `_macro_key`, sphinx-systemverilog `uvm.py:3644`).
- `model/uvm/classes.py`: classify every class by walking `baseClass` to a
  `uvm_pkg` class (`uvm_sequence_base`, `uvm_sequencer_base`,
  `uvm_agent`, `uvm_component`, `uvm_test`, `uvm_sequence_item`,
  `uvm_reg_block`, `uvm_reg`). Only what P1 needs; P2/P3 extend it.
- `model/__init__.py`: dataclasses `SeqClass`, `RandField`,
  `ConstraintBlock`, `Field`, `Agent`, `SeqrMember`, `Env`, `Inst`,
  `RegBlock`, `Reg`, `RegField` per design §5, all frozen, all with `Loc`.
- Sequence discovery: all classes deriving (transitively) from
  `uvm_sequence_base`; `item_type` from the `uvm_sequence #(REQ)`
  specialization; `p_sequencer` from the `` `uvm_declare_p_sequencer ``
  expansion (a class property named `p_sequencer` of class type).
- Rand fields incl. inherited (with declaring class), `randMode`,
  `rand_mode(0)` calls in the class body.
- `outputs`: write-only scan over the body statements (re-implemented
  §3).
- `BodyClass`: `abstract` (virtual class), `reactive` (`forever`, or
  `get_response`/`peek` in a loop with no start), else `leaf` (P3a refines
  to `compositional`).
**Test** (`tests/model/`, level 1): against a P1 subset of Bench A (start
it here: two leaf sequences, a derived one, a reactive one, an abstract base;
`requires_uvm`) and against the ported stub UVM for the fast variants.
Assert field by field. Frontend tests: nested `-f`, relative paths,
`+define+` with values, missing file located as an `elaboration` row.
**Exit**: `LiftModel` for the subset matches expected; no pyslang import
outside `psslift/frontend.py` and `psslift/model/`.

### P1b — Types, constraints, leaf actions, PSS writer

**Build**
- `lift/ir.py`: small PSS IR (types: `Bit(w)`, `Int(w)`, `Enum`, `Str`,
  `Struct`, `Array`; expressions; constraints incl. `soft`, `dist`, `in`,
  implication, if/else, foreach, unique; actions with `extends`, fields,
  `lock`, constraint blocks with residual comments, `exec body`; imports).
- `model/types.py` per design §6.2 table; each refused row returns a
  `Refusal(category="type", rule="§6.2", ...)`.
- `model/constraints.py` per §6.3: walk bound `ConstraintList`; per item →
  lifted IR or `Residual(sv_text, loc, reason)`; width/sign from bound
  operand types; explicit casts across widths; `solve before` dropped with a
  note (ruling 3); `DisableSoftConstraint`/`constraint_mode` → whole block
  residual.
- `lift/actions.py`: one action per concrete non-reactive sequence, name per
  ruling 1, `extends` mirroring SV inheritance (abstract base → abstract
  action), import `psslift_<cls>(string inst, <fields in decl order>)`,
  output getters `psslift_<cls>_get_<f>()`.
- `lift/pss_writer.py`: deterministic text (sorted where order is not
  semantic), residuals as `// residual (file:line): <sv>` comments.
- Check on day one (§2.8) that `import target function` is blocking in the
  `pssc build` image; if not, use the form that is.
**Test**
- Level 2 writer goldens from **hand-built** `LiftModel`s (no pyslang):
  one golden per design §6.2/§6.3 row, plus the §6.4 `wr_seq` example
  verbatim. Golden harness with `PSSLIFT_GOLDEN_REGEN=1`.
- Every golden is parsed by `pssparser` with zero warnings (parametrized
  test), and compiled by `pssc compile -t op-model-sv-vm` and `pssc build
  --api` + `pssc sv-api` (subprocess; `pssc` is a test dep, so the layering
  rule holds).
- Model-to-IR tests on Bench A subset: each §6.3 row lifted or residual as
  expected.
**Doc**: `docs/rules.md` — the §6.2 and §6.3 tables as user reference, each
row with a lifted example quoted verbatim from a golden (doc-example test).
**Exit**: all rows covered by a golden; pssparser and pssc accept every one.

### P1c — Glue, host sequence, report, flow template

(Since 2026-12-23 the glue is built on pss-uvm-pkg, and `psslift_pkg.sv` is
gone: `pss-uvm-pkg-plan.md` §2.)

**Build**
- `lift/sv_writer.py`: `<env>_lift_glue_pkg.sv` per design §7.1 —
  `class <env>_lift_imp extends <root>_imp_base #(uvm_object)`; one task per
  import: find agent via `psslift_find #(T)::at(inst)` (static SV in
  `share/sv/psslift_pkg.sv`, cached `uvm_root::find` + `$cast`), create via
  `type_id::create`, **pinned** `randomize() with { f == local::f; ... }`,
  `uvm_error` naming the class and values on failure, `start(seqr)`; arrays
  pin with `foreach`, enums cast, structs reassembled; output getters from an
  assoc array keyed `(inst, class)`; `pss_mem_if` methods `uvm_fatal` stubs
  (§7.1.1).
- Host sequence and test (§7.2) from the WB DMA template (§2.9):
  `pssvm::load()`, listener, `<root>_rt::create(vm, imp)`, export from
  `+psslift.export=`, root from `+psslift.root=`.
- `lift/flow_writer.py`: `flow.yaml` reproducing the §2.9 command sequence
  with the user's filelist and simulator (Verilator default).
- `lift/report.py`: `lift-report.json` (versioned schema in
  `docs/schemas/lift-report.schema.json`) and `.md`; header states the §6.1
  visibility limits; `psslift.toml.suggested`.
- `config.py`: `psslift.toml` keys (sequencer for a sequence, skip,
  force-lift, rename, residual) each mapping to a report row kind.
- `cli.py uvm`: wires P1a→P1c; `--strict` exit code (category `constraint`
  or `body`).
**Test**
- SV goldens from hand-built models; each SV golden is parsed by
  `pyslang` together with UVM and the sv-api output for the matching PSS
  golden (elaboration-clean, no simulator).
- Report: JSON validates against the schema; every refusal has a located
  `Loc`; `--strict` exit codes; `.suggested` lines round-trip through
  `config.py` and clear their rows.
- CLI end-to-end on Bench A subset into `tmp_path`.
**Doc**: `docs/glue.md` (how the glue works, pinned randomize contract),
`docs/report.md` (row categories, toml keys), `docs/cli.md`.
**Exit**: `psslift uvm` on Bench A subset writes all §7 outputs; outputs
elaborate.

### P1d — Fixture bench A and the simulation proof

**Build**: `tests/fixtures/bench_a/` (P1 content): `wb_agent` ×2, `irq_agent`,
leaf sequences covering every §6.2 row (incl. refused), constraint blocks
covering every §6.3 row (one function-call residual, one `soft`), a derived
sequence, a reactive slave sequence, a TLM-only env with a trivial driver
that records items, an item `check()` method evaluating the SV constraints,
covergroups on item fields (needed for O1/§14 metrics). Verilator- and
xezim-buildable in seconds. `tests/simutil.py`: compile+run helper writing
logs to `tmp_path`.
**Test** (`sim` marker; skip if no `verilator`)
- Level 3 differential: generated test runs an export traversing each
  lifted action N times; zero residual refusals; every recorded item passes
  `check()`; native runs N times; per-field value support compared (equal
  min/max/value-set within tolerance for small domains).
- Level 4 mutation: delete one lifted constraint from the generated PSS →
  at least one pinned-randomize refusal in the log.
- Same Level 3 on xezim (`xezim` marker) via dv-flow `run_sim`.
**Doc**: `docs/quickstart.md` walking Bench A from `psslift uvm` to a
passing Verilator run (commands quoted from the test).
**Exit**: P1 row of design §0 can be marked done.

### P2 — Component tree, pools, instance paths

**Build**: `model/uvm/tree.py`: walk `build_phase` of `--env`'s class
(and, recursively, of each created child's class) for creation sites
(`T::type_id::create("name", this)`, `new("name", this)`), assigning to a
class member, giving `Env`/`Inst` with names and paths; conditional creation
(`if (is_active)`) kept with its condition and reported; factory overrides
visible in the text (`set_type_override_by_type`, `T::type_id::set_*`)
collected (reference: sphinx-systemverilog `uvm_tree`, `UvmOverrides`);
agent detection (derives from `uvm_agent` or holds a
`uvm_sequencer #(T)` member); `lift/components.py`: one component type per
relevant class, `resource <member>_r`, `pool [1]`, `bind *`, `string inst`
(ruling 4), `exec init_down` assigning paths; sequencer binding order per
design §6.5 (p_sequencer → `start()` sites across the bench via
`model/uvm/seqr.py` (port of `resolve_sequencers` rules, §2.3) → toml → root with `unbound-sequencer`); report
overrides that change rand fields.
**Test**: Level 1 tree asserts; goldens for env component; sim: two
instances of `wb_agent` — export with `comp == m_tgt` constraint runs on the
right sequencer (driver records instance path); `+psslift.root=` override.
**Doc**: rules.md §component tree; report rows `unbound-sequencer`,
`override`.
**Exit**: instance-steered traversal verified in sim.

### P3a — Virtual sequences to activities

**Build**
- `model/uvm/walker.py`: psslift's body walker over bound statements,
  producing an activity tree with node kinds SEQUENCE (`start()` and the
  `` `uvm_do*``/`` `uvm_send``/`` `uvm_create`` family, recognised by macro
  provenance plus the expanded calls), ITEM, FORK (join kind), LOOP
  (repeat/for/foreach/while/forever), DECISION/BRANCH (if, case),
  **RANDCASE** (`RandCaseStatement`: weights and arms), DELAY, WAIT,
  OBJECTION, CALL (own task, followed one level to classify), CONFIG,
  OTHER. Reference: sphinx-systemverilog `ACT_*` and its statement
  handling; `randcase` is new here.
- File a wpk to-do for sphinx-systemverilog: "add `randcase` to
  `model/uvm.py`'s activity tree (psslift has it in `walker.py`)". A note
  only; psslift does not wait on it.
- `model/bodies.py`: whole-body classification per design §6.6 table; first
  out-of-subset node reported with location and macro; fallback to leaf.
  `model/uvm/seqr.py` turns `p_sequencer.m_init.m_seqr` into a component
  path for sequences as well as component tasks.
- `lift/actions.py`: compound action with activity (traversal, `with`,
  `parallel`, `repeat`, `repeat (i : N)`, `foreach`, `if`, `match`,
  `select`); placed in the env component for virtual sequencers.
- `--shift sequences` hook left for P3b.
**Test**: Bench A gains a virtual sequence (fork/join, repeat, randcase, if
on rand, `uvm_do_with` on both agents by member path) plus a mixed one that
must fall back to leaf. Goldens per table row. Level 5 sim: start order and
multiplicities per sequencer equal native over seeds (counts and ordering
constraints, not values).
**Doc**: rules.md activities table; the "split the sequence" guidance for
the expectation-gap risk (design §12).
**Exit**: Level 5 green; fallback rows located.

### P3b — Lift-and-shift for tests and phases; first hour

**Build**
- `model/bodies.py` segmenter (design §6.9 rules 1–7): statement
  classification, maximal untranslated runs → segments, locals crossing
  segments (dataflow over the body: def-before-use across segment
  boundaries) → action fields + import args/outputs, refused-type locals
  merge segments (report names the local), objection bracket dropped,
  waits → shared `psslift_wait_a`, config knobs → `rand` + `default`
  constraint, reg accesses as segments (until P4/P5).
- Segment naming per ruling 7 (`<test>_s<N>_a`; honour `// psslift: name`).
- `sv_writer.py`: per-segment class holding a handle to the test/component
  (`pss_uvm_handle`), body pasted **verbatim** with `` `line `` directives
  pointing to the original file/line so errors and `uvm_info` locate in the
  user's source; generated test `extends` the user's test so
  `build_phase` config is in force.
- `lift/explore.py` + `psslift explore`: per-sequencer `select` groups and a
  `parallel` across agents; report lists lifted actions no lifted test
  traverses.
- `--shift tests|sequences|all`.
**Test**: Bench A gains the two §6.9 tests (sequence-only, and
`dma_smoke_test`-shaped with reg-model setup, knob `repeat`, fork across
agents, wait, status poll, a crossing local, a refused-type local). Goldens
for the §6.9 example. Level 5b sim: defaults pinned → item trace and
register trace identical to native, item for item; released → every run
passes the checker and ≥1 run differs. `explore.pss` compiles and runs.
**Doc**: `docs/first-hour.md` — design §13 as a tutorial on Bench A, every
command from a test; time each step on Bench A and record it.
**Exit**: the first-hour script runs on Bench A in CI end to end.

### O1 — `psslift observe` (after P1d)

**Build**: `share/sv/psslift_observe_pkg.sv`: a `uvm_tr_database`
subclass recording sequence/item begin/end with nesting; `uvm_reg_cbs`
on all regs; sequence and phase callbacks; config_db reads and overrides in
force; writes trlog (check the trlog format pssc's debugger reads and
reuse it). Python `observe/`: run the suite (per-test plusargs from a list
or the filelist's tests), read traces, write the PSS-free report (families,
value support, concurrency matrix, redundant tests, never-started sequences,
knobs per test). Zero bench edits: one package in the compile + plusargs.
**Test**: Bench A suite observed under Verilator; report asserted against
known families/redundancies planted in Bench A; zero-edit check (bench
files untouched, hash before/after).
**Doc**: `docs/observe.md`.
**Exit**: report on Bench A correct; feeds dynamic facts into `LiftModel`
(dynamic wins, reported).

### P4 — Register model

**Build**: `model/regs.py` interpreter over bound statements of `build()`
(constant folding via slang `ConstantValue`, constant-bound `for` → array
count/stride from affine `add_reg` offsets, `uvm_reg_field::configure`),
refusal per block; un-blackbox `uvm_reg_block` for psslift's tree read.
Writer: `reg_group_c`, `reg_c<struct>`, arrays, nested groups,
`@hdl_path`, `set_handle` from `+psslift.base.<block>=`. Glue: `pss_mem_if`
over `uvm_reg_map` front door or user object (toml).
**Test**: Bench A reg block in generator style (+ a PeakRDL-uvm generated
one as a second fixture); goldens; **pssc `reg_layout.collect_accessors`
accepts the output** (subprocess script, not import); Level 6 sim: every
register's lifted offset equals `get_address()` at run time. Rung 3: lift
WB DMA's reg model and compare against its hand-written PSS register model.
**Doc**: rules.md registers section; glue.md memory primitives.
**Exit**: offset equality for every register of Bench A.

### P5 — Register sequences to exec bodies

**Build**: §6.8 statement subset → `exec body` over P4 groups; status
checks dropped with note; `uvm_info` → `message()`; otherwise leaf. In
P3b segments, reg accesses now lift instead of opening segments.
**Test**: Bench A `uvm_reg_sequence`; goldens; Level 6b: same bus trace
from the SV sequence and from the lifted exec body compiled through
`op-model-c` (C harness as pssc's HAL fixture).
**Doc**: rules.md register sequences; a "to firmware" example.
**Exit**: bus traces equal.

### O2 — Induction and the three-tier suite

**Build**: trace tree per run → align to the static skeleton (P3a/P3b);
merge seeds (count → range, choice → `select`, value → set); family
collapse; observed-vs-allowed diff (value support vs constraints, agent
concurrency vs pools, unchosen enum items, Daikon-style invariants as
hypotheses); toml decisions per row; pssunit suite writer: tier 1 pinned
reproductions, tier 2 released families, tier 3 gap scenarios (or the
solver's refusal) — all `pssunit_pkg::test_a`-derived, with provenance
annotations.
**Test**: Bench A with planted gaps; tier 1 reproduces traces item for
item; tier 2 hits new covergroup bins; tier 3 reaches marked holes;
metrics harness `psslift/bench/` produces the subsumption/generalization/
factorization numbers.
**Doc**: `docs/suite.md`; design §14.6 debug/coverage criteria checked off
in the plan with the test that proves each.
**Exit**: §14.6 criteria each have a passing test or an explicit gap row.

### O3 — Coverage closure

**Build**: read simulator UCIS + pssunit `.cdb` via covsight; uncovered bins
→ steering constraints through pssc's M9 inference/cut-points (pssc-side API
need identified first; may need a pssc PR).
**Test**: on rung 2, coverage closure in fewer cycles than the original
suite on its own covergroups (the metric, recorded).
**Doc**: `docs/coverage-loop.md`.

### P6 — dropped

The design's P6 (split sphinx-systemverilog into an `svmodel` package for
psslift) is moot: psslift reads pyslang directly (§2.0). If, after P3b, the
two UVM readers look worth sharing, that is a new proposal from the code
that then exists, not a step here.

## 6. Testing strategy (summary across steps)

| Level | What | Marker | Runs |
|---|---|---|---|
| 0 | layering, package layout, dependency floors, docs examples | — | every commit |
| 1 | `LiftModel` from Bench A (pyslang only) | `uvm` (skip without UVM src) | every commit |
| 2 | PSS/SV writer goldens from hand-built models; pssparser + pssc accept | `golden` | every commit |
| 3 | differential sim per lifted action | `sim` | every commit (Verilator), `xezim` leg in CI |
| 4 | mutation: dropped constraint must be caught | `sim` | every commit |
| 5 / 5b | activity order; lift-and-shift trace identity and release | `sim` | every commit |
| 6 | register offsets; exec-body bus trace via op-model-c | `sim`, `c_toolchain` | every commit |
| 7 | plugin via `pssc.sources` (installed into temp prefix) | `plugin` | every commit |
| R | ladder rungs 2/4/5 + metrics harness | `slow`, env-gated (`PSSLIFT_UBUS`, `PSSLIFT_OPENTITAN`) | nightly / on demand |

Golden policy (from pssc): regenerate only with an intended output change,
in the same commit, diff reviewed. Every refusal is located; a `ValueError`
is a tool bug and a test asserts no tool path raises one on the fixtures.

## 7. Documentation plan

| Page | Content | Lands in |
|---|---|---|
| README.md | what, install (`pip`/ivpm), 3-command example | S0, refreshed P1d, P3b |
| docs/quickstart.md | Bench A end to end | P1d |
| docs/cli.md | every subcommand and flag (doc test checks flags) | P1c, grows |
| docs/rules.md | §6.2–§6.9 tables with golden-quoted examples | P1b → P5 |
| docs/glue.md | generated SV, pinned randomize, plusargs, mem primitives | P1c, P4 |
| docs/report.md + schema | report rows, categories, toml keys | P1c |
| docs/first-hour.md | §13 tutorial with measured times | P3b |
| docs/observe.md, suite.md, coverage-loop.md | O1–O3 | O1–O3 |
| docs/design/psslift-design.md | design (moved here in S0) | S0 |
| AGENTS.md | contributor/agent rules | S0 |

All shell blocks in docs are quoted verbatim from tested files or checked by
`test_doc_examples.py`.

## 8. Bench ladder schedule

- **Rung 1** (Bench A): grows with each step as listed above.
- **Rung 2** (fwvip, `/repos/featherweight-vip/*`): after P3b. Add
  covergroups first, then O1, then lift; first honest timing of the hour.
  Add as ivpm deps (`fwvip-wb`, `fwvip-example-uart16550`, ...).
- **Rung 3** (`examples/fw_wb_dma_uvm`): glue oracle in P1c; reg-model
  comparison in P4.
- **Rung 4** (ubus, `PSSLIFT_UBUS=path`, not vendored): after P3b; public
  demo.
- **Rung 5** (OpenTitan, xezim, static lift + observe only): after P4/O1;
  expect it to break pyslang elaboration, macros, the reg interpreter; each
  breakage becomes a Bench A case.

## 9. Owner rulings (design §11)

All decided 2026-12-02.

| # | Ruling | Decision | Affects |
|---|---|---|---|
| 1 | naming conventions | **agreed**: `_a`, `_r`, `_c`, `psslift_<cls>`; toml renames | P1b goldens |
| 2 | residuals carried by default | **agreed**: carry; `--strict` refuses | P1c |
| 3 | `solve before` | **drop with a note for now**; whether PSS needs solve ordering, or psslift/pssc adds it as an extension, is a question in §11 | P1b |
| 4 | `string inst` field | **agreed for now**; executor-based routing is a request to pssc in §11 | P2 |
| 5 | own repo | settled (`psstools/psslift` exists) | — |
| 6 | shift sequences by default | **agreed (opt-in), provisional**: revisit with what the example benches show (rungs 2–4) | P3b |
| 7 | segment naming | **agreed**: `<test>_s<N>_a`, honour `// psslift:` comment | P3b |

Plan-level items, all decided 2026-12-02 (owner took the recommendations):

| # | Item | Decision | Where |
|---|---|---|---|
| 8 | UVM reader: port or write | port statement walker and sequencer rules from sphinx-systemverilog with attribution (header + `NOTICE`); write class classification and component tree fresh against Bench A | P1a, P2, P3a |
| 9 | P0 units | new `units=` argument to `Parser.parse`, so errors in lifted text are not reported as prelude errors | P0 |
| 10 | pssc for development | local editable checkout in psslift's `ivpm.yaml` | S0 |
| 11 | O1 timing | after P1d (shares Bench A, its covergroups and recorder) | §1 |
| 12 | sim tests in CI | non-sim tests every push; Bench A sim (Verilator, xezim) on PRs and nightly | S0 |
| 13 | design doc home | S0 moves it here; pssc-debug's copy becomes a one-line pointer (an edit in pssc-debug, made at S0) | S0 |
| 14 | xezim | **stop using xezim** (decided at P1d): Verilator is the only simulator; the xezim leg of P1d and of ruling 12 is dropped. pssc's SV function named `global` (a reserved SV keyword) is kept as a written request, not sent | P1d, CI |

## 10. Risks specific to the plan

- **Cross-repo coupling**: only P0 (pssc) is a PR to another repo. Until
  it merges, the `psslift` CLI path works without it.
- **Owning a UVM reader**: psslift now carries its own UVM class/tree/body
  reading (§2.3), roughly the part of sphinx-systemverilog's 4,400-line
  `uvm.py` the lift rules need. Mitigation: scope it to what a §6 rule reads,
  port proven algorithms with attribution, and drive it from Bench A and
  the ported `uvm_tb` fixtures from day one. P1a–P3a estimates grow
  accordingly.
- **UVM under Verilator**: some UVM features need concessions; the WB DMA
  flow shows what works. Bench A uses only that subset; xezim leg catches
  the rest.
- **sv-api blocking imports** (§2.8): verify in P1b before the glue shape is
  fixed.
- **Verbatim segments** and `` `line ``: verify Verilator and xezim both
  honour `` `line `` in included class bodies, or locate via comments.

## 11. Requests and questions for pssc

Notes to turn into pssc requests (issues or a pssc design note) when the
step that needs them is reached. Each says what psslift needs and why.

1. **`pssc.sources` entry-point group** (P0). Being built by us in
   `packages/pssc`; see P0.
2. **Executor-based import routing** (ruling 4). Today a lifted component
   carries `string inst` (the UVM instance path) and every import passes
   `comp.inst` so the glue can find the sequencer. Request: let an import
   call carry its calling component instance (an executor id or instance
   path) to the SV side, so `sv-api`'s generated `<root>_imp_if` methods can
   learn the instance without a user-visible field. pssvm's executor
   mechanism (a request carries its executor id, mapped with `exec_path`)
   is the likely basis. Needed by: nothing in v1; removes the `inst` seam
   from every lifted component. psslift-side change is glue-only.
3. **Solve ordering** (ruling 3). SV `solve a before b` changes the
   distribution, not legality. psslift drops it with a note, so lifted
   actions' value distributions can differ from the native sequence's (the
   Level 3 differential test will show by how much on Bench A). Questions:
   (a) does PSS 3.x have, or need, a solve-order construct; (b) if not,
   should pssc accept it as an extension (an annotation such as
   `@solve_before(a, b)` on a constraint block, or a statement), and would
   pssc's solver honour it for distribution. Gather evidence first: how
   often `solve before` appears on rungs 2, 4 and 5, and the distribution gap
   it causes on Bench A.
4. **`sv-api` type limits** (§2.8), only if the benches need them: struct
   arguments, string results. Raise with counts from the report rows that
   hit them.

## 12. Examples (X1, X2)

Bench A (`tests/fixtures/bench_a`) is a test fixture: it is built to hit
refusals, so its lift reports 17 errors and 10 warnings. That is the wrong
first thing for a user to see. `examples/` holds benches a user reads, copies
and runs, each lifting the way a real bench should.

### X1: `examples/dpram/` (first example, now)

A dual-port RAM with one bus agent per port and a scoreboard. Chosen because
it shows every feature lifted so far (P1–P3a) on a DUT whose result is
checked by the bench itself: the scoreboard compares read data with a model
of the memory, so a lifted run passes only if lifted stimulus is legal and
the bench's checks still hold. It needs only P1–P3a.

**Build**

```
examples/dpram/
  README.md            walkthrough: the bench, lift, run native, run lifted,
                       write a new scenario in PSS (doc-checked)
  dpram.f              filelist (+incdir+, the rtl and tb files); the lift and
                       the native build both use it, so it exercises -f
  rtl/dpram.sv         2 ports, 1 KiB, byte enables, read-during-write rule
  tb/dpram_tb_pkg.sv   item (rand addr/data/be/we, constraints: aligned,
                       in range, be non-zero), driver, monitor, agent,
                       scoreboard, env (port_a, port_b agents), sequences,
                       virtual sequencer and virtual sequences, tests
  tb/dpram_tb_top.sv   top, interfaces, config_db vifs
  psslift.toml         answers for anything the lift asks (aim: empty)
  flow.yaml            dv-flow: every way of running the example (below)
  scenario.pss         a scenario not in the UVM bench, written against the
                       lifted actions (see below)
```

Sequences cover what lifts today: leaf sequences with `randomize() with`
(write, read, burst write with `rand int unsigned len` and a `foreach`
constraint), a sequence whose constraint uses `inside` and `dist`, and
virtual sequences using `fork/join`, `repeat`, `foreach` over an array and
`randcase` (`vseq_fill_check`, `vseq_port_mix`). No `solve before`, no
statement outside the activity table, so the lift has zero errors; any
warning that remains is named in the README with the reason.

`scenario.pss` is the payoff: a cross-port scenario, e.g. port A writes a
region while port B reads it in parallel (`parallel` with `comp` steering
to each port), written in PSS in ~20 lines, run through the lifted model,
and checked by the bench's unchanged scoreboard.

Lift output is not checked into `examples/`; the `lift` task generates it
into the dfm rundir (git-ignored).

**Running: dfm only.** Every step a user or a test runs goes through `dfm`,
from `examples/dpram/`; no README step and no test calls `psslift`,
`pssc`, Verilator or the simulation binary directly. `flow.yaml` (package
`dpram`, imports `hdlsim.vlt`) has these tasks:

| Task | Does | Parameters |
|---|---|---|
| `native` | build the bench from `dpram.f` and run a UVM test natively | `test`, `seed` |
| `lift` | run `psslift uvm -f dpram.f ...` (a dv-flow shell task); output and lift report in the rundir | — |
| `lifted` | build and run the lifted model: needs `lift`, uses the generated flow's tasks (`pss-api`, sim build, `run`) | `export`, `count`, `seed` |
| `scenario` | as `lifted`, with `scenario.pss` added to the pssc sources and its action as the export | `count`, `seed` |

So the README reads `dfm run native`, `dfm run lift`, `dfm run -D
export=dpram_env_c::vseq_fill_check -D count=5 lifted`, `dfm run scenario`.
How `lifted` reuses the generated flow is settled in step (2) below: either
dfm imports the generated package from the rundir, or psslift gains an
option to emit its tasks as a fragment the example flow includes. If neither
works cleanly in dfm, that is a psslift change (the generated flow must be
usable from a user's own flow), not a reason to call tools directly. The
`dv-flow-manager` skill is the reference for flow authoring.

As the README says for Bench A, dfm exits 0 even when the simulation ends in
`UVM_FATAL`; the README and the tests read the run's `sim.log` for the
verdict.

**Test** (`tests/examples/test_dpram.py`)

| Test | Marker | Proves |
|---|---|---|
| lift reports 0 errors; the warning rows are exactly the README's list | — | the example lifts cleanly and the README says so truthfully |
| generated PSS/SV/flow byte-exact under `tests/golden/examples/dpram/` | `golden` | output changes are reviewed |
| pssc compiles the lifted PSS plus `scenario.pss` | `integration` | the scenario is legal against the lifted model |
| native `dpram_smoke_test` and each virtual sequence pass | `sim`, `uvm` | the bench itself is sound |
| each leaf export, each lifted virtual sequence, and `scenario.pss` run lifted; scoreboard reports 0 mismatches and no `UVM_ERROR`/`UVM_FATAL` | `sim`, `uvm` | lifted stimulus drives the real bench and its checks hold |
| lifted vseq start order per sequencer matches native over N seeds | `sim`, `uvm`, `slow` | same check as Bench A's P3a.6, on the example |

`tests/unit/test_doc_examples.py` gains `examples/*/README.md` in its page
list, so README code blocks that quote a repo file stay verbatim, its
`psslift` command lines use only real flags, and its links resolve. The sim
tests run the README's commands (read from the README's fenced blocks), not
a copy, so the walkthrough is what is tested. Every sim test calls
`packages/python/bin/dfm run ...` in `examples/dpram`, with output in a
per-test rundir and `dfm.log`, as `tests/sim/test_bench_a_vlt.py` does.

**Doc**

- `docs/examples.md`: one row per example (what it shows, steps it needs,
  how long the lifted run takes), linking to each README.
- `docs/quickstart.md` switches from Bench A to `examples/dpram`.
  Bench A stays as the fixture and is mentioned under "what refusals look
  like" in `docs/report.md`.
- `README.md` (repo root) links the example.

**Exit**: all tests above pass (non-sim in CI on push, sim on PR/nightly);
a fresh checkout after `ivpm update -a` can follow the README end to end;
plan §1 row X1 updated.

**Order of work**: (1) write the bench and `flow.yaml`'s `native` task,
make native tests pass under `dfm`; (2) add the `lift` and `lifted` tasks
(settle how the generated flow is reused), lift, fix bench style or psslift until 0 errors (a psslift
gap found here becomes a Bench A case first, then the fix); (3) lifted sim
tests; (4) `scenario.pss`; (5) README, docs, goldens.

### X2: `examples/fwvip_wb/` (second example, after X1)

A real bench: the fwvip-wb UVM env (`tests/uvm/env`, `tests/uvm/tests`:
vseq lib, virtual sequencer, scoreboard, b2b transactor top), pulled as an
ivpm dep (`/repos/featherweight-vip/fwvip-wb.git`), never vendored. The
example directory holds only the filelist, `psslift.toml`, a README, a
scenario and a `flow.yaml` with the same task names as X1, run with `dfm`.
fwvip-wb's own `tests/uvm/*/flow.yaml` are reused where dfm can import them. This is ladder rung 2 (§8).

1. **Scout** (half a day): lift statically, record report counts by rule in
   this section. fwvip-wb's sequences assign item fields procedurally
   (`t.adr = ...; finish_item(t)`) rather than with `randomize() with`, so
   expect `body` rows; each gap becomes a Bench A case before it is fixed.
2. **Decide** with the owner from the counts: ship as "lifts with N
   documented refusals", or fix psslift first.
3. Full lifted run needs P3b (tests and phases); until then the example
   lifts sequences and virtual sequences only.

### Owner decisions (2026-12-02, all as recommended)

- **E1** DUT: dual-port RAM.
- **E2** quickstart moves from Bench A to `examples/dpram`; Bench A stays
  the fixture and is cited in `docs/report.md` for what refusals look like.
- **E3** X1 goes before P3b.
- **E4** the examples run only through `dfm` (see "Running: dfm only").

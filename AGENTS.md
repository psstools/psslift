# Environment

Prefix commands with `direnv exec . <command>` to get the ivpm environment.
If direnv is not approved, use the vendored venv directly:
`PYTHONPATH=src packages/python/bin/python -m pytest`.
`ivpm update -a` builds `packages/`: the venv, pssc as a source checkout in
`packages/pssc` (installed editable), the UVM library in `packages/uvm/src`,
and Verilator.

Send build, simulation and test output to a log file and read its tail or a
grep, not the whole log.

# Package

This is **psslift**: it reads a UVM testbench through pyslang and writes PSS,
SV glue and a lift report. Import root `psslift`, source under
`src/psslift/`. The design is `docs/design/psslift-design.md`; the plan and
its status table are `docs/plan/psslift-impl-plan.md` (update §1 there as a
step lands; the design keeps no status table of its own).

## Layering (tests/unit/test_layering.py)

- psslift never imports `pssc` or `sphinx_systemverilog`. pssc is a test
  dependency: tests run `pssc` on lifted output, and pssc discovers psslift
  through the `pssc.sources` entry point (`psslift.pssc_plugin`).
- `psslift.lift` never imports `pyslang`. Only `psslift.frontend` and
  `psslift.model` do, so the writers are tested from hand-built `LiftModel`s.
- `import psslift` and `import psslift.cli` do not load pyslang
  (tests/unit/test_package_layout.py).

sphinx-systemverilog's `model/uvm.py` is reference material (Apache-2.0).
A ported algorithm gets a header comment naming the source file and an
entry in `NOTICE`; psslift owns the result and its tests.

## A refusal says where

Everything psslift does not lift is a row in the lift report with its SV
location (`file:line:col`, and the macro expansion when there is one), the
reason, the rule that refused it, and a suggestion. A refusal is a
`psslift.diag.Refusal`; a bare `ValueError` is a psslift bug, never the
bench's.

## Golden snapshots

Generated PSS and SV for the fixture benches are kept byte-exact under
`tests/golden/`. Regenerate only alongside an intentional change to the
output, in the same change, with the diff reviewed:

```
PSSLIFT_GOLDEN_REGEN=1 packages/python/bin/python scripts/regen_golden.py
```

Never regenerate to make a refactor's failing test pass. Snapshots prove
sameness, not correctness: the simulation tests (`-m sim`) are what show the
lifted model drives the bench.

## Plugin testing

The `pssc.sources` entry point is tested against a really-installed psslift
(marker `plugin`), as pssc tests its own plugins
(`tests/unit/test_plugin_integration.py` in pssc: `install_plugin`,
`discovering`). Set `PSSC_NO_PLUGINS=1` to check pssc without it.

## Documentation that is checked

The user pages are `docs/*.md` (Markdown through myst_parser).
`tests/unit/test_doc_examples.py` fails if a code block whose first line is
`# <repo file>` is not verbatim in that file, if a `psslift` command line
shows a flag its `--help` does not offer, or if a relative link dangles.
Fix the doc, not the source. `make -C docs html` builds the docs.

## Dependency floors

`tests/unit/test_dependency_floors.py` lists every pyslang API psslift calls
with the release it needs; add a row when you call a new one.

## Markers

`sim` (Verilator), `uvm` (needs `packages/uvm/src`), `golden`,
`plugin`, `slow`, `integration`. CI runs `-m "not sim"` on
every push and the simulator tests on pull requests and nightly.

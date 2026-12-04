"""Importing psslift and its CLI stays cheap: pyslang is loaded only when a
command needs it, so ``psslift --help`` works and is fast without it."""

import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _modules_after(stmt: str) -> set:
    code = f"import sys; {stmt}; print('\\n'.join(sys.modules))"
    out = subprocess.run([sys.executable, "-c", code], check=True,
                         capture_output=True, text=True,
                         env={"PYTHONPATH": str(ROOT / "src")}).stdout
    return set(out.split())


def test_import_psslift_does_not_import_pyslang():
    mods = _modules_after("import psslift")
    assert "pyslang" not in mods


def test_import_cli_does_not_import_pyslang():
    mods = _modules_after("import psslift.cli, psslift.pssc_plugin")
    assert "pyslang" not in mods


def test_version_is_the_one_pyproject_reads():
    import importlib

    import psslift
    v = importlib.import_module("psslift.__version__")

    proj = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert proj["tool"]["setuptools"]["dynamic"]["version"] == {
        "attr": "psslift.__version__.version"}
    assert psslift.__version__ == v.version == v.BASE + v.SUFFIX


def test_entry_points_name_real_callables():
    import importlib

    proj = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    targets = list(proj["scripts"].values())
    targets += list(proj["entry-points"]["pssc.sources"].values())
    for target in targets:
        mod, attr = target.split(":")
        assert callable(getattr(importlib.import_module(mod), attr)), target

"""Layering (design §3.2): psslift never imports ``pssc`` or
``sphinx_systemverilog``, and ``psslift.lift`` never imports ``pyslang``.

Adapted from pssc's tests/unit/test_layering.py: the scanner reads every
import form, including ``importlib.import_module`` and ``__import__`` with a
constant argument.
"""

import ast
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "psslift"


def _imports(root, top):
    """Yield ``(path, line, module)`` for every import of package *top*
    under *root*."""
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module or ""]
            elif (isinstance(node, ast.Call) and node.args
                  and isinstance(node.args[0], ast.Constant)
                  and isinstance(node.args[0].value, str)
                  and getattr(node.func, "attr", getattr(node.func, "id", ""))
                  in ("import_module", "__import__")):
                names = [node.args[0].value]
            for name in names:
                if name == top or name.startswith(top + "."):
                    yield path, node.lineno, name


def _found(root, top):
    return [f"{p.relative_to(ROOT)}:{line}: {mod}"
            for p, line, mod in _imports(root, top)]


@pytest.mark.parametrize("top", ["pssc", "sphinx_systemverilog"])
def test_psslift_does_not_import(top):
    assert _found(SRC, top) == []


def test_lift_does_not_import_pyslang():
    assert (SRC / "lift").is_dir()
    assert _found(SRC / "lift", "pyslang") == []


def test_scanner_finds_each_import_form(tmp_path):
    (tmp_path / "m.py").write_text(
        "import pssc.cli\n"
        "from pssc import x\n"
        "import importlib\n"
        "importlib.import_module('pssc')\n"
        "from .pssc import y\n"
        "import psscx\n"
        "__import__('pssc.sources')\n")
    got = [(line, mod) for _, line, mod in _imports(tmp_path, "pssc")]
    assert got == [(1, "pssc.cli"), (2, "pssc"), (4, "pssc"), (7, "pssc.sources")]


def test_pyslang_only_in_frontend_and_model():
    allowed = {SRC / "frontend.py"}
    found = [f"{p.relative_to(ROOT)}:{line}: {mod}"
             for p, line, mod in _imports(SRC, "pyslang")
             if p not in allowed and (SRC / "model") not in p.parents]
    assert found == []

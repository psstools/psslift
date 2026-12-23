"""psslift.lift.pss_writer: goldens from hand-built IR, and pssparser
accepts every golden (plan P1b.1)."""
import difflib

import pytest

from psslift.lift import ir
from psslift.lift.pss_writer import expr_text, write

import pss_cases

R = ir.Ref
REGEN = "PSSLIFT_GOLDEN_REGEN=1 packages/python/bin/python scripts/regen_golden.py"


@pytest.mark.golden
@pytest.mark.parametrize("name", sorted(pss_cases.CASES))
def test_golden(name):
    path = pss_cases.GOLDEN_PSS / f"{name}.pss"
    assert path.is_file(), f"no golden {path.name}; run: {REGEN}"
    want = path.read_text(encoding="utf-8")
    got = write(pss_cases.CASES[name]())
    diff = "".join(difflib.unified_diff(
        want.splitlines(True), got.splitlines(True), "golden", "written"))
    assert got == want, f"{path.name} differs (regen only for an intended " \
                        f"change: {REGEN}):\n{diff}"


@pytest.mark.parametrize("name", sorted(pss_cases.CASES))
def test_golden_parses_clean(name):
    """pssparser parses and links each golden with no marker at all."""
    pssparser = pytest.importorskip("pssparser")
    path = pss_cases.GOLDEN_PSS / f"{name}.pss"
    parser = pssparser.Parser()
    try:
        parser.parses([(pss_cases.UVM_PKG.name, pss_cases.UVM_PKG.read_text()),
                       (path.name, path.read_text(encoding="utf-8"))])
        parser.link()
    except pssparser.ParseException as e:
        pytest.fail(str(e))
    assert [f"{m['line']}:{m['col']}: {m['severity']}: {m['message']}"
            for m in parser.markers] == []


def test_deterministic_order():
    """Unordered declarations print sorted; fields keep their order."""
    f1 = ir.PssFile(components=(
        ir.Component("b_c", actions=(ir.Action("y_a"), ir.Action("x_a"))),
        ir.Component("a_c", fields=(ir.Field("z", ir.Bit()),
                                    ir.Field("y", ir.Bit()))),
    ))
    f2 = ir.PssFile(components=tuple(reversed(f1.components)))
    assert write(f1) == write(f2)
    text = write(f1)
    assert text.index("a_c") < text.index("b_c")
    assert text.index("x_a") < text.index("y_a")
    assert text.index("bit z;") < text.index("bit y;")


@pytest.mark.parametrize("e, want", [
    (ir.Binary("-", R("a"), ir.Binary("-", R("b"), R("c"))), "a - (b - c)"),
    (ir.Binary("-", ir.Binary("-", R("a"), R("b")), R("c")), "a - b - c"),
    (ir.Unary("!", ir.Binary("&&", R("a"), R("b"))), "!(a && b)"),
    (ir.Unary("-", ir.Lit(-3)), "-(-3)"),
    (ir.Index(ir.Binary("+", R("a"), R("b")), ir.Lit(0)), "(a + b)[0]"),
    (ir.Cond(ir.Cond(R("a"), R("b"), R("c")), R("d"), ir.Cond(R("e"), R("f"), R("g"))),
     "(a ? b : c) ? d : e ? f : g"),
    (ir.Binary("==", ir.In(R("a"), (ir.Lit(1),)), R("b")), "(a in [1]) == b"),
    (ir.Cast(ir.Bit(8), ir.Binary("+", R("a"), R("b"))), "(bit[8])(a + b)"),
    (ir.Lit(255, width=8, radix="h"), "8'hff"),
    (ir.Lit(5, radix="b"), "0b101"),
    (ir.StrLit('a"b\\'), '"a\\"b\\\\"'),
])
def test_expr_text(e, want):
    assert expr_text(e) == want


def test_bad_operator_is_a_psslift_bug():
    with pytest.raises(ValueError, match="binary operator"):
        expr_text(ir.Binary("===", R("a"), R("b")))

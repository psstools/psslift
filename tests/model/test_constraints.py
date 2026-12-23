"""psslift.model.constraints: Bench A's ``types_seq`` constraint blocks
through design §6.3 (plan P1b.3), and the lifted blocks printed as PSS that
pssparser accepts."""
from pathlib import Path

import pytest

from psslift import frontend
from psslift.frontend import load
from psslift.lift import ir
from psslift.lift import pss_writer
from psslift.lift.pss_writer import write
from psslift.model.uvm.sequences import sequences

pytestmark = [
    pytest.mark.uvm,
    pytest.mark.skipif(not frontend.REPO_UVM.is_dir(),
                       reason="packages/uvm/src absent"),
]

BENCH_A = Path(__file__).resolve().parents[1] / "fixtures" / "bench_a" / "bench_a.sv"

#: block -> its items as PSS text, one entry per SV item; "R: <reason>" for
#: a residual.
EXPECT = {
    "c_expr": [
        "t_bits < 8'd200;",
        "t_sbits >= -4;",
        "(t_ubyte & 8'hf) != 0;",
        "t_bits[3:0] == t_logic;",
        "t_bits[7] == 1'b0;",
        "t_ulong >> 2 < 100;",
        "t_fixed[1] != t_fixed[2];",
        "t_struct.lo > 0;",
        "t_bit != 0;",
        "t_reg == 0;",
        "t_short == 12;",
        "t_int == (t_bit != 0 ? 3 : 4);",
        "t_alias + t_ubyte < 9'd300;",
    ],
    "c_cast": ["(int)t_byte < t_int;"],
    "c_in": [
        "t_bits in [1..16, 20, t_ubyte];",
        "t_enum in [op_e::WRITE, op_e::READ];",
        "t_cenum == speed_e::FAST;",
    ],
    "c_dist": ["dist t_long in [0 := 1, 1..3 :/ 6, 4];", "soft t_short == 5;"],
    "c_impl": [
        "t_bit != 0 -> t_bits > 3;",
        "t_bits == 0 -> {\n    t_ubyte < 2;\n    t_long > 1;\n}",
    ],
    "c_if": ["if (t_enum == op_e::READ) {\n    t_int < 10;\n} else {\n"
             "    t_int > 20;\n}"],
    "c_each": [
        "foreach (t_fixed[i]) {\n    t_fixed[i] < 100;\n}",
        "unique {t_fixed[0], t_bits};",
        "// dropped: solve t_bits before t_ubyte",
    ],
    "c_resid": [
        "R: call to `lim`",
        "R: reads non-rand member `t_count`",
        "R: call to `size`",
        "R: reads non-rand member `t_count`",
        "R: reads non-rand member `t_count`",
        "R: field `t_dyn` has no PSS type",
        "R: operator BinaryXnor has no PSS form",
        "R: unique over a slice",
        "R: call to `lim`",
    ],
    "c_soft": ["soft t_int > 0;"],
    "c_nosoft": ["R: disable soft", "R: disable soft"],
    "c_mode": ["R: constraint_mode is called on this block"],
}


@pytest.fixture(scope="module")
def seq():
    fe = load([str(BENCH_A)])
    assert fe.ok, [str(r) for r in fe.diags]
    return {s.cls: s for s in sequences(fe)}["bench_a::types_seq"]


@pytest.fixture(scope="module")
def blocks(seq):
    return {b.name: b for b in seq.constraints}


def _text(c):
    if isinstance(c, ir.Residual):
        return "R: " + c.reason
    return "\n".join(pss_writer._constraints((c,)))


def test_blocks_found(blocks):
    assert list(blocks) == list(EXPECT)


@pytest.mark.parametrize("name", list(EXPECT))
def test_block(blocks, name):
    got = [_text(c) for c in blocks[name].items]
    want = EXPECT[name]
    assert len(got) == len(want), got
    for g, w in zip(got, want):
        if w.startswith("R: "):
            assert g.startswith("R: §6.3: ") and w[3:] in g, g
        else:
            assert g == w


def test_residuals_located(blocks, seq):
    src = BENCH_A.read_text().splitlines()
    for b in blocks.values():
        for c in b.items:
            if isinstance(c, ir.Residual):
                assert c.loc is not None and c.loc.file == seq.loc.file
                assert c.sv_text in " ".join(src[c.loc.line - 1].split()) \
                    or c.sv_text.startswith("foreach")


def test_solve_before_noted(blocks):
    notes = blocks["c_each"].notes
    assert [(n.category, n.severity) for n in notes] == [("constraint", "warning")]
    assert "solve t_bits before t_ubyte" in notes[0].reason
    assert all(b.notes == () for n, b in blocks.items() if n != "c_each")


def test_other_benches_lift():
    """Elsewhere in Bench A every item lifts, except those on a field with
    rand_mode(0) (``count`` in ``burst_write_seq``)."""
    fe = load([str(BENCH_A)])
    for s in sequences(fe):
        if s.cls == "bench_a::types_seq":
            continue
        for b in s.constraints:
            for c in b.items:
                assert not isinstance(c, ir.Residual) \
                    or "has rand_mode(0)" in c.reason, (s.cls, c)


def test_lifted_constraints_parse(seq):
    """Every block, as constraints of an action with the lifted fields, is
    PSS that pssparser parses and links with no marker."""
    pssparser = pytest.importorskip("pssparser")
    fields = [f for f in seq.rand_fields if f.pss_type is not None]
    decls = {d for f in fields for d in f.pss_decls}
    action = ir.Action(
        "types_a",
        fields=tuple(ir.Field(f.name, f.pss_type, rand=True) for f in fields),
        constraints=tuple(ir.ConstraintBlock(b.name, b.items)
                          for b in seq.constraints))
    text = write(ir.PssFile(
        enums=tuple(d for d in decls if isinstance(d, ir.EnumDecl)),
        structs=tuple(d for d in decls if isinstance(d, ir.StructDecl)),
        components=(ir.Component("pss_top", actions=(action,)),)))
    parser = pssparser.Parser()
    try:
        parser.parses([("constraints.pss", text)])
        parser.link()
    except pssparser.ParseException as e:
        pytest.fail(f"{e}\n{text}")
    assert [f"{m['line']}:{m['col']}: {m['message']}" for m in parser.markers] == []


SMALL = """\
`include "uvm_macros.svh"
package p; import uvm_pkg::*;
  class o extends uvm_object;
    static const int unsigned TOP = 'h1000;
  endclass
  class s extends uvm_sequence;
    `uvm_object_utils(s)
    typedef enum {A, B} e_t;
    static const int unsigned LOW = 'h20;
    const int K = -5;  const e_t E = B;  const int LATE;  static int n = 3;
    const int R = $urandom;
    rand bit [31:0] a;  rand bit [3:0] x;  rand bit signed [3:0] sx;
    rand bit [15:0] y;  rand e_t k;  rand int i;  rand bit [99:0] w;
    constraint c { %s; }
    function new(string name = ""); super.new(name); LATE = 4; endfunction
    task body(); #1; endtask
  endclass
endpackage
"""


def _small(tmp_path, items):
    f = tmp_path / "s.sv"
    f.write_text(SMALL % "; ".join(items))
    fe = load([str(f)])
    assert fe.ok, [str(r) for r in fe.diags]
    (s,) = sequences(fe)
    (b,) = s.constraints
    return [_text(c) for c in b.items]


def _check(tmp_path, want):
    for (sv, w), g in zip(want.items(), _small(tmp_path, want)):
        if w.startswith("R: "):
            assert g.startswith("R: §6.3: ") and w[3:] in g, (sv, g)
        else:
            assert g == w, sv


def test_concatenation(tmp_path):
    """The parts are cast to the whole width before the shift, so no bit is
    lost; a signed part or an operator first takes its own width."""
    _check(tmp_path, {
        "y[5:0] == {x, 2'b00}": "y[5:0] == (bit[6])x << 2;",
        "y == (x ? {x, 2'b0} : 16'd4)": "y == (x != 0 ? (bit[6])x << 2 : 16'd4);",
        "y[7:0] == {x[3:2], 2'b10, y[3:0]}":
            "y[7:0] == ((bit[8])x[3:2] << 6 | (bit[8])y[3:0] | 8'h20);",
        "y[8:0] == {x, sx, 1'b1}":
            "y[8:0] == ((bit[9])x << 5 | (bit[9])(bit[4])sx << 1 | 9'h1);",
        "y[5:0] == {x + x, 2'b0}": "y[5:0] == (bit[6])(bit[4])(x + x) << 2;",
        "y[7:0] == {4'd1, 4'd2}": "y[7:0] == 8'h12;",
        "y[11:0] == {8'sh80, x}": "y[11:0] == ((bit[12])x | 12'h800);",
        "y == {k == A, x}": "R: a condition used as a number",
        "y == {2{x}}": "R: Replication expression",
        "w == {w[95:0], x}": "R: concatenation wider than 64 bits",
    })


def test_const_member(tmp_path):
    """A const with a constant initializer is its value; one that the run
    sets is not."""
    _check(tmp_path, {
        "a >= LOW": "a >= 32;",
        "a < o::TOP": "a < 4096;",
        "x < LOW": "x < 32;",
        "i > K": "i > -5;",
        "k == E": "k == e_t::B;",
        "i < LATE": "R: const member `LATE`",
        "i < R": "R: const member `R`",
        "i < n": "R: reads non-rand member `n`",
        "y[7:0] == LOW[7:0]": "R: select of a constant",
    })

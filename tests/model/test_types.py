"""psslift.model.types: Bench A's ``types_seq`` fields through design §6.2
(plan P1b.2), and the lifted types printed as PSS that pssparser accepts."""
from pathlib import Path

import pytest
from pyslang.ast import SymbolKind

from psslift import frontend
from psslift.frontend import load
from psslift.lift import ir
from psslift.lift.pss_writer import write
from psslift.model.types import lift_type
from psslift.model.uvm.classes import user_classes
from psslift.model.uvm.sequences import sequences

pytestmark = [
    pytest.mark.uvm,
    pytest.mark.skipif(not frontend.REPO_UVM.is_dir(),
                       reason="packages/uvm/src absent"),
]

BENCH_A = Path(__file__).resolve().parents[1] / "fixtures" / "bench_a" / "bench_a.sv"

OP_E = ir.EnumDecl("op_e", (("READ", 0), ("WRITE", 1), ("IDLE", 2)))
PAIR_T = ir.StructDecl("pair_t", (ir.Field("lo", ir.Bit(4), rand=True),
                                  ir.Field("hi", ir.Bit(4), rand=True)))

#: field -> (PSS type, declarations it needs)
LIFTED = {
    "t_bit": (ir.Bit(), ()),
    "t_bits": (ir.Bit(8), ()),
    "t_ubyte": (ir.Bit(8), ()),
    "t_ulong": (ir.Bit(64), ()),
    "t_alias": (ir.Bit(8), ()),
    "t_sbits": (ir.Int(12), ()),
    "t_byte": (ir.Int(8), ()),
    "t_short": (ir.Int(16), ()),
    "t_long": (ir.Int(64), ()),
    "t_logic": (ir.Bit(4), ()),
    "t_reg": (ir.Bit(), ()),
    "t_integer": (ir.Int(), ()),
    "t_int": (ir.Int(), ()),
    "t_enum": (ir.EnumRef("op_e"), (OP_E,)),
    "t_cenum": (ir.EnumRef("speed_e"),
                (ir.EnumDecl("speed_e", (("SLOW", 2), ("FAST", 5))),)),
    "t_struct": (ir.StructRef("pair_t"), (PAIR_T,)),
    "t_fixed": (ir.Array(ir.Bit(8), 4), ()),
    "t_enums": (ir.Array(ir.EnumRef("op_e"), 2), (OP_E,)),
    "t_wide": (ir.Bit(100), ()),
}

#: field -> words its refusal must contain
REFUSED = {
    "t_dyn": "dynamic array",
    "t_queue": "queue",
    "t_assoc": "associative array",
    "t_handle": "class handle",
    "t_dyn2": "multi-dimensional",
}

#: non-rand properties (SV allows none of them to be rand)
PLAIN = {
    "t_str": (ir.Str(), "input only"),
    "t_real": (None, "a real"),
    "t_chandle": (None, "a chandle"),
    "t_event": (None, "an event"),
}

NOTED = {"t_logic": "4-state", "t_reg": "4-state", "t_integer": "4-state",
         "t_wide": "above 64"}


@pytest.fixture(scope="module")
def fe():
    fe = load([str(BENCH_A)])
    assert fe.ok, [str(r) for r in fe.diags]
    return fe


@pytest.fixture(scope="module")
def fields(fe):
    s = {s.cls: s for s in sequences(fe)}["bench_a::types_seq"]
    return {f.name: f for f in s.rand_fields}


@pytest.fixture(scope="module")
def props(fe):
    ci = next(c for c in user_classes(fe) if c.path == "bench_a::types_seq")
    return {str(m.name): m for m in ci.symbol if m.kind == SymbolKind.ClassProperty}


def test_every_rand_field_lifted_or_refused(fields):
    assert set(fields) == set(LIFTED) | set(REFUSED)


@pytest.mark.parametrize("name", sorted(LIFTED))
def test_lifted(fields, name):
    f = fields[name]
    assert f.refusal is None
    assert (f.pss_type, f.pss_decls) == LIFTED[name]
    want = NOTED.get(name)
    assert [n.severity for n in f.notes] == (["warning"] if want else [])
    assert all(want in n.reason for n in f.notes)


@pytest.mark.parametrize("name", sorted(REFUSED))
def test_refused(fields, name):
    f = fields[name]
    assert f.pss_type is None and f.pss_decls == ()
    r = f.refusal
    assert (r.category, r.severity, r.loc) == ("type", "error", f.loc)
    assert r.reason.startswith("§6.2: ") and REFUSED[name] in r.reason


@pytest.mark.parametrize("name", sorted(PLAIN))
def test_non_rand_types(props, name):
    want, words = PLAIN[name]
    tl = lift_type(props[name].type)
    assert tl.type == want
    rows = [tl.refusal] if want is None else list(tl.notes)
    assert len(rows) == 1 and words in rows[0].reason


def test_randc_noted(fe):
    s = {s.cls: s for s in sequences(fe)}["bench_a::burst_write_seq"]
    tag = next(f for f in s.rand_fields if f.name == "tag")
    assert tag.pss_type == ir.Bit(4)
    assert [n.reason for n in tag.notes] == [
        "§6.2: randc lifts as rand: PSS has no cyclic randomization"]


def test_outputs_typed(fe):
    s = {s.cls: s for s in sequences(fe)}["bench_a::read_seq"]
    assert [(o.name, o.pss_type) for o in s.outputs] == [("rdata", ir.Bit(32))]


OUTPUTS = """\
`include "uvm_macros.svh"
package o; import uvm_pkg::*;
  class item extends uvm_sequence_item;
    `uvm_object_utils(item)
    function new(string name = "item"); super.new(name); endfunction
  endclass
  class s extends uvm_sequence #(item);
    `uvm_object_utils(s)
    int shown;
    protected int hidden;
    local int mine;
    function new(string name = "s"); super.new(name); endfunction
    virtual task body(); shown = 1; hidden = 2; mine = 3; endtask
  endclass
endpackage
"""


def test_outputs_are_public(tmp_path):
    """The glue reads an output from outside the class."""
    f = tmp_path / "o.sv"
    f.write_text(OUTPUTS)
    s = {s.cls: s for s in sequences(load([str(f)]))}["o::s"]
    assert [o.name for o in s.outputs] == ["shown"]


def test_lifted_types_parse(fields):
    """Every lifted type, declared and used as a rand attribute, is PSS that
    pssparser parses and links with no marker."""
    pssparser = pytest.importorskip("pssparser")
    decls = {d for f in fields.values() for d in f.pss_decls}
    action = ir.Action("types_a", fields=tuple(
        ir.Field(f.name, f.pss_type, rand=True)
        for f in fields.values() if f.pss_type is not None))
    text = write(ir.PssFile(
        enums=tuple(d for d in decls if isinstance(d, ir.EnumDecl)),
        structs=tuple(d for d in decls if isinstance(d, ir.StructDecl)),
        components=(ir.Component("pss_top", actions=(action,)),)))
    parser = pssparser.Parser()
    try:
        parser.parses([("types.pss", text)])
        parser.link()
    except pssparser.ParseException as e:
        pytest.fail(f"{e}\n{text}")
    assert [f"{m['line']}:{m['col']}: {m['message']}" for m in parser.markers] == []

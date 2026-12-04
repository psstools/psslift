"""psslift.model.uvm.sequences: Bench A's sequences as SeqClass (plan P1a)."""
from pathlib import Path

import pytest

from psslift import frontend
from psslift.frontend import load
from psslift.model import BodyClass, ConstraintBlock, Field, RandField
from psslift.model.uvm.sequences import sequences

pytestmark = [
    pytest.mark.uvm,
    pytest.mark.skipif(not frontend.REPO_UVM.is_dir(),
                       reason="packages/uvm/src absent"),
]

BENCH_A = Path(__file__).resolve().parents[1] / "fixtures" / "bench_a" / "bench_a.sv"
SRC = str(BENCH_A)


def _line(text, after=None):
    """1-based line of the first line of bench_a.sv containing *text*
    (below the first line containing *after*, if given)."""
    start = _line(after) if after else 0
    for n, line in enumerate(BENCH_A.read_text().splitlines(), 1):
        if n > start and text in line:
            return n
    raise AssertionError(text)


@pytest.fixture(scope="module")
def seqs():
    fe = load([SRC])
    assert fe.ok, [str(r) for r in fe.diags]
    return {s.cls: s for s in sequences(fe)}


def _rand(name, sv_type, declared_in, decl, mode="rand", disabled=False):
    cls = "class " + declared_in.split("::")[-1]
    return (name, sv_type, declared_in, mode, disabled, _line(decl, after=cls))


def _rands(seq):
    return [(f.name, f.sv_type, f.declared_in, f.rand_mode, f.disabled,
             f.loc.line) for f in seq.rand_fields]


BASE_FIELDS = [
    _rand("base_addr", "bit[31:0]", "bench_a::bus_base_seq", "rand bit [31:0] base_addr"),
    _rand("count", "int unsigned", "bench_a::bus_base_seq", "rand int unsigned count"),
]


def test_found_in_declaration_order(seqs):
    assert list(seqs) == [
        "bench_a::bus_base_seq", "bench_a::write_seq", "bench_a::read_seq",
        "bench_a::burst_write_seq", "bench_a::responder_seq",
        "bench_a::resp_loop_seq", "bench_a::types_seq",
    ]


def test_abstract_base(seqs):
    s = seqs["bench_a::bus_base_seq"]
    assert s.base == "uvm_pkg::uvm_sequence"
    assert s.item_type == "bench_a::bus_item"
    assert s.p_sequencer == "bench_a::bus_sequencer"
    assert s.body == BodyClass.ABSTRACT
    assert _rands(s) == BASE_FIELDS
    assert [(c.name, c.declared_in, c.loc.line) for c in s.constraints] == [
        ("c_count", "bench_a::bus_base_seq", _line("constraint c_count"))]
    assert s.outputs == ()
    assert (s.loc.file, s.loc.line) == (SRC, _line("virtual class bus_base_seq"))


def test_leaf_inherits_base_fields_and_p_sequencer(seqs):
    s = seqs["bench_a::write_seq"]
    assert s.base == "bench_a::bus_base_seq"
    assert s.item_type == "bench_a::bus_item"
    assert s.p_sequencer == "bench_a::bus_sequencer"
    assert s.body == BodyClass.LEAF
    assert s.response is False
    assert _rands(s) == BASE_FIELDS + [
        _rand("wdata", "bit[31:0]", "bench_a::write_seq", "rand bit [31:0] wdata")]
    assert [c.name for c in s.constraints] == ["c_count"]
    assert s.outputs == ()


def test_leaf_with_output(seqs):
    s = seqs["bench_a::read_seq"]
    assert s.base == "uvm_pkg::uvm_sequence"
    assert s.item_type == "bench_a::bus_item"
    assert s.p_sequencer is None
    assert s.body == BodyClass.LEAF
    assert _rands(s) == [
        _rand("addr", "bit[31:0]", "bench_a::read_seq", "rand bit [31:0] addr;")]
    assert s.constraints == ()
    # rdata is written, never read first; scratch is read before written.
    assert [(o.name, o.sv_type, o.declared_in, o.loc.line) for o in s.outputs] == [
        ("rdata", "bit[31:0]", "bench_a::read_seq",
         _line("bit [31:0] rdata;", after="class read_seq"))]


def test_derived_inherits_and_disables(seqs):
    s = seqs["bench_a::burst_write_seq"]
    assert s.base == "bench_a::write_seq"
    assert s.item_type == "bench_a::bus_item"
    assert s.p_sequencer == "bench_a::bus_sequencer"
    assert s.body == BodyClass.LEAF
    assert _rands(s) == [
        BASE_FIELDS[0],
        _rand("count", "int unsigned", "bench_a::bus_base_seq",
              "rand int unsigned count", disabled=True),
        _rand("wdata", "bit[31:0]", "bench_a::write_seq", "rand bit [31:0] wdata"),
        _rand("tag", "bit[3:0]", "bench_a::burst_write_seq", "randc bit [3:0] tag",
              mode="randc"),
    ]


def test_disable_does_not_leak_to_base(seqs):
    count = [f for f in seqs["bench_a::write_seq"].rand_fields if f.name == "count"]
    assert count[0].disabled is False


@pytest.mark.parametrize("cls,response", [
    ("bench_a::responder_seq", False),      # forever
    ("bench_a::resp_loop_seq", True),       # get_response in a loop, no start
])
def test_reactive(seqs, cls, response):
    s = seqs[cls]
    assert s.body == BodyClass.REACTIVE
    assert s.response is response
    assert s.item_type == "bench_a::bus_item"
    assert s.rand_fields == ()


def test_model_types(seqs):
    s = seqs["bench_a::read_seq"]
    assert all(isinstance(f, RandField) for f in s.rand_fields)
    assert all(isinstance(f, Field) for f in s.outputs)
    assert all(isinstance(c, ConstraintBlock)
               for c in seqs["bench_a::bus_base_seq"].constraints)
    hash(s)                                  # frozen, tuples: hashable

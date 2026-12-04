"""psslift.model.uvm.walker: a sequence body as an activity tree (plan P3a)."""
import pathlib

import pytest
from pyslang.ast import SymbolKind

from psslift import frontend
from psslift.frontend import load
from psslift.model.uvm.classes import user_classes
from psslift.model.uvm.walker import NodeKind as K, iter_nodes, walk

pytestmark = [
    pytest.mark.uvm,
    pytest.mark.skipif(not frontend.REPO_UVM.is_dir(),
                       reason="packages/uvm/src absent"),
]

BENCH_A = pathlib.Path(__file__).parents[1] / "fixtures" / "bench_a"

BENCH = """\
`include "uvm_macros.svh"
package b; import uvm_pkg::*;
  class item extends uvm_sequence_item;
    `uvm_object_utils(item)
    function new(string name = "item"); super.new(name); endfunction
  endclass
  class sqr extends uvm_sequencer #(item);
    `uvm_component_utils(sqr)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass
  class vsqr extends uvm_sequencer;
    sqr m_a;
    `uvm_component_utils(vsqr)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass
  class leaf extends uvm_sequence #(item);
    rand int k;
    `uvm_object_utils(leaf)
    function new(string name = "leaf"); super.new(name); endfunction
    virtual task body(); `uvm_do(req) endtask
  endclass
  class vseq extends uvm_sequence;
    rand int x;
    int arr[4];
    event ev;
    `uvm_object_utils(vseq)
    `uvm_declare_p_sequencer(vsqr)
    function new(string name = "vseq"); super.new(name); endfunction
    task helper(); endtask
    virtual task body();
      leaf s;
      int v;
      s = leaf::type_id::create("s");
      s.start(p_sequencer.m_a);
      case (x)
        0: s.start(m_sequencer);
        default: ;
      endcase
      foreach (arr[i]) s.start(p_sequencer.m_a);
      fork s.start(p_sequencer.m_a); join_none
      if (starting_phase != null) starting_phase.raise_objection(this);
      void'(uvm_config_db#(int)::get(null, "", "v", v));
      @(ev);
      helper();
    endtask
  endclass
endpackage
"""


def _body(fe, name):
    ci = next(c for c in user_classes(fe) if c.path.split("::")[-1] == name)
    return next(m for m in ci.symbol
                if m.kind == SymbolKind.Subroutine and str(m.name) == "body")


@pytest.fixture(scope="module")
def bench_a():
    return load([str(BENCH_A / "bench_a.sv"), str(BENCH_A / "bench_a_tb.sv")])


@pytest.fixture(scope="module")
def small(tmp_path_factory):
    src = tmp_path_factory.mktemp("walker") / "bench.sv"
    src.write_text(BENCH)
    return load([str(src)])


def test_vseq_mix_shape(bench_a):
    loop, dec, rc = walk(bench_a, _body(bench_a, "vseq_mix"))
    assert (loop.kind, loop.loop, loop.loc.line) == (K.LOOP, "repeat", 89)
    (fork,) = loop.children
    assert (fork.kind, fork.join) == (K.FORK, "all")
    seqs = [b.children[0] for b in fork.children]
    assert [(s.kind, s.subject, s.cls, s.target, s.loc.macro) for s in seqs] == [
        (K.SEQUENCE, "ws", "bench_a::write_seq", "p_sequencer.seqr1", "uvm_do"),
        (K.SEQUENCE, "rs", "bench_a::read_seq", "p_sequencer.seqr2", "uvm_do"),
    ]
    assert seqs[0].constraints is not None and seqs[1].constraints is None
    assert (dec.kind, dec.name, len(dec.children)) == (K.DECISION, "if", 1)
    assert dec.children[0].children[0].target == "p_sequencer.seqr2"
    assert rc.kind == K.RANDCASE
    assert [b.weight for b in rc.children] == [3, 1]
    assert [b.children[0].cls for b in rc.children] == [
        "bench_a::write_seq", "bench_a::read_seq"]


def test_vseq_fallback_has_a_located_delay(bench_a):
    nodes = walk(bench_a, _body(bench_a, "vseq_fallback"))
    assert [n.kind for n in nodes] == [K.SEQUENCE, K.DELAY, K.SEQUENCE]
    assert nodes[1].loc.line == 113 and nodes[1].loc.file.endswith("bench_a_tb.sv")


def test_uvm_do_with_of_an_item_is_one_item(bench_a):
    (n,) = walk(bench_a, _body(bench_a, "write_seq"))
    assert (n.kind, n.subject, n.cls, n.target, n.loc.macro) == (
        K.ITEM, "req", "bench_a::bus_item", None, "uvm_do_with")
    assert n.constraints is not None


def test_start_item_and_messages(bench_a):
    nodes = walk(bench_a, _body(bench_a, "read_seq"))
    kinds = [n.kind for n in nodes]
    assert kinds.count(K.ITEM) == 2
    assert [n.name for n in nodes if n.kind == K.ITEM] == ["start_item", "finish_item"]
    (msg,) = [n for n in iter_nodes(nodes) if n.name == "uvm_error"]
    assert msg.kind == K.OTHER and msg.loc.line == 55


def test_reactive_bodies(bench_a):
    (loop,) = walk(bench_a, _body(bench_a, "responder_seq"))
    assert loop.loop == "forever" and loop.children[0].kind == K.ITEM
    (loop,) = walk(bench_a, _body(bench_a, "resp_loop_seq"))
    assert loop.loop == "while"
    assert (loop.children[0].kind, loop.children[0].name) == (K.WAIT, "get_response")


def test_super_body_is_a_call(bench_a):
    (loop,) = walk(bench_a, _body(bench_a, "burst_write_seq"))
    assert (loop.children[0].kind, loop.children[0].name) == (K.CALL, "body")


def test_explicit_start_and_other_kinds(small):
    nodes = walk(small, _body(small, "vseq"))
    assert [n.kind for n in nodes] == [
        K.OTHER, K.SEQUENCE, K.DECISION, K.LOOP, K.FORK, K.DECISION,
        K.CONFIG, K.WAIT, K.CALL]
    start = nodes[1]
    assert (start.subject, start.cls, start.target) == ("s", "b::leaf", "p_sequencer.m_a")
    case = nodes[2]
    assert case.name == "case" and len(case.children) == 2
    own = case.children[0].children[0]
    assert own.kind == K.SEQUENCE and own.target is None
    assert len(case.children[0].labels) == 1 and case.children[1].children == ()
    assert nodes[3].loop == "foreach"
    assert nodes[4].join == "none"
    assert nodes[5].children[0].children[0].kind == K.OBJECTION
    assert nodes[8].name == "helper"

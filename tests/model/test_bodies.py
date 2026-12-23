"""psslift.model.bodies: whole-body classification of sequences (plan P3a.3)."""
import pathlib

import pytest

from psslift import frontend
from psslift.frontend import load
from psslift.lift import ir
from psslift.model import BodyClass, Start
from psslift.model.uvm.seqr import bind, resolve, target_paths
from psslift.model.uvm.sequences import sequences
from psslift.model.uvm.tree import tree

pytestmark = [
    pytest.mark.uvm,
    pytest.mark.skipif(not frontend.REPO_UVM.is_dir(),
                       reason="packages/uvm/src absent"),
]

BENCH_A = pathlib.Path(__file__).parents[1] / "fixtures" / "bench_a"


@pytest.fixture(scope="module")
def fe():
    return load([str(BENCH_A / "bench_a.sv"), str(BENCH_A / "bench_a_tb.sv")])


@pytest.fixture(scope="module")
def seqs(fe):
    return {s.cls.rsplit("::", 1)[-1]: s for s in sequences(fe)}


def test_vseq_mix_is_compound(seqs):
    s = seqs["vseq_mix"]
    assert s.compound and s.body_refusal is None


def test_vseq_mix_activity(seqs):
    s = seqs["vseq_mix"]
    assert s.body is BodyClass.COMPOSITIONAL
    rep, if_, sel = s.activity
    assert rep.count == ir.Ref("n") and rep.index is None
    (par,) = rep.body
    (w,), (r,) = par.branches
    assert (w.cls, w.target) == ("bench_a::write_seq", "p_sequencer.seqr1")
    assert w.with_ == (ir.ExprC(ir.Binary("==", ir.Ref("count"), ir.Lit(1))),)
    assert (r.cls, r.target, r.with_) == ("bench_a::read_seq",
                                          "p_sequencer.seqr2", ())
    assert if_.cond == ir.Binary("!=", ir.Ref("both"), ir.Lit(0))
    assert [a.target for a in if_.then] == ["p_sequencer.seqr2"]
    assert if_.else_ == ()
    assert [b.weight for b in sel.branches] == [ir.Lit(3), ir.Lit(1)]
    assert [b.body[0].cls for b in sel.branches] == [
        "bench_a::write_seq", "bench_a::read_seq"]
    assert w.loc.line == 91 and w.loc.macro == "uvm_do"


def test_vseq_mix_starts_resolve_to_agent_sequencers(fe, seqs):
    t = tree(fe, "bench_a_base_test")
    all_ = list(seqs.values())
    bindings, _ = bind(fe, all_, t)
    s = next(x for x in resolve(fe, all_, t, bindings)
             if x.cls.endswith("::vseq_mix"))
    env = bindings[s.cls].paths[0].rsplit(".", 1)[0]
    starts = [a for a in _starts(s.activity)]
    assert [a.seqr for a in starts] == [
        (f"{env}.agent.seqr",), (f"{env}.agent2.seqr",),
        (f"{env}.agent2.seqr",), (f"{env}.agent.seqr",),
        (f"{env}.agent.seqr",)]


def _starts(a):
    if isinstance(a, Start):
        yield a
    elif isinstance(a, tuple):
        for x in a:
            yield from _starts(x)
    elif hasattr(a, "__dataclass_fields__"):
        for f in ("body", "then", "else_", "branches", "arms"):
            yield from _starts(getattr(a, f, ()))


def test_vseq_fallback_reports_its_delay(seqs):
    s = seqs["vseq_fallback"]
    assert not s.compound and s.body is BodyClass.LEAF and not s.activity
    row = s.body_refusal
    assert row is not None and row.category == "body"
    assert "a delay" in row.reason
    assert row.loc.file.endswith("bench_a_tb.sv") and row.loc.line == 113


def test_item_sequences_are_leaves_without_a_row(seqs):
    for name in ("write_seq", "read_seq"):
        s = seqs[name]
        assert not s.compound and s.body_refusal is None


def test_p_sequencer_member_follows_connect_phase(fe):
    t = tree(fe, "bench_a_base_test")
    vseqr = next(p for p in _paths(t) if p.endswith(".vseqr"))
    env = vseqr.rsplit(".", 1)[0]
    assert target_paths(fe, t, vseqr, "p_sequencer.seqr1") == (f"{env}.agent.seqr",)
    assert target_paths(fe, t, vseqr, "p_sequencer.seqr2") == (f"{env}.agent2.seqr",)
    assert target_paths(fe, t, vseqr, None) == (vseqr,)


def _paths(t):
    stack = list(t.env.children)
    while stack:
        i = stack.pop()
        yield i.path
        stack.extend(i.children)


SMALL = """\
`include "uvm_macros.svh"
package b; import uvm_pkg::*;
  class item extends uvm_sequence_item;
    `uvm_object_utils(item)
    function new(string name = "item"); super.new(name); endfunction
  endclass
  class vsqr extends uvm_sequencer;
    uvm_sequencer #(item) m_a;
    `uvm_component_utils(vsqr)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass
  class leaf extends uvm_sequence #(item);
    rand int k;
    `uvm_object_utils(leaf)
    function new(string name = "leaf"); super.new(name); endfunction
    virtual task body(); `uvm_do(req) endtask
  endclass
  class vseq_ok extends uvm_sequence;
    rand int x;
    rand bit [3:0] arr[4];
    `uvm_object_utils(vseq_ok)
    `uvm_declare_p_sequencer(vsqr)
    function new(string name = "vseq_ok"); super.new(name); endfunction
    virtual task body();
      leaf s;
      case (x)
        0, 1: `uvm_do(s, p_sequencer.m_a)
        default: `uvm_do(s, p_sequencer.m_a, -1, { k == x; })
      endcase
      foreach (arr[i]) `uvm_do(s, p_sequencer.m_a, -1, { k == arr[i]; })
      for (int j = 0; j < 3; j++) `uvm_do(s, p_sequencer.m_a)
    endtask
  endclass
  class vseq_step2 extends uvm_sequence;
    `uvm_object_utils(vseq_step2)
    function new(string name = "vseq_step2"); super.new(name); endfunction
    virtual task body();
      leaf s;
      for (int j = 0; j < 4; j += 2) `uvm_do(s)
    endtask
  endclass
  class vseq_call extends uvm_sequence;
    `uvm_object_utils(vseq_call)
    function new(string name = "vseq_call"); super.new(name); endfunction
    function bit pick(); return 1; endfunction
    virtual task body();
      leaf s;
      if (pick()) `uvm_do(s)
    endtask
  endclass
endpackage
"""


@pytest.fixture(scope="module")
def small(tmp_path_factory):
    src = tmp_path_factory.mktemp("bodies") / "bench.sv"
    src.write_text(SMALL)
    return {s.cls.rsplit("::", 1)[-1]: s for s in sequences(load([str(src)]))}


def test_case_foreach_and_for_lift(small):
    s = small["vseq_ok"]
    assert s.body is BodyClass.COMPOSITIONAL, s.body_refusal
    m, fe_, rep = s.activity
    assert m.subject == ir.Ref("x")
    assert [a.values for a in m.arms] == [(ir.Lit(0), ir.Lit(1)), ()]
    assert m.arms[1].body[0].with_ == (
        ir.ExprC(ir.Binary("==", ir.Ref("k"), ir.Ref("x"))),)
    assert (fe_.array, fe_.index) == (ir.Ref("arr"), "i")
    (w,) = fe_.body[0].with_
    assert w.expr.rhs.expr == ir.Index(ir.Ref("arr"), ir.Ref("i"))  # cast
    assert (rep.index, rep.count) == ("j", ir.Lit(3))
    assert rep.body[0].target == "p_sequencer.m_a"


@pytest.mark.parametrize("name, why, line", [
    ("vseq_step2", "a for loop that is not", 39),
    ("vseq_call", "call to `pick`", 48),
])
def test_unliftable_activity_stays_leaf(small, name, why, line):
    s = small[name]
    assert s.body is BodyClass.LEAF and not s.compound and not s.activity
    row = s.body_refusal
    assert row.category == "body" and why in row.reason, row.reason
    assert row.loc.line == line


# --- bodies that only another thread can end

def _loops(bodies):
    """A package with one sequence per entry of *bodies*, named after it."""
    return """\
`include "uvm_macros.svh"
package p; import uvm_pkg::*;
""" + "".join(f"""\
  class {name} extends uvm_sequence;
    `uvm_object_utils({name})
    bit stop_req, go, mine;  uvm_object h;
    function new(string name = ""); super.new(name); endfunction
    function bit idle(); return $urandom; endfunction
    task stop(); mine = 1; endtask
    task body();
      {body}
    endtask
  endclass
""" for name, body in bodies.items()) + "endpackage\nmodule top; endmodule\n"


ENDLESS = {
    "loop": ("while (!stop_req) #1;", "loops while `!stop_req`"),
    "do_loop": ("do #1; while (!stop_req);", "loops while `!stop_req`"),
    "wait_": ("wait (go);", "waits for `go`"),
    # The way out waits for the same kind of field.
    "same": ("while (!stop_req) begin #1; if (stop_req) break; end",
             "loops while `!stop_req`"),
    "nested": ("repeat (2) begin #1; wait (go && !stop_req); end",
               "never changes `go` or `stop_req`"),
}
ENDS = {
    "brk": "while (!stop_req) begin #1; if (idle()) break; end",
    "ret": "while (!stop_req) begin #1; if (h == null || idle()) return; end",
    "call": "while (!stop_req && idle()) #1;",
    "local_": "int i; while (!stop_req && i < 3) begin #1; i++; end",
    "written": "fork stop(); join_none while (!mine) #1;",
    "plain": "repeat (3) #1;",
}


@pytest.fixture(scope="module")
def loops(tmp_path_factory):
    src = tmp_path_factory.mktemp("loops") / "loops.sv"
    src.write_text(_loops({**{k: v for k, (v, _) in ENDLESS.items()}, **ENDS}))
    fe = load([str(src)])
    assert fe.ok, [str(r) for r in fe.diags]
    return {s.cls.rsplit("::", 1)[-1]: s for s in sequences(fe)}


@pytest.mark.parametrize("name", ENDLESS)
def test_endless_body_is_reported(loops, name):
    row = loops[name].endless
    assert row is not None and ENDLESS[name][1] in row.reason
    assert (row.category, row.severity) == ("body", "warning")
    assert row.loc is not None


@pytest.mark.parametrize("name", ENDS)
def test_body_that_can_end_is_not(loops, name):
    assert loops[name].endless is None

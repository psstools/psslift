"""Virtual sequences that reach the bench through a component handle and run
on no sequencer (docs/plan/pss-uvm-pkg-plan.md §5.3 items 2 and 7): what
``seqr.bind`` finds, where the action goes, and what the glue does."""
import pytest

from psslift import frontend
from psslift.frontend import load
from psslift.lift import actions, components, sv_writer
from psslift.model import BodyClass
from psslift.model.uvm.seqr import bind
from psslift.model.uvm.sequences import sequences
from psslift.model.uvm.tree import tree

pytestmark = [
    pytest.mark.uvm,
    pytest.mark.skipif(not frontend.REPO_UVM.is_dir(),
                       reason="packages/uvm/src absent"),
]

COMP = """\
  class {name} extends {base};
    `uvm_component_utils({name})
    {members}
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase); {build} endfunction
  endclass
"""
SEQ = """\
  class {name} extends {base};
    `uvm_object_utils({name})
    {members}
    function new(string name = "{name}"); super.new(name); endfunction
    {body}
  endclass
"""
BODY = "task body(); #1; endtask"
BENCH = '`include "uvm_macros.svh"\npackage b; import uvm_pkg::*;\n' + "".join(
    COMP.format(name=n, base=b, members=m, build=c) for n, b, m, c in [
        ("sb", "uvm_scoreboard", "", ""),
        ("sub", "uvm_env", "", ""),
        ("env", "uvm_env", "sub s0, s1; sb m_sb;",
         's0 = sub::type_id::create("s0", this);'
         's1 = sub::type_id::create("s1", this);'
         'm_sb = sb::type_id::create("m_sb", this);'),
    ]) + "".join(
    SEQ.format(name=n, base=b, members=m, body=t) for n, b, m, t in [
        ("vbase", "uvm_sequence", "env e;", ""),
        ("v_seq", "vbase", "", BODY),
        ("two_seq", "uvm_sequence", "sb board; env e;", BODY),
        ("sub_seq", "uvm_sequence", "sub s;", BODY),
        ("prot_seq", "vbase", "rand bit a; protected rand bit p;", BODY),
        ("mix_seq", "vbase", "", "extern task body();"),
        ("hid_seq", "uvm_sequence", "protected env e;", BODY),
        ("lib_seq", "uvm_reg_hw_reset_seq", "", ""),
        ("far_base", "uvm_sequence", "", ""),
        ("far1_seq", "far_base", "env e;", BODY),
        ("far2_seq", "far_base", "sb board;", BODY),
    ]) + """\
  task mix_seq::body(); #1; endtask
endpackage
module top; endmodule
"""
ENV = "uvm_test_top.env"


@pytest.fixture(scope="module")
def bench(tmp_path_factory):
    src = tmp_path_factory.mktemp("bench") / "bench.sv"
    src.write_text(BENCH)
    fe = load([str(src)])
    assert fe.ok, [str(r) for r in fe.diags]
    return fe, sequences(fe), tree(fe, "b::env", path=ENV)


@pytest.fixture(scope="module")
def lifted(bench):
    fe, seqs, t = bench
    bindings, rows = bind(fe, seqs, t)
    lift = actions.lift_actions(seqs)
    c = components.components(t, lift, tuple(seqs), bindings)
    placed = {p.cls.removeprefix("b::"): p for p in c.placed}
    text = sv_writer.glue(
        seqs, lift, c.root, seqrs={p.cls: p.seqr for p in c.placed if p.seqr},
        root_inst=ENV, at_root=[p.cls for p in c.placed if p.comp == c.root],
        handles={p.cls: p.handle for p in c.placed if p.handle})
    return bindings, rows, c, placed, text


def _task(text, name):
    return text.split(f"task psslift_{name}(", 1)[1].split("endtask", 1)[0]


def test_bound_by_handle(lifted):
    b = lifted[0]["b::v_seq"]
    assert (b.how, b.paths, b.handle) == ("handle", (ENV,), "e")
    b = lifted[0]["b::sub_seq"]
    assert (b.paths, b.handle) == ((f"{ENV}.s0", f"{ENV}.s1"), "s")


def test_rows_name_only_what_is_left_unset(lifted):
    rows = {r.reason for r in lifted[1]}
    assert not any("b::v_seq" in r or "b::sub_seq" in r for r in rows)
    assert lifted[0]["b::two_seq"].handle == "e"
    assert any("b::two_seq" in r and "`board`" in r for r in rows)
    assert any("no sequencer found for b::hid_seq" in r for r in rows)


def test_toml_entry_wins(bench):
    out, _ = bind(*bench, sequencers={"b::v_seq": "x.y", "*": "z"})
    assert (out["b::v_seq"].how, out["b::v_seq"].handle) == ("toml", "")
    assert out["b::sub_seq"].how == "handle"
    assert out["b::hid_seq"].paths == ("z",)


def test_no_body_is_abstract(bench):
    body = {s.cls.removeprefix("b::"): s.body for s in bench[1]}
    assert body["vbase"] is BodyClass.ABSTRACT
    assert body["v_seq"] is BodyClass.LEAF
    assert body["mix_seq"] is BodyClass.LEAF      # extern
    assert body["lib_seq"] is BodyClass.LEAF      # UVM's own


def test_placed_in_the_component_of_the_handle(lifted):
    placed = lifted[3]
    assert placed["v_seq"].comp == placed["vbase"].comp == "env_c"
    assert placed["sub_seq"].comp == "sub_c"      # has no sequencer
    # Two components in one chain: the root, and the way down from there.
    assert (placed["far2_seq"].comp, placed["far2_seq"].seqr) == \
        ("env_c", "m_sb")
    assert (placed["far1_seq"].comp, placed["far1_seq"].seqr) == ("env_c", None)


def test_protected_field_is_not_passed(lifted):
    task = _task(lifted[4], "prot_seq")
    assert "a == local::a" in task and "local::p" not in task
    assert "// p: not passed (protected or local)" in task


def test_glue_sets_the_handle_and_starts_on_null(lifted):
    text = lifted[4]
    assert "task psslift_vbase(" not in text
    task = _task(text, "v_seq")
    assert task.index("$cast(seq.e, psslift_comp)") < \
        task.index("seq.randomize()") < task.index("seq_base.start(null)")
    assert "get_root()" in task
    assert "seqr;" not in task
    assert "get_root()" not in _task(text, "sub_seq")
    assert 'psslift_seqr(component_h, "m_sb"' in _task(text, "far2_seq")

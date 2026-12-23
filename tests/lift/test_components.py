"""psslift.lift.components: the env tree as PSS components (plan P2.4)."""
import pytest

from psslift import frontend
from psslift.frontend import load
from psslift.lift import actions, components, ir
from psslift.lift.pss_writer import write
from psslift.model.uvm.seqr import bind
from psslift.model.uvm.sequences import sequences
from psslift.model.uvm.tree import tree

from pss_cases import UVM_PKG

pytestmark = [
    pytest.mark.uvm,
    pytest.mark.skipif(not frontend.REPO_UVM.is_dir(),
                       reason="packages/uvm/src absent"),
]

SEQ = """\
  class {name} extends {base};
    `uvm_object_utils({name})
    {extra}
    rand bit[7:0] x;
    function new(string name = "{name}"); super.new(name); endfunction
    task body(); endtask
  endclass
"""

BENCH = """\
`include "uvm_macros.svh"
package b; import uvm_pkg::*;
  class item extends uvm_sequence_item;
    `uvm_object_utils(item)
    function new(string name = "item"); super.new(name); endfunction
  endclass
  class item_b extends uvm_sequence_item;
    `uvm_object_utils(item_b)
    function new(string name = "item_b"); super.new(name); endfunction
  endclass
  class item_c extends uvm_sequence_item;
    `uvm_object_utils(item_c)
    function new(string name = "item_c"); super.new(name); endfunction
  endclass
  class my_seqr extends uvm_sequencer #(item);
    `uvm_component_utils(my_seqr)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass
  class agt extends uvm_agent;
    `uvm_component_utils(agt)
    my_seqr sqr;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      if (is_active == UVM_ACTIVE) sqr = my_seqr::type_id::create("sqr", this);
    endfunction
  endclass
  class dual extends uvm_agent;
    `uvm_component_utils(dual)
    uvm_sequencer #(item_b) sqr_b;
    uvm_sequencer #(item_c) sqr_c;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      sqr_b = uvm_sequencer #(item_b)::type_id::create("b", this);
      sqr_c = uvm_sequencer #(item_c)::type_id::create("c", this);
    endfunction
  endclass
  class sb extends uvm_scoreboard;
    `uvm_component_utils(sb)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass
  class sub_env extends uvm_env;
    `uvm_component_utils(sub_env)
    dual d;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      d = dual::type_id::create("d", this);
    endfunction
  endclass
  class env extends uvm_env;
    `uvm_component_utils(env)
    agt m_init, m_tgt;
    sub_env m_sub;
    sb m_sb;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      m_init = agt::type_id::create("init", this);
      m_tgt = agt::type_id::create("tgt", this);
      m_sub = sub_env::type_id::create("sub", this);
      m_sb = sb::type_id::create("sb", this);
    endfunction
  endclass
""" + "".join(SEQ.format(name=n, base=b, extra=e) for n, b, e in [
    ("p_seq", "uvm_sequence #(item)", "`uvm_declare_p_sequencer(my_seqr)"),
    ("p2_seq", "p_seq", ""),
    ("c_seq", "uvm_sequence #(item_c)", ""),
    ("lone_seq", "uvm_sequence #(uvm_sequence_item)", ""),
]) + """\
endpackage
module top; endmodule
"""


@pytest.fixture(scope="module")
def lifted(tmp_path_factory):
    return _lift(tmp_path_factory.mktemp("bench"), BENCH)


def _lift(folder, text):
    src = folder / "bench.sv"
    src.write_text(text)
    fe = load([str(src)])
    assert fe.ok, [str(r) for r in fe.diags]
    seqs = sequences(fe)
    t = tree(fe, "b::env", path="uvm_test_top.env")
    bindings, _rows = bind(fe, seqs, t)
    lift = actions.lift_actions(seqs)
    return components.components(t, lift, tuple(seqs), bindings), lift


def _comp(c, name):
    return next(x for x in c.components if x.name == name)


def test_one_type_per_relevant_class(lifted):
    c, _ = lifted
    assert c.root == "env_c"
    assert sorted(x.name for x in c.components) == [
        "agt_c", "dual_c", "env_c", "sub_env_c"]


def test_sub_components_by_member(lifted):
    env = _comp(lifted[0], "env_c")
    assert [(f.name, f.type) for f in env.fields] == [
        ("m_init", ir.CompRef("agt_c")), ("m_tgt", ir.CompRef("agt_c")),
        ("m_sub", ir.CompRef("sub_env_c"))]
    assert {c.extends for c in lifted[0].components} == {"uvm_component_c"}


def test_root_sets_every_name_relative_to_itself(lifted):
    text = write(components.pss_file(*lifted))
    assert """\
    exec init_down {
        m_init.fullname = "init";
        m_tgt.fullname = "tgt";
        m_sub.fullname = "sub";
        m_sub.d.fullname = "sub.d";
    }""" in text


def test_a_component_created_under_a_condition_is_looked_for(tmp_path):
    """Its name, and those below it, go through psslift_optional_s, so a model
    is created also when the env left the component out."""
    c, lift = _lift(tmp_path, BENCH.replace(
        "      m_sub = sub_env", '      if ($test$plusargs("sub")) m_sub = sub_env'))
    text = write(components.pss_file(c, lift))
    assert "import solve function string psslift_optional_s(string path);" in text
    assert 'm_init.fullname = "init";' in text
    assert 'm_sub.fullname = psslift_optional_s("sub");' in text
    assert 'm_sub.d.fullname = psslift_optional_s("sub.d");' in text


def test_resource_per_sequencer(lifted):
    c, _ = lifted
    assert [r.name for r in _comp(c, "agt_c").resources] == ["seqr_r"]
    assert [(p.type, p.name) for p in _comp(c, "dual_c").pools] == [
        ("sqr_b_r", "sqr_b_p"), ("sqr_c_r", "sqr_c_p")]


def test_chain_placed_with_its_sequencer(lifted):
    c, _ = lifted
    assert {p.cls: (p.comp, p.seqr) for p in c.placed} == {
        "b::p_seq": ("agt_c", "sqr"), "b::p2_seq": ("agt_c", "sqr"),
        "b::c_seq": ("dual_c", "c"), "b::lone_seq": ("env_c", None)}
    dual = _comp(c, "dual_c")
    assert [(a.name, a.claims) for a in dual.actions] == [
        ("c_seq_a", (ir.Lock("sqr_c_r", "seqr"),))]


def test_unbound_falls_back_to_root(lifted):
    env = _comp(lifted[0], "env_c")
    assert [a.name for a in env.actions] == ["lone_seq_a"]
    assert [r.name for r in env.resources] == ["seqr_r"]
    assert lifted[0].rows == ()


def test_parses_clean(lifted):
    pssparser = pytest.importorskip("pssparser")
    parser = pssparser.Parser()
    parser.parses([(UVM_PKG.name, UVM_PKG.read_text()),
                   ("env.pss", write(components.pss_file(*lifted)))])
    parser.link()
    assert [m["message"] for m in parser.markers] == []

"""psslift.model.uvm.tree: the component tree read from build_phase (plan P2)."""
import pathlib

import pytest

from psslift import frontend
from psslift.frontend import load
from psslift.model.uvm.tree import tree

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
  class item2 extends item;
    `uvm_object_utils(item2)
    rand int extra;
    function new(string name = "item2"); super.new(name); endfunction
  endclass
  class item3 extends item;
    `uvm_object_utils(item3)
    function new(string name = "item3"); super.new(name); endfunction
  endclass
  class drv extends uvm_driver #(item);
    `uvm_component_utils(drv)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass
  class drv2 extends drv;
    `uvm_component_utils(drv2)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass
  class mon extends uvm_monitor;
    `uvm_component_utils(mon)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass
  class agt extends uvm_agent;
    `uvm_component_utils(agt)
    uvm_sequencer #(item) sqr;
    drv d;
    mon m;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      m = new("m", this);
      if (is_active == UVM_ACTIVE) begin
        sqr = uvm_sequencer #(item)::type_id::create("sqr", this);
        d = drv::type_id::create("d", this);
      end
    endfunction
  endclass
  class quiet_agt extends agt;
    `uvm_component_utils(quiet_agt)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      super.build_phase(phase);
      m = mon::type_id::create("quiet_m", this);
    endfunction
  endclass
  class mon2 extends mon;
    `uvm_component_utils(mon2)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass
  class env extends uvm_env;
    `uvm_component_utils(env)
    agt a_init, a_tgt;
    quiet_agt q;
    mon mons[2];
    item it;
    string nm = "tgt";
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      set_type_override_by_type(item::get_type(), item2::get_type());
      item3::type_id::set_type_override(item::get_type());
      drv::type_id::set_inst_override(drv2::get_type(), "init.*", this);
      set_inst_override("q.quiet_m", "mon", "mon2");
      uvm_factory::get().set_inst_override_by_type(mon::get_type(), mon2::get_type(), "*.a_tgt.m");
      uvm_factory::get().set_type_override_by_name(nm, "item2");
      a_init = agt::type_id::create("init", this);
      a_tgt = agt::type_id::create(nm, this);
      q = quiet_agt::type_id::create("q", this);
      foreach (mons[i]) mons[i] = mon::type_id::create($sformatf("mon%0d", i), this);
      it = item::type_id::create("it");
    endfunction
  endclass
endpackage
module top; endmodule
"""


@pytest.fixture(scope="module")
def t(tmp_path_factory):
    src = tmp_path_factory.mktemp("bench") / "bench.sv"
    src.write_text(BENCH)
    fe = load([str(src)])
    assert fe.ok, [str(r) for r in fe.diags]
    return tree(fe, "b::env", path="uvm_test_top.env")


def _paths(insts):
    for i in insts:
        yield i.path
        yield from _paths(i.children)


def _find(t, path):
    return next(i for i in _iter(t.env.children) if i.path == path)


def _iter(insts):
    for i in insts:
        yield i
        yield from _iter(i.children)


def test_paths_use_the_string_name(t):
    assert list(_paths(t.env.children)) == [
        "uvm_test_top.env.init", "uvm_test_top.env.init.m",
        "uvm_test_top.env.init.sqr", "uvm_test_top.env.init.d",
        "uvm_test_top.env.a_tgt", "uvm_test_top.env.a_tgt.m",
        "uvm_test_top.env.a_tgt.sqr", "uvm_test_top.env.a_tgt.d",
        "uvm_test_top.env.q", "uvm_test_top.env.q.quiet_m",
        "uvm_test_top.env.q.sqr", "uvm_test_top.env.q.d",
    ]


def test_new_takes_the_member_type(t):
    m = _find(t, "uvm_test_top.env.init.m")
    assert (m.cls, m.member, m.cond) == ("b::mon", "m", None)


def test_conditional_creation_keeps_its_condition(t):
    sqr = _find(t, "uvm_test_top.env.init.sqr")
    assert sqr.cond == "is_active == UVM_ACTIVE"
    assert sqr.cls == "uvm_pkg::uvm_sequencer"
    warned = [r.reason for r in t.rows if "created only if" in r.reason]
    assert "uvm_test_top.env.init.sqr is created only if " \
        "is_active == UVM_ACTIVE; lifted as always present" in warned


def test_derived_build_phase_replaces_a_member(t):
    m = _find(t, "uvm_test_top.env.q.quiet_m")
    assert m.member == "m"
    assert "uvm_test_top.env.q.m" not in list(_paths(t.env.children))


def test_loop_and_non_literal_name_are_reported(t):
    reasons = [r.reason for r in t.rows]
    assert "mons is created in a loop; not lifted" in reasons
    assert ("instance name of a_tgt is not a string literal; "
            "using the member name") in reasons
    assert all(r.severity == "warning" for r in t.rows)


def test_overrides_are_collected_in_order(t):
    assert [(o.orig, o.repl, o.inst) for o in t.overrides] == [
        ("b::item", "b::item2", None),
        ("b::item3", "b::item", None),
        ("b::drv", "b::drv2", "uvm_test_top.env.init.*"),
        ("b::mon", "b::mon2", "uvm_test_top.env.q.quiet_m"),
        ("b::mon", "b::mon2", "*.a_tgt.m"),
    ]
    assert all(o.loc is not None for o in t.overrides)


def test_instance_overrides_replace_the_created_class(t):
    assert _find(t, "uvm_test_top.env.init.d").cls == "b::drv2"
    assert _find(t, "uvm_test_top.env.a_tgt.d").cls == "b::drv"
    assert _find(t, "uvm_test_top.env.q.quiet_m").cls == "b::mon2"
    assert _find(t, "uvm_test_top.env.a_tgt.m").cls == "b::mon2"
    assert _find(t, "uvm_test_top.env.init.m").cls == "b::mon"


def test_overrides_changing_rand_fields_are_reported(t):
    rows = [r for r in t.rows if r.category == "override"]
    assert [r.reason for r in rows] == [
        "set_type_override_by_name: its classes not read from the text; "
        "override not applied",
        "b::item is overridden by b::item2, which adds extra rand fields; "
        "lifted actions keep b::item's",
    ]
    assert all(r.severity == "warning" and r.loc is not None for r in rows)


def test_component_override_by_another_kind_is_reported(tmp_path):
    src = tmp_path / "k.sv"
    src.write_text(BENCH.replace(
        'set_type_override_by_type(item::get_type(), item2::get_type());',
        'set_type_override_by_type(drv::get_type(), agt::get_type());'))
    fe = load([str(src)])
    assert fe.ok, [str(r) for r in fe.diags]
    rows = [r.reason for r in tree(fe, "b::env").rows if r.category == "override"]
    assert "b::drv (component) is overridden by b::agt (agent)" in rows


def test_items_are_not_instances(t):
    assert not any(p.endswith(".it") for p in _paths(t.env.children))


def test_agents_and_their_sequencers(t):
    assert [(a.cls, [(s.name, s.item_type, s.path) for s in a.sequencers])
            for a in t.agents] == [
        ("b::agt", [("sqr", "b::item", "uvm_test_top.env.init.sqr")]),
        ("b::agt", [("sqr", "b::item", "uvm_test_top.env.a_tgt.sqr")]),
        ("b::quiet_agt", [("sqr", "b::item", "uvm_test_top.env.q.sqr")]),
    ]


def test_bench_a_tree():
    fe = load([str(BENCH_A / "bench_a.sv"), str(BENCH_A / "bench_a_tb.sv")])
    assert fe.ok, [str(r) for r in fe.diags]
    t = tree(fe, "bench_a_base_test")
    assert t.env.cls == "bench_a_tb::bench_a_base_test"
    assert list(_paths(t.env.children)) == [
        "uvm_test_top.env", "uvm_test_top.env.agent",
        "uvm_test_top.env.agent.seqr", "uvm_test_top.env.agent.drv",
        "uvm_test_top.env.agent2", "uvm_test_top.env.agent2.seqr",
        "uvm_test_top.env.agent2.drv", "uvm_test_top.env.vseqr"]
    assert [(a.cls, [(s.item_type, s.path) for s in a.sequencers])
            for a in t.agents] == [
        ("bench_a_tb::bench_a_env",
         [("uvm_pkg::uvm_sequence_item", "uvm_test_top.env.vseqr")]),
        ("bench_a_tb::bus_agent",
         [("bench_a::bus_item", "uvm_test_top.env.agent.seqr")]),
        ("bench_a_tb::bus_agent",
         [("bench_a::bus_item", "uvm_test_top.env.agent2.seqr")])]
    assert t.rows == ()


def test_unknown_root():
    fe = load([str(BENCH_A / "bench_a.sv")])
    with pytest.raises(KeyError):
        tree(fe, "no_such_env")

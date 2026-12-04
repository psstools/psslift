"""psslift.model.uvm.seqr: each sequence bound to its sequencer (plan P2.3)."""
import pathlib

import pytest

from psslift import frontend
from psslift.frontend import load
from psslift.model.uvm.seqr import bind
from psslift.model.uvm.sequences import sequences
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
  class item_b extends uvm_sequence_item;
    `uvm_object_utils(item_b)
    function new(string name = "item_b"); super.new(name); endfunction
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
      sqr = my_seqr::type_id::create("sqr", this);
    endfunction
  endclass
  class other_agt extends uvm_agent;
    `uvm_component_utils(other_agt)
    uvm_sequencer #(item) sqr2;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      sqr2 = uvm_sequencer #(item)::type_id::create("s2", this);
    endfunction
  endclass
  class p_seq extends uvm_sequence #(item);
    `uvm_object_utils(p_seq)
    `uvm_declare_p_sequencer(my_seqr)
    function new(string name = "p_seq"); super.new(name); endfunction
  endclass
  class started_seq extends uvm_sequence #(item);
    `uvm_object_utils(started_seq)
    function new(string name = "started_seq"); super.new(name); endfunction
  endclass
  class derived_seq extends started_seq;
    `uvm_object_utils(derived_seq)
    function new(string name = "derived_seq"); super.new(name); endfunction
  endclass
  class child_seq extends uvm_sequence #(item);
    `uvm_object_utils(child_seq)
    function new(string name = "child_seq"); super.new(name); endfunction
  endclass
  class parent_seq extends uvm_sequence #(item);
    `uvm_object_utils(parent_seq)
    function new(string name = "parent_seq"); super.new(name); endfunction
    task body();
      child_seq c = child_seq::type_id::create("c");
      c.start(m_sequencer, this);
    endtask
  endclass
  class free_seq extends uvm_sequence #(item);
    `uvm_object_utils(free_seq)
    function new(string name = "free_seq"); super.new(name); endfunction
  endclass
  class b_seq extends uvm_sequence #(item_b);
    `uvm_object_utils(b_seq)
    function new(string name = "b_seq"); super.new(name); endfunction
  endclass
  class env extends uvm_env;
    `uvm_component_utils(env)
    agt a_init, a_tgt;
    other_agt o;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      a_init = agt::type_id::create("init", this);
      a_tgt = agt::type_id::create("tgt", this);
      o = other_agt::type_id::create("o", this);
    endfunction
    task run_phase(uvm_phase phase);
      started_seq s = started_seq::type_id::create("s");
      s.start(this.a_tgt.sqr);
    endtask
  endclass
  class test extends uvm_test;
    `uvm_component_utils(test)
    env e;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    function void build_phase(uvm_phase phase);
      e = env::type_id::create("e", this);
    endfunction
  endclass
  class test2 extends test;
    `uvm_component_utils(test2)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
    task run_phase(uvm_phase phase);
      uvm_sequence_base s;
      s = parent_seq::type_id::create("p");
      s.start(e.o.sqr2);
    endtask
  endclass
endpackage
module top; endmodule
"""

INIT, TGT, O = ("uvm_test_top.e.init.sqr", "uvm_test_top.e.tgt.sqr",
                "uvm_test_top.e.o.s2")


@pytest.fixture(scope="module")
def bench(tmp_path_factory):
    src = tmp_path_factory.mktemp("bench") / "bench.sv"
    src.write_text(BENCH)
    fe = load([str(src)])
    assert fe.ok, [str(r) for r in fe.diags]
    return fe, sequences(fe), tree(fe, "b::test")


@pytest.fixture(scope="module")
def bound(bench):
    return bind(*bench)


def _b(bound, name):
    b = bound[0][f"b::{name}"]
    return b.paths, b.how


def test_p_sequencer_binds_every_instance_of_its_class(bound):
    assert _b(bound, "p_seq") == ((INIT, TGT), "p_sequencer")


def test_start_in_a_component_follows_its_handle_path(bound):
    assert _b(bound, "started_seq") == ((TGT,), "start")


def test_subclass_takes_its_base_binding(bound):
    assert _b(bound, "derived_seq") == ((TGT,), "base")


def test_start_in_a_derived_test_through_a_base_handle(bound):
    assert _b(bound, "parent_seq") == ((O,), "start")


def test_start_on_own_sequencer_in_a_sequence(bound):
    assert _b(bound, "child_seq") == ((O,), "start")


def test_item_type_is_the_last_inference(bound):
    assert _b(bound, "free_seq") == ((INIT, TGT, O), "item")


def test_unbound_sequence_is_reported_with_a_fix(bound):
    assert _b(bound, "b_seq") == ((), "")
    (row,) = bound[1]
    assert row.category == "sequencer" and "b::b_seq" in row.reason
    assert row.fix == 'sequencer."b::b_seq" = "<sequencer path>"'
    assert row.loc is not None


def test_toml_class_entry_wins(bench):
    out, rows = bind(*bench, sequencers={"b::started_seq": "x.y"})
    assert (out["b::derived_seq"].paths, out["b::derived_seq"].how) == \
        (("x.y",), "toml")


def test_toml_star_binds_only_the_unbound(bench):
    out, rows = bind(*bench, sequencers={"*": "z"})
    assert (out["b::b_seq"].paths, out["b::b_seq"].how) == (("z",), "toml")
    assert out["b::p_seq"].how == "p_sequencer" and rows == ()


def test_bench_a_binds_to_its_agent_sequencer():
    fe = load([str(BENCH_A / "bench_a.sv"), str(BENCH_A / "bench_a_tb.sv")])
    out, rows = bind(fe, sequences(fe), tree(fe, "bench_a_base_test"))
    assert rows == ()
    # p_sequencer and item type match both agents; native_test starts
    # read_seq on the first only.
    both = ("uvm_test_top.env.agent.seqr", "uvm_test_top.env.agent2.seqr")
    assert out["bench_a::write_seq"].paths == both
    assert out["bench_a::read_seq"].paths == both[:1]
    assert out["bench_a::read_seq"].how == "start"
    assert out["bench_a::write_seq"].how == "p_sequencer"

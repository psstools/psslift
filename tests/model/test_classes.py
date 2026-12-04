"""psslift.model.uvm.classes: every user class classified by its UVM base
(plan P1a)."""
import dataclasses

import pytest

from psslift import frontend
from psslift.frontend import load
from psslift.model import BodyClass, RandField, SeqClass
from psslift.model.uvm.classes import UvmKind, by_kind, user_classes

pytestmark = [
    pytest.mark.uvm,
    pytest.mark.skipif(not frontend.REPO_UVM.is_dir(),
                       reason="packages/uvm/src absent"),
]

BENCH = """\
`include "uvm_macros.svh"
package b; import uvm_pkg::*;
  class item extends uvm_sequence_item;
    function new(string name = "item"); super.new(name); endfunction
  endclass
  typedef uvm_sequencer #(item) seqr_t;
  class my_seqr extends uvm_sequencer #(item);
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass
  virtual class base_seq extends uvm_sequence #(item);
    function new(string name = "base_seq"); super.new(name); endfunction
  endclass
  class seq extends base_seq;
    function new(string name = "seq"); super.new(name); endfunction
  endclass
  class drv extends uvm_driver #(item);
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass
  class agt extends uvm_agent;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass
  class env extends uvm_env;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass
  class base_test extends uvm_test;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass
  class t1 extends base_test;
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass
  class ctrl_reg extends uvm_reg;
    function new(string name = "ctrl"); super.new(name, 32, UVM_NO_COVERAGE); endfunction
  endclass
  class blk extends uvm_reg_block;
    function new(string name = "blk"); super.new(name); endfunction
  endclass
  class cfg extends uvm_object;
    function new(string name = "cfg"); super.new(name); endfunction
  endclass
  class plain; endclass
endpackage
import uvm_pkg::*;
class gseq #(type T = b::item) extends uvm_sequence #(T); endclass
class nodef #(type T) extends uvm_sequence_item; endclass
class uses_nodef extends nodef #(int); endclass
virtual class vgen #(type T) extends uvm_object; endclass
module top; endmodule
"""


@pytest.fixture(scope="module")
def classes(tmp_path_factory):
    src = tmp_path_factory.mktemp("bench") / "bench.sv"
    src.write_text(BENCH)
    fe = load([str(src)])
    assert fe.ok, [str(r) for r in fe.diags]
    return {c.path: c for c in user_classes(fe)}, str(src)


@pytest.mark.parametrize("path,kind", [
    ("b::item", UvmKind.SEQUENCE_ITEM),
    ("b::my_seqr", UvmKind.SEQUENCER),
    ("b::base_seq", UvmKind.SEQUENCE),
    ("b::seq", UvmKind.SEQUENCE),
    ("b::drv", UvmKind.COMPONENT),
    ("b::agt", UvmKind.AGENT),
    ("b::env", UvmKind.COMPONENT),
    ("b::base_test", UvmKind.TEST),
    ("b::t1", UvmKind.TEST),
    ("b::ctrl_reg", UvmKind.REG),
    ("b::blk", UvmKind.REG_BLOCK),
    ("b::cfg", None),
    ("b::plain", None),
    ("gseq", UvmKind.SEQUENCE),
    ("nodef", UvmKind.SEQUENCE_ITEM),
    ("uses_nodef", UvmKind.SEQUENCE_ITEM),
    ("vgen", None),
])
def test_kind(classes, path, kind):
    assert classes[0][path].kind == kind


def test_only_user_classes(classes):
    # UVM's own classes and the typedef'd specialization are not listed.
    assert not [p for p in classes[0] if p.startswith("uvm_pkg::")]
    assert "b::seqr_t" not in classes[0]


def test_nearest_uvm_base_wins(classes):
    # uvm_sequence_base derives from uvm_sequence_item; uvm_test from
    # uvm_component: the nearest one decides.
    by = classes[0]
    assert by["b::seq"].uvm_base == "uvm_sequence_base"
    assert by["b::seq"].bases == ("b::base_seq", "uvm_pkg::uvm_sequence",
                                  "uvm_pkg::uvm_sequence_base")
    assert by["b::t1"].bases == ("b::base_test", "uvm_pkg::uvm_test")
    assert by["b::my_seqr"].uvm_base == "uvm_sequencer_base"


def test_abstract_and_generic(classes):
    by = classes[0]
    assert by["b::base_seq"].abstract and not by["b::seq"].abstract
    assert by["vgen"].abstract and by["vgen"].generic
    assert by["gseq"].generic and not by["b::seq"].generic
    assert by["vgen"].symbol is None       # never specialized


def test_loc_is_the_declaration(classes):
    by, src = classes
    loc = by["b::seq"].loc
    assert (loc.file, loc.line) == (src, 13)
    assert by["gseq"].loc.line == 43


def test_by_kind(classes):
    seqs = by_kind(list(classes[0].values()), UvmKind.SEQUENCE)
    assert [c.path for c in seqs] == ["b::base_seq", "b::seq", "gseq"]


def test_model_dataclasses_are_frozen_and_hashable():
    f = RandField("a", "bit [7:0]", "b::seq", "rand", None)
    s = SeqClass("b::seq", "b::base_seq", None, "b::item", None,
                 rand_fields=(f,), body=BodyClass.ABSTRACT)
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.cls = "x"
    assert hash(s) == hash(SeqClass("b::seq", "b::base_seq", None, "b::item",
                                    None, rand_fields=(f,),
                                    body=BodyClass.ABSTRACT))
    assert BodyClass("reactive") is BodyClass.REACTIVE

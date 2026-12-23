"""Settings: public non-rand fields that a sequence only reads
(docs/plan/pss-uvm-pkg-plan.md §5.3 item 1). They become action inputs that
keep the SV default; what PSS cannot set gets a report row."""
import re

import pytest

from psslift import config, frontend
from psslift.config import Config
from psslift.frontend import load
from psslift.lift import actions, ir, pss_writer, report, sv_writer
from psslift.model.uvm.sequences import sequences

pytestmark = [
    pytest.mark.uvm,
    pytest.mark.skipif(not frontend.REPO_UVM.is_dir(),
                       reason="packages/uvm/src absent"),
]

SRC = """\
`include "uvm_macros.svh"
package p; import uvm_pkg::*;
  typedef enum {A, B, C} e_t;
  class cfg extends uvm_object; int x; endclass
  class s extends uvm_sequence;
    // inputs
    int unsigned n = 3;  int neg = -2;  e_t e = B;  bit [7:0] zero;
    localparam int P = 4;  int calc = P * 2;  bit status = 1;  int copied = 6;
    // cannot be set
    logic [3:0] x4;  int rnd = $urandom;  string str = "x";  int q[$];
    bit [99:0] wide = 5;  static int st = 1;  cfg c;  int in_new = 1;
    // the class's own state, or not for others to set
    int res, by_this, inc, elem[2], by_ref, by_rand;  int stack[$];
    bit [7:0] part;  cfg own;  event ev;  const int k = 2;
    protected int prot = 1;  rand bit r;
    `uvm_object_utils_begin(s)
      `uvm_field_int(n, UVM_ALL_ON)
    `uvm_object_utils_end
    function new(string name = ""); super.new(name); own = new; endfunction
    function void do_copy(uvm_object rhs); copied = 0; endfunction
    function void help(); this.by_this = 2; inc++; endfunction
    function void refs(ref int a); a = 1; endfunction
    virtual task body();
      if (n > 1 && c != null) c.x = 1;
      help(); refs(by_ref); elem[1] = 1; part[2] = 1; stack.push_back(q.size());
      void'(std::randomize(by_rand)); res = 1; -> ev;
    endtask
  endclass
  class d extends s;                 // another default for one of them
    `uvm_object_utils(d)
    int calc = 9;
    function new(string name = ""); super.new(name); endfunction
  endclass
  class w extends s;                 // sets what its base only reads
    `uvm_object_utils(w)
    function new(string name = ""); super.new(name); endfunction
    task body(); neg = n; super.body(); endtask
  endclass
  class o extends s;                 // only reads its base's result
    `uvm_object_utils(o)
    function new(string name = ""); super.new(name); endfunction
    task body(); #(res); endtask
  endclass
endpackage
module top; endmodule
"""
INPUTS = {"n": ir.Lit(3), "neg": ir.Lit(-2), "e": ir.EnumItem("e_t", "B"),
          "zero": ir.Lit(0), "calc": ir.Lit(8), "status": ir.Lit(1),
          "copied": ir.Lit(6), "in_new": ir.Lit(1)}


@pytest.fixture(scope="module")
def seqs(tmp_path_factory):
    src = tmp_path_factory.mktemp("settings") / "s.sv"
    # `in_new` changes sides: written by the constructor, so left out.
    src.write_text(SRC.replace("own = new;", "own = new; in_new = 7;"))
    fe = load([str(src)])
    assert fe.ok, [str(r) for r in fe.diags]
    return {s.cls.removeprefix("p::"): s for s in sequences(fe)}


def _split(s):
    return ({f.name: f.default for f in s.settings if f.default is not None},
            {f.name: f.refusal.reason for f in s.settings if f.refusal})


def test_what_is_a_setting(seqs):
    inputs, refused = _split(seqs["s"])
    want = dict(INPUTS)
    del want["in_new"]
    assert inputs == want
    assert set(refused) == {"x4", "rnd", "str", "q", "wide", "st", "c"}
    assert "handle (cfg)" in refused["c"]


def test_derived_classes(seqs):
    assert _split(seqs["d"])[0]["calc"] == ir.Lit(9)
    inputs, refused = _split(seqs["w"])
    assert "neg" not in inputs and "w sets it itself" in refused["neg"]
    assert "result of the action it extends" in _split(seqs["o"])[1]["res"]


def test_action_fields_keep_the_sv_default(seqs):
    lift = actions.lift_actions(list(seqs.values()))
    text = pss_writer.write(actions.pss_file(lift, "top_c"))
    base = text[text.index("action s_a"):text.index("action w_a")]
    assert "constraint default n == 3;" in base
    assert "constraint default neg == -2;" in base
    assert "constraint default e == e_t::B;" in base
    der = text[text.index("action d_a"):text.index("action o_a")]
    assert der.count("constraint default") == 1
    assert "constraint default calc == 9;" in der


def test_glue_sets_them_before_randomize(seqs):
    all_ = list(seqs.values())
    glue = sv_writer.glue(all_, actions.lift_actions(all_), "top_c")
    task = glue[glue.index("task psslift_s("):]
    task = task[:task.index("endtask")]
    assert "seq.status = status_;" in task
    assert "void'($cast(seq.e, int'(e)));" in task
    assert task.index("seq.n = n;") < task.index("seq.randomize()")
    assert "n == local::n" not in task and "r == local::r" in task


def test_every_field_left_out_has_a_row(seqs):
    all_ = list(seqs.values())
    lift = actions.lift_actions(all_)
    rows = report.build(all_, lift, cfg=Config()).rows
    text = "\n".join(e.row.reason for e in rows)
    for f in ("x4", "rnd", "str", "q", "wide", "st", "c", "neg", "res"):
        assert text.count(f"`{f}` cannot be set from PSS") == 1, f
    # The glue sets this handle to the sequence's component.
    rows = report.build(all_, lift, cfg=Config(),
                        handles={c: "c" for c in (s.cls for s in all_)}).rows
    assert not any("`c` cannot" in e.row.reason for e in rows)


# --- Constraints that read settings, and fields PSS cannot see the limits of

UNSEEN = """\
`include "uvm_macros.svh"
package p; import uvm_pkg::*;
  class base extends uvm_sequence #(uvm_sequence_item);
    `uvm_object_utils(base)
    int unsigned top = 4;  cfg_t c;
    rand int unsigned n, m, both, free_;
    constraint c_n { n inside {[1:top]}; }
    constraint c_m { m < c.lim; }
    constraint c_both { both < c.lim; both > 2; }
    function new(string name = ""); super.new(name); endfunction
    task body(); #1; endtask
  endclass
  class der extends base;            // gives PSS a limit of `m`
    `uvm_object_utils(der)
    constraint c_m2 { m < 9; }
    function new(string name = ""); super.new(name); endfunction
  endclass
  class vseq extends uvm_sequence;   // only starts another
    `uvm_object_utils(vseq)
    `uvm_declare_p_sequencer(vsqr_t)
    int unsigned most = 3, other = 1;  cfg_t c;
    rand int unsigned k, j;
    constraint c_k { k <= most; }
    constraint c_j { j < c.lim; }
    base b;
    function new(string name = ""); super.new(name); endfunction
    task body();
      repeat (k) `uvm_do_on(b, p_sequencer.s)
    endtask
  endclass
endpackage
module top; endmodule
""".replace("  class base", """\
  class cfg_t extends uvm_object; int unsigned lim = 5; endclass
  class vsqr_t extends uvm_sequencer;
    `uvm_component_utils(vsqr_t)
    uvm_sequencer #(uvm_sequence_item) s;
    function new(string name, uvm_component parent);
      super.new(name, parent);
    endfunction
  endclass
  class base""", 1)


@pytest.fixture(scope="module")
def unseen(tmp_path_factory):
    src = tmp_path_factory.mktemp("unseen") / "u.sv"
    src.write_text(UNSEEN)
    fe = load([str(src)])
    assert fe.ok, [str(r) for r in fe.diags]
    return sequences(fe)


def _lifted(seqs, toml=""):
    """What *toml* makes of *seqs*: the PSS of each action, the glue, the
    lift and the report."""
    cfg = config.parse(toml)
    seqs = config.apply(cfg, seqs)
    lift = actions.lift_actions(list(seqs))
    text = pss_writer.write(actions.pss_file(lift, "top_c"))
    acts = {m[1]: m[0] for m in re.finditer(
        r"action (\w+)_a\b.*?(?=\n    (?:abstract )?action|\Z)", text, re.S)}
    return (acts, sv_writer.glue(list(seqs), lift, "top_c"), lift,
            report.build(list(seqs), lift, cfg=cfg))


def _unseen_rows(rep):
    return {(e.cls, e.row.fix) for e in rep.rows
            if actions._UNSEEN in e.row.reason}


def test_constraint_reading_a_setting_lifts(unseen):
    acts, glue, _, _ = _lifted(unseen)
    assert "n in [1..top];" in acts["base"]
    assert "constraint default top == 4;" in acts["base"]
    # SV checks the same limit, so it must have the setting by then.
    task = glue[glue.index("task psslift_base("):]
    assert task.index("seq.top = top;") < task.index("seq.randomize()")


def test_field_with_only_residual_constraints_is_left_to_sv(unseen):
    acts, glue, lift, rep = _lifted(unseen)
    assert "rand bit[32] m;" not in acts["base"]
    # One constraint that PSS sees, or none in SV either: PSS chooses.
    assert "rand bit[32] both;" in acts["base"]
    assert "rand bit[32] free_;" in acts["base"]
    assert ("p::base", "m", actions._UNSEEN) in lift.unpassed
    assert "m: not passed (PSS sees none of its constraints)" in glue
    task = glue[glue.index("task psslift_base("):]
    assert "local::m;" not in task[:task.index("endtask")]
    assert _unseen_rows(rep) == {("p::base", 'pass."p::base" = ["m"]'),
                                 ("p::vseq", 'pass."p::vseq" = ["j"]')}


def test_pass_gives_the_field_back_to_pss(unseen):
    acts, glue, lift, rep = _lifted(unseen, '[pass]\n"p::base" = ["m"]\n')
    assert "rand bit[32] m;" in acts["base"]
    assert "m: not passed" not in glue
    assert _unseen_rows(rep) == {("p::vseq", 'pass."p::vseq" = ["j"]')}
    assert "rand bit[32] m;" not in acts["der"]     # inherited


def test_suggested_pass_table_answers_the_rows(unseen):
    text = report.suggested(_lifted(unseen)[3])
    assert config.parse(text).passed == {"p::base": ("m",), "p::vseq": ("j",)}
    table = text[text.index("[pass]"):]
    assert _unseen_rows(_lifted(unseen, table)[3]) == set()


def test_residual_block_can_take_a_field_from_pss(unseen):
    acts, _, _, rep = _lifted(unseen, '[residual]\n"p::base" = ["c_both"]\n')
    assert "rand bit[32] both;" not in acts["base"]
    assert ("p::base", 'pass."p::base" = ["both"]') in _unseen_rows(rep)


def test_derived_class_that_limits_the_field_declares_it(unseen):
    acts, glue, lift, _ = _lifted(unseen)
    assert "rand bit[32] m;" in acts["der"] and "m < 9;" in acts["der"]
    assert "rand bit[32] n;" not in acts["der"]
    assert not [u for u in lift.unpassed if u[0] == "p::der"]


def test_activity_keeps_its_fields(unseen):
    acts, _, lift, rep = _lifted(unseen, "activities = true\n")
    v = acts["vseq"]
    assert "repeat" in v                       # it is an activity
    assert "rand bit[32] j;" in v and "k <= most;" in v
    assert "constraint default most == 3;" in v and "other" not in v
    assert ("p::vseq", "other", actions._COMPOUND) in lift.unpassed
    assert ("p::vseq", 'pass."p::vseq" = ["j"]') not in _unseen_rows(rep)

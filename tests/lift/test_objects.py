"""Objects that a sequence holds in a plain handle and only reads: PSS chooses
their contents, and the glue creates them (docs/plan/pss-uvm-pkg-plan.md §5.3
items 1 and 2)."""
import re

import pytest

from psslift import config, frontend
from psslift.frontend import load
from psslift.lift import actions, pss_writer, report, sv_writer
from psslift.model.uvm.sequences import sequences

pytestmark = [
    pytest.mark.uvm,
    pytest.mark.skipif(not frontend.REPO_UVM.is_dir(),
                       reason="packages/uvm/src absent"),
]


def _seq(name, members, base="uvm_sequence", body="#1;"):
    return f"""
  class {name} extends {base};
    `uvm_object_utils({name})
    {members}
    function new(string name = ""); super.new(name); endfunction
    task body(); {body} endtask
  endclass"""


def _obj(name, members, base="uvm_object", utils="uvm_object_utils"):
    return f"""
  class {name} extends {base};
    `{utils}({name})
    {members}
    function new(string name = ""); super.new(name); endfunction
  endclass"""


SRC = """\
`include "uvm_macros.svh"
package q; import uvm_pkg::*;""" + _obj("desc", "rand bit [3:0] other;") + """
endpackage
package p; import uvm_pkg::*;
  typedef enum {A, B, C} e_t;""" + _obj("desc", """
    rand bit [7:0] len;  rand e_t kind;  rand bit [3:0] unseen, late;
    int unsigned most = 9;  e_t mode = B;  string label;
    desc next_;  static int lim = 3;
    constraint c_len { len <= most; len > 0; }
    constraint c_unseen { unseen < lim; }
    constraint c_two { kind != C; (len & unseen) == lim; }
    function void post_randomize(); late = 0; endfunction""") + _obj(
        "wide", "rand bit [7:0] " + ", ".join(f"f{i}" for i in range(20))
        + ";  int k = 6;") + _obj("plain", "int x = 1;") + """
  virtual class virt extends uvm_object;
    rand int x;
    function new(string name = ""); super.new(name); endfunction
  endclass
  class unreg extends uvm_object;
    rand int x;
    function new(string name = ""); super.new(name); endfunction
  endclass
  class comp extends uvm_component;
    `uvm_component_utils(comp)
    rand int x;
    function new(string name, uvm_component parent);
      super.new(name, parent);
    endfunction
  endclass""" + _seq("other_seq", "rand int x;") + _seq("s", """
    desc d;  int n = 2;  rand bit [3:0] r;
    function void post_randomize(); r = 1; endfunction""",
        body="if (d.len > n) #1;") + _seq(
        "der", "rand bit z;", base="s", body="super.body();") + _seq(
        "w", "wide v;", body="if (v.f0 > 1) #1;") + _seq(
        "two", "desc d;  q::desc e;", body="if (d.len > e.other) #1;") + _seq(
        "refused", "comp h_comp; other_seq h_seq; virt h_virt; unreg h_unreg;"
        " plain h_plain; desc made; desc arr[2];",
        body='made = desc::type_id::create("made"); #1;') + """
endpackage
module top; endmodule
"""


@pytest.fixture(scope="module")
def seqs(tmp_path_factory):
    src = tmp_path_factory.mktemp("objects") / "o.sv"
    src.write_text(SRC)
    fe = load([str(src)])
    assert fe.ok, [str(r) for r in fe.diags]
    return sequences(fe)


def _lifted(seqs, toml=""):
    """The PSS, the glue, the lift and the report that *toml* makes of
    *seqs*."""
    cfg = config.parse(toml)
    new = config.apply(cfg, seqs)
    lift = actions.lift_actions(list(new))
    return (pss_writer.write(actions.pss_file(lift, "top_c")),
            sv_writer.glue(list(new), lift, "top_c"), lift,
            report.build(list(seqs), lift, cfg=cfg))


def _part(text, start, end):
    text = text[text.index(start):]
    return text[:text.index(end)]


def _struct(pss, name="desc_s"):
    return _part(pss, f"struct {name} {{", "\n}")


def _action(pss, name):
    return re.search(rf"action {name}_a\b.*?\n    }}", pss, re.S)[0]


def _task(glue, name):
    return _part(glue, f"task psslift_{name}(", "endtask")


def _rows(rep, text):
    return [(e.cls, e.row.severity, e.row.reason, e.row.fix)
            for e in rep.rows if text in e.row.reason]


def test_struct_has_fields_settings_and_constraints(seqs):
    pss, *_ = _lifted(seqs)
    d = _struct(pss)
    for line in ("rand bit[8] len;", "rand bit[32] most;",
                 "constraint default most == 9;",
                 "constraint default mode == e_t::B;", "len <= most;",
                 "len > 0;", "kind != e_t::C;"):
        assert line in re.sub(r" +", " ", d), line
    for f in ("label", "next_", " lim;"):
        assert f not in d.replace("< lim;", "").replace("== lim;", "")
    assert re.search(r"rand desc_s +d;", _action(pss, "s"))


def test_glue_creates_sets_and_randomizes_in_order(seqs):
    task = _task(_lifted(seqs)[1], "s")
    # A handle of its own: Verilator fails on `seq.d.randomize() with`.
    order = ["p::desc psslift_obj_d;",
             'psslift_obj_d = p::desc::type_id::create("d");',
             "seq.d = psslift_obj_d;", "psslift_obj_d.most = d_most;",
             "void'($cast(psslift_obj_d.mode, int'(d_mode)));",
             "psslift_obj_d.randomize() with {", "seq.randomize() with {",
             "seq_base.start("]
    at = [task.index(x) for x in order]
    assert at == sorted(at)
    assert "len == local::d_len;" in task
    assert "most == local::" not in task


def test_inherited_handle(seqs):
    pss, glue, *_ = _lifted(seqs)
    # The action inherits the field; the task of the derived class fills it.
    der = _action(pss, "der")
    assert "action der_a : s_a" in der
    assert "desc_s" not in der and "d.len" in der
    assert "seq.d = psslift_obj_d;" in _task(glue, "der")


def test_handles_the_glue_does_not_fill(seqs):
    pss, glue, _, rep = _lifted(seqs)
    assert not re.search(r"\w_s +(h_|made|arr)", _action(pss, "refused"))
    assert "type_id::create(\"h_" not in _task(glue, "refused")
    text = "\n".join(e.row.reason for e in rep.rows)
    for f in ("h_comp", "h_seq", "h_virt", "h_unreg", "h_plain", "arr",
              "next_"):
        assert text.count(f"`{f}` cannot be set from PSS") == 1, f
    # The sequence makes this one: its own state.
    assert "`made`" not in text


def test_more_values_than_one_import_carries(seqs):
    pss, glue, lift, _ = _lifted(seqs)
    act = _action(pss, "w")
    assert "psslift_w_args0(" in act
    for i in range(20):
        assert len(re.findall(rf"\bv\.f{i}\b", act)) == 1
    task = _task(glue, "w")
    assert len(re.findall(r"^\s+f\d+ == ", task, re.M)) == 20
    assert re.search(r"psslift_obj_v\.k = (\w+\.)?v_k;", task)
    for proto in re.findall(r"import target function .*psslift_w\w*\((.*)\);",
                            pss):
        assert len(proto.split(",")) <= 16


def test_field_with_only_residual_constraints_is_left_to_sv(seqs):
    pss, glue, lift, rep = _lifted(seqs, '[residual]\n"p::desc" = ["c_two"]\n')
    assert "unseen;" not in _struct(pss)
    # Its constraints are all residual now, or it has none in SV.
    assert not re.search(r"rand e_t +kind;", _struct(pss))
    assert re.search(r"rand bit\[4\] +late;", _struct(pss))
    assert ("p::desc", "unseen", actions._UNSEEN) in lift.unpassed
    fixes = {r[3] for r in _rows(rep, actions._UNSEEN)}
    assert fixes == {'pass."p::desc" = ["unseen"]', 'pass."p::desc" = ["kind"]'}
    assert "unseen ==" not in _task(glue, "s")
    toml = '[residual]\n"p::desc" = ["c_two"]\n' \
        '[pass]\n"p::desc" = ["unseen", "kind"]\n'
    pss, glue, _, rep = _lifted(seqs, toml)
    assert re.search(r"rand bit\[4\] +unseen;", _struct(pss))
    assert "unseen == local::d_unseen;" in _task(glue, "s")
    assert not _rows(rep, actions._UNSEEN)


def test_residual_block_of_the_object_clears_its_row(seqs):
    def errors(toml=""):
        return {r[3] for r in _rows(_lifted(seqs, toml)[3], "§6.3")
                if r[0] == "p::desc"}
    assert errors() == {'residual."p::desc" = ["c_unseen"]',
                        'residual."p::desc" = ["c_two"]'}
    assert errors('[residual]\n"p::desc" = ["c_unseen"]\n') == {
        'residual."p::desc" = ["c_two"]'}


def test_rows(seqs):
    rep = _lifted(seqs)[3]
    new = _rows(rep, "nothing sets the handle `d`")
    assert {(c, sev) for c, sev, _, _ in new} == {("p::s", "info"),
                                                 ("p::two", "info")}
    # For the object's field and for a sequence's own.
    late = _rows(rep, "post_randomize writes")
    assert {(c, sev, re.search(r"`(\w+)`", r)[1]) for c, sev, r, _ in late} \
        == {("p::desc", "warning", "late"), ("p::s", "warning", "r")}


def test_same_class_name_in_two_packages(seqs):
    pss, glue, *_ = _lifted(seqs)
    assert re.search(r"rand bit\[4\] +other;", _struct(pss, "q_desc_s"))
    two = _action(pss, "two")
    assert re.search(r"rand desc_s +d;", two)
    assert re.search(r"rand q_desc_s +e;", two)
    assert 'psslift_obj_e = q::desc::type_id::create("e");' in _task(glue, "two")


ACTIVITY = """\
`include "uvm_macros.svh"
package p; import uvm_pkg::*;""" + _obj("desc", "rand bit [7:0] len;") + """
  class vsqr extends uvm_sequencer;
    `uvm_component_utils(vsqr)
    uvm_sequencer #(uvm_sequence_item) s;
    function new(string name, uvm_component parent);
      super.new(name, parent);
    endfunction
  endclass""" + _seq("leaf", "rand bit z;",
                     base="uvm_sequence #(uvm_sequence_item)") + _seq(
    "v", "`uvm_declare_p_sequencer(vsqr)\n    desc d;  leaf l;",
    body="`uvm_do_on(l, p_sequencer.s)") + """
endpackage
module top; endmodule
"""


def test_activity_does_not_fill_the_object(tmp_path):
    src = tmp_path / "a.sv"
    src.write_text(ACTIVITY)
    fe = load([str(src)])
    assert fe.ok, [str(r) for r in fe.diags]
    seqs = sequences(fe)
    assert "desc_s" in _action(_lifted(seqs)[0], "v")
    pss, _, lift, rep = _lifted(seqs, "activities = true\n")
    assert "desc_s" not in pss
    assert ("p::v", "d", actions._COMPOUND) in lift.unpassed
    assert _rows(rep, actions._COMPOUND)
    assert not _rows(rep, "nothing sets the handle")

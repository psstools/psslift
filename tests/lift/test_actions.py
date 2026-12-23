"""psslift.lift.actions: sequences become PSS actions (design §6.4, plan
P1b.4). Rules on hand-built model objects; Bench A end to end as a golden
that pssparser accepts."""
import difflib
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from psslift import frontend
from psslift.lift import actions, ir
from psslift.lift.pss_writer import write
from psslift.loc import Loc
from psslift.model import BodyClass, ConstraintBlock, Field, RandField, SeqClass

import model_cases
import pss_cases

REGEN = "PSSLIFT_GOLDEN_REGEN=1 packages/python/bin/python scripts/regen_golden.py"


def rf(name, t=ir.Bit(8), cls="p::s", **kw):
    return RandField(name, "bit[7:0]", cls, "rand", None, pss_type=t, **kw)


def seq(cls, base="uvm_pkg::uvm_sequence", body=BodyClass.LEAF, **kw):
    return SeqClass(cls, base, None, "p::item", None, body=body, **kw)


def by_name(lift):
    return {a.name: a for a in lift.actions}


def test_leaf_action_and_import():
    lift = actions.lift_actions([seq("p::wr_seq", rand_fields=(
        rf("len"), rf("addr", ir.Bit(32))))])
    a = by_name(lift)["wr_seq_a"]
    assert [(f.name, f.rand) for f in a.fields] == [("len", True), ("addr", True)]
    assert not a.abstract and a.extends is None
    imp, = lift.imports
    assert imp.name == "psslift_wr_seq" and not imp.static
    assert [p.name for p in imp.params] == ["component_h", "len", "addr"]
    call, = a.execs[0].stmts
    assert [getattr(x, "name", None) for x in call.call.args] == \
        ["component_h", "len", "addr"]
    assert lift.classes == (("p::wr_seq", "wr_seq_a"),)


def test_sequencer_path_from_config():
    """``[sequencer]``: an entry for the sequence, then its base, then
    ``"*"``; with none the action passes ``comp.component_h``."""
    base = seq("p::base", body=BodyClass.ABSTRACT)
    seqs = [seq("p::a"), seq("p::b", base="p::base"), seq("p::c"), base]

    def first_arg(lift, name):
        call, = by_name(lift)[name].execs[0].stmts
        return call.call.args[0]

    def find(path):
        return ir.Call("pss_uvm_find", (ir.StrLit(path),))

    lift = actions.lift_actions(seqs, sequencers={
        "p::a": "top.a", "p::base": "top.base", "*": "top.any"})
    assert first_arg(lift, "a_a") == find("top.a")
    assert first_arg(lift, "b_a") == find("top.base")
    assert first_arg(lift, "c_a") == find("top.any")
    assert first_arg(actions.lift_actions(seqs), "c_a") == \
        ir.Member(ir.Ref("comp"), "component_h")


def test_reactive_and_unused_abstract_get_nothing():
    lift = actions.lift_actions([
        seq("p::resp", body=BodyClass.REACTIVE),
        seq("p::base", body=BodyClass.ABSTRACT)])
    assert lift.actions == () and lift.imports == ()


def test_inheritance_mirrors_sv():
    base = seq("p::base", body=BodyClass.ABSTRACT,
               rand_fields=(rf("a", cls="p::base"),),
               constraints=(ConstraintBlock("c", "p::base", None),
                            ConstraintBlock("k", "p::base", None)))
    leaf = seq("p::leaf", base="p::base",
               rand_fields=(rf("a", cls="p::base"), rf("b", cls="p::leaf")),
               constraints=(ConstraintBlock("c", "p::base", None),
                            ConstraintBlock("k", "p::leaf", None)))
    acts = by_name(actions.lift_actions([leaf, base]))
    b, l = acts["base_a"], acts["leaf_a"]
    assert b.abstract and b.execs == ()
    assert l.extends == "base_a"
    assert [f.name for f in l.fields] == ["b"]
    assert [c.name for c in l.constraints] == ["k"]   # override, not copy
    call, = l.execs[0].stmts
    assert [getattr(x, "name", None) for x in call.call.args] == ["component_h", "a", "b"]


def test_refused_and_disabled_fields_left_out():
    lift = actions.lift_actions([seq("p::s", rand_fields=(
        rf("ok"), rf("bad", None), rf("off", disabled=True)))])
    a, = lift.actions
    assert [f.name for f in a.fields] == ["ok"]
    assert [p.name for p in lift.imports[0].params] == ["component_h", "ok"]


def test_scalar_outputs_get_getters():
    outs = (Field("st", "bit[31:0]", "p::s", None, pss_type=ir.Bit(32)),
            Field("arr", "bit[7:0][4]", "p::s", None,
                  pss_type=ir.Array(ir.Bit(8), 4)))
    lift = actions.lift_actions([seq("p::s", outputs=outs)])
    a, = lift.actions
    assert [(f.name, f.rand) for f in a.fields] == [("st", False)]
    assert [i.name for i in lift.imports] == ["psslift_s", "psslift_s_get_st"]
    assert lift.imports[0].ret == ir.Bit(64)
    assert lift.imports[1].ret == ir.Bit(32)
    start, get = a.execs[0].stmts
    assert isinstance(start, ir.Local) and start.name == "psslift_seq"
    assert get == ir.Assign(ir.Ref("st"), ir.Call(
        "psslift_s_get_st", (ir.Ref("psslift_seq"),)))


def test_parameter_names_the_task_uses_itself():
    lift = actions.lift_actions([seq("p::s", rand_fields=(rf("status"), rf("x")))])
    assert [p.name for p in lift.imports[0].params] == \
        ["component_h", "status_", "x"]
    assert lift.actions[0].execs[0].stmts[0].call.args[1] == ir.Ref("status")


def test_rename_and_decls():
    e = ir.EnumDecl("op_e", (("R", 0),))
    lift = actions.lift_actions(
        [seq("p::s", rand_fields=(rf("op", ir.EnumRef("op_e"), pss_decls=(e,)),
                                  rf("op2", ir.EnumRef("op_e"), pss_decls=(e,))))],
        renames={"s": "do_s"})
    assert lift.actions[0].name == "do_s"
    assert lift.enums == (e,)


def test_import_params_are_scalars():
    """Arrays and structs pass one parameter per element; >64 bits none."""
    st = ir.StructDecl("pair_t", (ir.Field("lo", ir.Bit(4), rand=True),
                                  ir.Field("hi", ir.Bit(4), rand=True)))
    lift = actions.lift_actions([seq("p::s", rand_fields=(
        rf("arr", ir.Array(ir.Bit(8), 2)),
        rf("pr", ir.StructRef("pair_t"), pss_decls=(st,)),
        rf("wide", ir.Bit(100))))])
    assert [p.name for p in lift.imports[0].params] == \
        ["component_h", "arr_0", "arr_1", "pr_lo", "pr_hi"]
    call, = lift.actions[0].execs[0].stmts
    assert call.call.args[1] == ir.Index(ir.Ref("arr"), ir.Lit(0))
    assert call.call.args[3] == ir.Member(ir.Ref("pr"), "lo")
    assert [f.name for f in lift.actions[0].fields] == ["arr", "pr", "wide"]
    assert [u[:2] for u in lift.unpassed] == [("p::s", "wide")]


def test_many_args_split_into_calls():
    """The handle + 15 fit one call; more go first through _args<k> calls,
    whose id the later calls take."""
    many = tuple(rf(f"f{i}") for i in range(40))
    lift = actions.lift_actions([seq("p::s", rand_fields=many[:15])])
    assert [i.name for i in lift.imports] == ["psslift_s"]
    lift = actions.lift_actions([seq("p::s", rand_fields=many)])
    assert [(i.name, len(i.params)) for i in lift.imports] == \
        [("psslift_s_args0", 16), ("psslift_s_args1", 16), ("psslift_s", 11)]
    first, second, start = lift.actions[0].execs[0].stmts
    ident = ir.Ref("psslift_args")
    assert (first.name, first.init.args[0]) == ("psslift_args", ir.Ref("f0"))
    assert second.call.args[:2] == (ident, ir.Ref("f16"))
    assert start.call.args[:3] == \
        (ir.Member(ir.Ref("comp"), "component_h"), ident, ir.Ref("f31"))


@pytest.mark.parametrize("n, sizes", [
    (15, [16]), (16, [16, 2]), (30, [16, 16]), (31, [16, 16, 2]),
    (45, [16, 16, 16]), (46, [16, 16, 16, 2])])
def test_every_value_is_passed_once(n, sizes):
    many = tuple(rf(f"f{i}") for i in range(n))
    lift = actions.lift_actions([seq("p::s", rand_fields=many)])
    assert [len(i.params) for i in lift.imports] == sizes
    names = [p.name for i in lift.imports for p in i.params
             if p.name not in ("component_h", "psslift_args")]
    assert names == [f.name for f in many]


def test_residual_location_relative(tmp_path):
    r = ir.Residual("x == f();", Loc(str(tmp_path / "sub" / "a.sv"), 3, 5), "call")
    lift = actions.lift_actions(
        [seq("p::s", constraints=(ConstraintBlock("c", "p::s", None, items=(r,)),))],
        root=str(tmp_path))
    item, = lift.actions[0].constraints[0].items
    assert item.loc.file == "sub/a.sv" and item.loc.line == 3
    assert "// residual (sub/a.sv:3): x == f();" in write(ir.PssFile(
        components=(actions.component("c_c", lift),)))


@pytest.mark.golden
@pytest.mark.uvm
@pytest.mark.skipif(not frontend.REPO_UVM.is_dir(), reason="packages/uvm/src absent")
@pytest.mark.parametrize("name", sorted(model_cases.CASES))
def test_model_golden(name):
    path = pss_cases.GOLDEN_PSS / f"{name}.pss"
    assert path.is_file(), f"no golden {path.name}; run: {REGEN}"
    want = path.read_text(encoding="utf-8")
    got = write(model_cases.CASES[name]())
    diff = "".join(difflib.unified_diff(
        want.splitlines(True), got.splitlines(True), "golden", "written"))
    assert got == want, f"{path.name} differs (regen only for an intended " \
                        f"change: {REGEN}):\n{diff}"


@pytest.mark.parametrize("name", sorted(model_cases.CASES))
def test_model_golden_parses_clean(name):
    pssparser = pytest.importorskip("pssparser")
    path = pss_cases.GOLDEN_PSS / f"{name}.pss"
    parser = pssparser.Parser()
    try:
        parser.parses([(pss_cases.UVM_PKG.name, pss_cases.UVM_PKG.read_text()),
                       (path.name, path.read_text(encoding="utf-8"))])
        parser.link()
    except pssparser.ParseException as e:
        pytest.fail(str(e))
    assert [f"{m['line']}:{m['col']}: {m['severity']}: {m['message']}"
            for m in parser.markers] == []


#: Goldens holding actions; pssc builds each into an image with an API and
#: writes its SV API package (plan P1b Test bullet).
PSSC_CASES = [("wr_seq", "wb_agent_c"), ("bench_a_actions", "bus_agent_c"),
              ("bench_a_env", "bench_a_env_c"),
              ("bench_a_env_activities", "bench_a_env_c"), ("activities", "env_c")]


def _pssc():
    exe = Path(sys.executable).parent / "pssc"
    return str(exe) if exe.is_file() else shutil.which("pssc")


@pytest.mark.slow
@pytest.mark.parametrize("name, root", PSSC_CASES)
def test_pssc_builds_api(name, root, tmp_path):
    pssc = _pssc()
    if pssc is None:
        pytest.skip("pssc not installed")
    src = pss_cases.GOLDEN_PSS / f"{name}.pss"
    zbc, sv = tmp_path / "m.zbc", tmp_path / "api.sv"
    r = subprocess.run([pssc, "build", "--image", str(zbc), "--root", root,
                        "--api", "--export-action", "*",
                        str(pss_cases.UVM_PKG), str(src)],
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    r = subprocess.run([pssc, "sv-api", "-o", str(sv), str(zbc)],
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    text = sv.read_text()
    # Every import is a blocking SV task; a result is its output `status`.
    for line in src.read_text().splitlines():
        m = re.match(r"import target function (\w+(?:\[\d+\])?) (\w+)\(", line)
        if m:
            first = "" if m.group(1) == "void" else r"output [^,)]* status\b"
            assert re.search(
                rf"pure virtual task {m.group(2)}\({first}", text), \
                f"{m.group(2)} is not such a task in the SV API"

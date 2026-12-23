"""SV glue writer (design §7.1, plan P1c.1)."""
import difflib
import os
import re
import subprocess
from pathlib import Path

import pytest

from psslift import frontend
from psslift.lift import actions, flow_writer, ir, sv_writer
from psslift.model import Field, RandField, SeqClass

import model_cases
import pss_cases
from test_actions import REGEN, _pssc


PSS_UVM = Path(flow_writer.pss_uvm_dir(cwd=str(Path(__file__).parent)))


def rf(name, t=ir.Bit(8), cls="p::s"):
    return RandField(name, "bit[7:0]", cls, "rand", None, pss_type=t)


def glue_of(*seqs):
    return sv_writer.glue(seqs, actions.lift_actions(seqs), "c")


def test_sv_type_matches_sv_api():
    assert [sv_writer.sv_type(t) for t in (
        ir.Bit(), ir.Bit(1), ir.Bit(8), ir.Int(), ir.Int(32), ir.Int(12),
        ir.Bool(), ir.EnumRef("op_e"), ir.Str())] == [
        "bit", "bit", "bit [7:0]", "int", "int", "bit signed [11:0]",
        "bit", "op_e", "string"]


def test_task_pins_every_passed_value():
    text = glue_of(SeqClass("p::s", "uvm_pkg::uvm_sequence", None, "p::item",
                            "p::seqr_t", rand_fields=(
                                rf("len"), rf("op", ir.EnumRef("op_e")))))
    assert "class c_lift_imp extends pss_uvm_imp #(c_imp_base #(uvm_object));" in text
    assert "virtual task psslift_s(input bit [63:0] component_h, input bit [7:0] len, " \
           "input op_e op);" in text
    assert "seqr = pss_uvm_handle #(p::seqr_t)::get(" \
        "psslift_seqr(component_h, \"\", \"s\"));" in text
    assert "len == local::len;" in text
    assert "int'(op) == int'(local::op);" in text
    # Through the base class: a field of p::s named `start` hides the task.
    assert "uvm_sequence_base seq_base;" in text
    assert "seq_base = seq;" in text
    assert "seq_base.start(seqr);" in text


def test_values_sent_ahead_are_kept_by_id():
    fields = tuple(rf(f"f{i}") for i in range(40))
    text = glue_of(SeqClass("p::s", "uvm_pkg::uvm_sequence", None, "p::item",
                            None, rand_fields=fields))
    assert "protected psslift_s__args_t psslift_s__args[bit [63:0]];" in text
    assert "virtual task psslift_s_args0(output bit [63:0] status, " \
        "input bit [7:0] f0," in text
    assert "psslift_s__args[status].f0 = f0;" in text
    assert "virtual task psslift_s_args1(input bit [63:0] psslift_args, " \
        "input bit [7:0] f16," in text
    assert "psslift_s__args[psslift_args].f16 = f16;" in text
    assert "psslift_s__args.delete(psslift_args);" in text
    assert "f0 == local::psslift_sent.f0;" in text
    assert "f39 == local::f39;" in text
    assert "seqr = pss_uvm_handle #(uvm_pkg::uvm_sequencer_base)::get(" \
        "psslift_seqr(component_h, \"\", \"s\"));" in text


def test_field_of_another_package():
    """Verilator does not find it by its bare name; only it is written twice."""
    text = glue_of(SeqClass("p::s", "q::b", None, "p::item", None, rand_fields=(
        rf("far", cls="q::b"), rf("near"))))
    lines = [line.strip() for line in text.splitlines()]
    k = lines.index("seq.far == local::far;")
    assert lines[k - 1].startswith("`ifdef VERILATOR")
    assert lines[k + 1:k + 5] == \
        ["`else", "far == local::far;", "`endif", "near == local::near;"]


def test_getters_read_the_run_with_their_id():
    text = glue_of(SeqClass("p::s", "uvm_pkg::uvm_sequence", None, "p::item",
                            None, outputs=tuple(
                                Field(n, "bit[31:0]", "p::s", None,
                                      pss_type=ir.Bit(32)) for n in ("st", "u"))))
    assert "protected p::s psslift_s__runs[bit [63:0]];" in text
    assert "virtual task psslift_s(output bit [63:0] status, " \
        "input bit [63:0] component_h);" in text
    assert "psslift_s__runs[status] = seq;" in text
    assert "virtual task psslift_s_get_st(output bit [31:0] status, " \
        "input bit [63:0] psslift_seq);" in text
    st = text.index("status = psslift_s__runs[psslift_seq].st;")
    u = text.index("status = psslift_s__runs[psslift_seq].u;")
    assert text.count("psslift_s__runs.delete(psslift_seq);") == 1
    assert st < u < text.index("psslift_s__runs.delete(psslift_seq);")
    assert "if (!seq.randomize())" in text


@pytest.mark.golden
@pytest.mark.uvm
@pytest.mark.skipif(not frontend.REPO_UVM.is_dir(), reason="packages/uvm/src absent")
@pytest.mark.parametrize("name", sorted(model_cases.SV_CASES))
def test_glue_golden(name):
    path = model_cases.GOLDEN_SV / f"{name}.sv"
    assert path.is_file(), f"no golden {path.name}; run: {REGEN}"
    want = path.read_text(encoding="utf-8")
    got = model_cases.SV_CASES[name][2]()
    diff = "".join(difflib.unified_diff(
        want.splitlines(True), got.splitlines(True), "golden", "written"))
    assert got == want, f"{path.name} differs (regen only for an intended " \
                        f"change: {REGEN}):\n{diff}"


def _runtime_sv(tmp_path):
    """The SV packages sv-api output depends on, in compile order, and the
    include directory they need."""
    eng = pytest.importorskip("zuspec.rt.eng")
    bc = pytest.importorskip("zuspec.be.bc")
    pssc = pytest.importorskip("pssc")
    pssc_sv = Path(pssc.__file__).parent / "share" / "sv"
    # pssvm_pkg.sv names a function `global`, an SV keyword slang rejects;
    # compile a copy with it renamed until pssc renames it.
    pssvm = tmp_path / "pssvm_pkg.sv"
    pssvm.write_text(re.sub(r"\bglobal\(", "global_opt(",
                            (pssc_sv / "pssvm_pkg.sv").read_text()))
    files = [Path(eng.__path__[0]) / "share" / "sv" / "zsp_rt_bc_pkg.sv",
             pssc_sv / "pssc_reg_pkg.sv", pssvm, pssc_sv / "pssvm_uvm_pkg.sv",
             PSS_UVM / "src/sv/pss_uvm_pkg.sv",
             PSS_UVM / "src/sv/pss_uvm_pssvm_pkg.sv"]
    return [str(f) for f in files], Path(bc.__path__[0]) / "share" / "sv"


@pytest.mark.slow
@pytest.mark.uvm
@pytest.mark.skipif(not frontend.REPO_UVM.is_dir(), reason="packages/uvm/src absent")
@pytest.mark.parametrize("name", sorted(model_cases.SV_CASES))
def test_glue_elaborates(name, tmp_path):
    """The golden glue, with UVM, the bench and pssc's SV API for the
    matching PSS golden, elaborates with no error in pyslang."""
    pssc = _pssc()
    if pssc is None:
        pytest.skip("pssc not installed")
    pss, root, _build = model_cases.SV_CASES[name]
    zbc, api = tmp_path / "m.zbc", tmp_path / "api.sv"
    r = subprocess.run([pssc, "build", "--image", str(zbc), "--root", root,
                        "--api", "--export-action", "*",
                        str(PSS_UVM / "src/pss/pss_uvm_pkg.pss"),
                        str(pss_cases.GOLDEN_PSS / f"{pss}.pss")],
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    r = subprocess.run([pssc, "sv-api", "-o", str(api), str(zbc)],
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    runtime, incdir = _runtime_sv(tmp_path)
    (tmp_path / f"{root}_lift_test.svh").write_text(sv_writer.host_test(root))
    tpkg = tmp_path / f"{root}_lift_test_pkg.sv"
    tpkg.write_text(sv_writer.wrap_test(root))
    fe = frontend.load([f"+incdir+{incdir}", f"+incdir+{tmp_path}",
                        f"+incdir+{PSS_UVM / 'src/sv'}", *runtime,
                        str(api), str(model_cases.BENCH_A),
                        str(model_cases.GOLDEN_SV / f"{name}.sv"), str(tpkg)])
    # pssc's defect, not the glue's: the default body of an import that returns
    # a string says `status = 0;` / `return 0;` (plan section 7).
    known = "no implicit conversion from 'int' to 'string'"
    assert [str(d) for d in fe.diags
            if not (str(api) in str(d) and known in str(d))] == []


def test_host_seq_runs_named_export():
    text = glue_of(SeqClass("p::s", "uvm_pkg::uvm_sequence", None, "p::item",
                            None))
    assert "class c_lift_host_seq extends pss_uvm_host_seq #(c_exp_if);" in text
    assert '$value$plusargs("psslift.export=%s", action)' in text
    assert "vm = pss_uvm_load();" in text
    assert "pss = c_rt::create(vm, imp);" in text
    assert "super.run_actions();" in text
    assert "set_root(" not in text   # no env


def test_env_glue_looks_below_the_given_root():
    s = SeqClass("p::s", "uvm_pkg::uvm_sequence", None, "p::item", "p::seqr_t")
    text = sv_writer.glue([s], actions.lift_actions([s]), "c",
                          seqrs={"p::s": "seqr"}, root_inst="uvm_test_top.e")
    assert "::get(psslift_seqr(component_h, \"seqr\", \"s\"));" in text
    assert "to_handle(get_root())" not in text
    assert '$value$plusargs("psslift.root=%s", root_inst)' in text
    assert "imp.set_root(env);" in text


def test_host_test_starts_host_seq():
    text = sv_writer.host_test("c", "my_base_test")
    assert "class c_lift_test extends my_base_test;" in text
    assert "phase.raise_objection(this);" in text
    assert "seq.start(null);" in text
    pkg = sv_writer.wrap_test("c", ["my_tests_pkg"])
    assert "import my_tests_pkg::*;" in pkg
    assert '`include "c_lift_test.svh"' in pkg


def test_host_test_runs_statements_around_the_action():
    text = sv_writer.host_test("c", "b", before=["wait_reset()", "go();"],
                               after=["stop()"])
    lines = [ln.strip() for ln in text.splitlines()]
    order = [lines.index(x) for x in (
        "phase.raise_objection(this);", "wait_reset();", "go();",
        "seq.start(null);", "stop();", "phase.drop_objection(this);")]
    assert order == sorted(order)


@pytest.mark.golden
@pytest.mark.skipif(not frontend.REPO_UVM.is_dir(), reason="packages/uvm/src absent")
@pytest.mark.parametrize("name", sorted(model_cases.FLOW_CASES))
def test_flow_golden(name):
    import yaml
    path = model_cases.GOLDEN_FLOW / f"{name}.yaml"
    assert path.is_file(), f"no golden {path.name}; run: {REGEN}"
    got = model_cases.FLOW_CASES[name]()
    assert got == path.read_text(encoding="utf-8"), \
        f"{path.name} differs (regen only for an intended change: {REGEN})"
    tasks = {t["name"]: t for t in yaml.safe_load(got)["package"]["tasks"]}
    assert tasks["build"]["uses"] == "hdlsim.vlt.SimImage"
    assert "psslift.export=${{ export }}" in tasks["run"]["with"]["plusargs"]


def test_root_component_is_the_env_itself():
    """uvm_component_c has no handle for the root; its glue takes the env."""
    s = SeqClass("p::s", "uvm_pkg::uvm_sequence", None, "p::item", "p::seqr_t")
    text = sv_writer.glue([s], actions.lift_actions([s]), "c",
                          seqrs={"p::s": "vseqr"}, root_inst="uvm_test_top.e",
                          at_root=["p::s"])
    assert "component_h = pss_uvm_handle_table::to_handle(get_root());" in text


def test_flow_passes_language_options_to_the_build():
    paths = flow_writer.PsscPaths("/rt/bc.sv", "/rt", "/pssvm", "/rt/l.so")
    args = flow_writer.language_args(
        "vlt", {"v": "1364-2001", "vh": "1364-1995"}, "1ns/1ps")
    text = flow_writer.flow("c", ["/b/tb.sv"], ["top"], paths, "/pu", args=args)
    assert ('      args: ["+1364-2001ext+v", "+1364-1995ext+vh", '
            '"--timescale", "1ns/1ps"]\n  - name: run') in text
    assert flow_writer.language_args("vlt", {}, None) == []
    assert flow_writer.language_args("vcs", {"v": "1364-2001"}, None) == []


def test_flow_picks_up_an_edited_scenario(tmp_path):
    """The PSS image is made on every run; the SV package is replaced only
    when it differs, so that the simulator is not rebuilt for nothing."""
    import yaml
    paths = flow_writer.PsscPaths("/rt/bc.sv", "/rt", "/pssvm", "/rt/l.so")
    flow = yaml.safe_load(flow_writer.flow("c", ["/b/tb.sv"], ["top"], paths, "/pu"))
    task = next(t for t in flow["package"]["tasks"] if t["name"] == "pss-api")
    assert task["uptodate"] is False

    # a stand-in pssc: the image is c_lift.pss, the API is its first line
    (tmp_path / "bin").mkdir()
    pssc = tmp_path / "bin/pssc"
    pssc.write_text('#!/bin/sh\nif [ $1 = build ]; then cat c_lift.pss > $3; '
                    'else head -1 $4 > $3; fi\n')
    pssc.chmod(0o755)
    model, image = tmp_path / "c_lift.pss", tmp_path / "build/c.zbc"
    api = tmp_path / "build/c_rt_pkg.sv"

    def run(text):
        model.write_text(text)
        body = task["run"].replace("${{ srcdir }}", str(tmp_path)).replace("${{ pss }}", "")
        subprocess.run(["bash", "-c", body], check=True, env={
            **os.environ, "PATH": f"{tmp_path}/bin:{os.environ['PATH']}"})
        assert image.read_text() == text
        assert sorted(p.name for p in api.parent.iterdir()) == ["c.zbc", "c_rt_pkg.sv"]

    run("api 1\nbody 1\n")
    os.utime(api, (1, 1))
    run("api 1\nbody 2\n")
    assert api.stat().st_mtime == 1
    run("api 2\nbody 2\n")
    assert api.read_text() == "api 2\n" and api.stat().st_mtime != 1


@pytest.mark.parametrize("sim,lines", [
    ("vlt", ['      - "verilator+seed+${{ seed }}"']),
    ("vcs", ['      - "ntb_random_seed=${{ seed }}"']),
    ("xzm", ['      - "seed=${{ seed }}"']),
    ("mti", ["      args:", '      - "-sv_seed"', '      - "${{ seed }}"']),
    ("xcm", ["      args:", '      - "-svseed"', '      - "${{ seed }}"']),
    ("ivl", ['      - "psslift.root=${{ root }}"'])])
def test_flow_seeds_the_simulator(sim, lines):
    paths = flow_writer.PsscPaths("/rt/bc.sv", "/rt", "/pssvm", "/rt/l.so")
    text = flow_writer.flow("c", ["/b/tb.sv"], ["top"], paths, "/pu", sim=sim)
    assert text.splitlines()[-len(lines):] == lines

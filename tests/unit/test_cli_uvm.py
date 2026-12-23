"""``psslift uvm`` end to end on Bench A: every design §7 output is written
into ``--out``, and ``--strict`` turns rows to answer into exit status 1."""
import json
import subprocess
from pathlib import Path

import pytest

from psslift import cli
from psslift.lift import flow_writer

ROOT = Path(__file__).resolve().parents[2]
BENCH_A = ROOT / "tests" / "fixtures" / "bench_a" / "bench_a.sv"
GOLDEN = ROOT / "tests" / "golden"
COMP = "bus_agent_c"
OUTPUTS = [f"{COMP}_lift.pss", f"{COMP}_lift_glue_pkg.sv",
           f"{COMP}_lift_test.svh", f"{COMP}_lift_test_pkg.sv",
           "lift-report.json", "lift-report.md", "psslift.toml.suggested"]


def _has_pssc() -> bool:
    try:
        flow_writer.pssc_paths()
    except (OSError, subprocess.CalledProcessError):
        return False
    return True


def _body(p: Path) -> str:
    """*p* without its first (header) line."""
    return p.read_text().split("\n", 1)[1]


@pytest.fixture(scope="module")
def lifted(tmp_path_factory):
    out = tmp_path_factory.mktemp("lifted")
    rc = cli.main(["uvm", str(BENCH_A), "--comp", COMP, "-o", str(out),
                   "--config", str(out / "none.toml"),
                   "--top", "bench_a_top",
                   "--export", f"{COMP}::write_seq_a"])
    return rc, out


def test_writes_every_output(lifted):
    rc, out = lifted
    assert rc == 0
    for name in OUTPUTS:
        assert (out / name).is_file(), name


def test_glue_matches_the_golden(lifted):
    _, out = lifted
    assert _body(out / f"{COMP}_lift_glue_pkg.sv") == \
        _body(GOLDEN / "sv" / "bench_a_glue.sv")


def test_report_names_every_sequence(lifted):
    _, out = lifted
    rep = json.loads((out / "lift-report.json").read_text())
    names = {c["cls"] for c in rep["classes"]}
    assert "bench_a::write_seq" in names


@pytest.mark.skipif(not _has_pssc(), reason="pssc is not installed")
def test_flow_names_the_bench_and_top(lifted):
    _, out = lifted
    flow = (out / "flow.yaml").read_text()
    assert f"base: {BENCH_A.parent}" in flow
    assert "top: [bench_a_top]" in flow
    assert f'value: "{COMP}::write_seq_a"' in flow


def test_strict_fails_on_rows_to_answer(tmp_path, capsys):
    rc = cli.main(["uvm", str(BENCH_A), "--comp", COMP, "-o", str(tmp_path),
                   "--config", str(tmp_path / "none.toml"), "--top", "t",
                   "--strict"])
    assert rc == cli.FAILED
    assert "--strict" in capsys.readouterr().err
    assert (tmp_path / f"{COMP}_lift.pss").is_file()


def test_a_bench_that_does_not_elaborate_writes_only_the_report(tmp_path):
    rc = cli.main(["uvm", str(tmp_path / "missing.sv"), "-o", str(tmp_path / "o"),
                   "--config", str(tmp_path / "none.toml")])
    assert rc == cli.FAILED
    assert sorted(p.name for p in (tmp_path / "o").iterdir()) == \
        ["lift-report.json", "lift-report.md", "psslift.toml.suggested"]


UNDECLARED = """`include "uvm_macros.svh"
package s; import uvm_pkg::*;
  class seq extends uvm_sequence; `uvm_object_utils(seq)
    rand bit [7:0] a, b;
    constraint k { a < F_ED; }
    constraint ok { b < 4; }
    function new(string name = "seq"); super.new(name); endfunction
    task body(); #1; endtask
  endclass
endpackage
module top; endmodule
"""


def test_keep_going_lifts_past_an_error_and_reports_it(tmp_path, capsys):
    src = tmp_path / "b.sv"
    src.write_text(UNDECLARED)
    out = tmp_path / "o"
    assert cli.main(["uvm", str(src), "-o", str(out)]) != 0
    assert "--keep-going" in capsys.readouterr().err
    assert not (out / "lift_c_lift.pss").exists()

    assert cli.main(["uvm", str(src), "--keep-going", "-o", str(out)]) == 0
    rows = json.loads((out / "lift-report.json").read_text())["rows"]
    assert [r["severity"] for r in rows if "'F_ED'" in r["reason"]] == ["warning"]
    # The block with the error is not lifted as if it were sound.
    assert any(r["category"] == "constraint" and r["severity"] == "error"
               for r in rows)
    pss = (out / "lift_c_lift.pss").read_text()
    assert "b < 4;" in pss and "\n            a < " not in pss


def test_a_bad_config_fails(tmp_path, capsys):
    bad = tmp_path / "psslift.toml"
    bad.write_text("colour = 1\n")
    rc = cli.main(["uvm", str(BENCH_A), "-o", str(tmp_path / "o"),
                   "--config", str(bad)])
    assert rc == cli.FAILED
    assert "unknown key" in capsys.readouterr().err


BENCH_A_TB = BENCH_A.parent / "bench_a_tb.sv"


def _lift_env(out, *opts):
    with pytest.MonkeyPatch.context() as mp:   # report paths as the golden's
        mp.chdir(BENCH_A.parent)
        rc = cli.main(["uvm", str(BENCH_A), str(BENCH_A_TB), "--env",
                       "bench_a_env", "-o", str(out), "--config",
                       str(out / "none.toml"), "--top", "bench_a_top",
                       "--export", "bench_a_tb::vseq_mix", *opts])
    return rc, out


@pytest.fixture(scope="module")
def lifted_env(tmp_path_factory):
    return _lift_env(tmp_path_factory.mktemp("lifted_env"))


@pytest.fixture(scope="module")
def lifted_activities(tmp_path_factory):
    return _lift_env(tmp_path_factory.mktemp("lifted_act"), "--activities")


def test_env_writes_the_component_tree(lifted_env):
    rc, out = lifted_env
    assert rc == 0
    assert _body(out / "bench_a_env_c_lift.pss") == \
        _body(GOLDEN / "pss" / "bench_a_env.pss")


def test_env_glue_finds_the_sequencer_under_the_agent(lifted_env):
    _, out = lifted_env
    glue = (out / "bench_a_env_c_lift_glue_pkg.sv").read_text()
    assert "pss_uvm_handle #(bench_a::bus_sequencer)::get(psslift_seqr(" \
        "component_h, \"seqr\", \"write_seq\"));" in glue


def test_env_glue_starts_a_vseq_on_the_virtual_sequencer(lifted_env):
    _, out = lifted_env
    glue = (out / "bench_a_env_c_lift_glue_pkg.sv").read_text()
    for vseq in ("vseq_mix", "vseq_fallback"):
        assert "pss_uvm_handle #(bench_a_tb::bench_a_vseqr)::get(" \
            f"psslift_seqr(component_h, \"vseqr\", \"{vseq}\"));" in glue


def test_activities_option_lifts_a_vseq_to_an_activity(lifted_activities):
    rc, out = lifted_activities
    assert rc == 0
    assert _body(out / "bench_a_env_c_lift.pss") == \
        _body(GOLDEN / "pss" / "bench_a_env_activities.pss")
    glue = (out / "bench_a_env_c_lift_glue_pkg.sv").read_text()
    assert "psslift_vseq_mix" not in glue    # compound: no glue task
    assert "psslift_vseq_fallback" in glue   # refused: still a leaf


def test_activities_in_the_config_file_is_the_option(tmp_path):
    (tmp_path / "none.toml").write_text("activities = true\n")
    rc, out = _lift_env(tmp_path)
    assert rc == 0
    assert _body(out / "bench_a_env_c_lift.pss") == \
        _body(GOLDEN / "pss" / "bench_a_env_activities.pss")


def test_env_report_locates_the_refused_body_node(lifted_activities):
    _, out = lifted_activities
    rep = json.loads((out / "lift-report.json").read_text())
    (row,) = [r for r in rep["rows"] if r["cls"] == "bench_a_tb::vseq_fallback"
              and r["severity"] == "warning"]
    assert row["category"] == "body"
    assert row["loc"]["line"] == 113 and "delay" in row["reason"]


@pytest.mark.skipif(not _has_pssc(), reason="pssc is not installed")
def test_env_export_of_a_sequence_class_names_its_action(lifted_env):
    _, out = lifted_env
    assert 'value: "bench_a_env_c::vseq_mix_a"' in \
        (out / "flow.yaml").read_text()


def test_env_unknown_class_fails(tmp_path, capsys):
    rc = cli.main(["uvm", str(BENCH_A), "--env", "no_such_env",
                   "-o", str(tmp_path), "--config", str(tmp_path / "none.toml")])
    assert rc == cli.FAILED
    assert "no_such_env" in capsys.readouterr().err


def _pss_uvm_tree(root: Path) -> Path:
    pss = root / "src" / "pss" / "pss_uvm_pkg.pss"
    pss.parent.mkdir(parents=True)
    pss.write_text("")
    return root


def test_pss_uvm_is_the_option_then_the_variable_then_packages(
        tmp_path, monkeypatch):
    monkeypatch.delenv("PSS_UVM", raising=False)
    opt, var = (_pss_uvm_tree(tmp_path / n) for n in ("opt", "var"))
    ivpm = _pss_uvm_tree(tmp_path / "proj" / "packages" / "pss-uvm-pkg")
    below = tmp_path / "proj" / "sim" / "a"
    below.mkdir(parents=True)
    find = flow_writer.pss_uvm_dir
    assert find(cwd=str(below)) == str(ivpm)
    monkeypatch.setenv("PSS_UVM", str(var))
    assert find(cwd=str(below)) == str(var)
    assert find("../../../opt", cwd=str(below)) == str(opt)


def test_a_wrong_pss_uvm_writes_no_flow(tmp_path, capsys):
    rc = cli.main(["uvm", str(BENCH_A), "-o", str(tmp_path / "o"),
                   "--config", str(tmp_path / "none.toml"), "--top", "t",
                   "--pss-uvm", str(tmp_path)])
    assert rc == 0
    err = capsys.readouterr().err
    assert "no flow.yaml: --pss-uvm names" in err
    assert not (tmp_path / "o" / "flow.yaml").exists()


def test_py_engine_with_env_warns(tmp_path, capsys):
    """pyvm cannot look UVM components up while the model is created."""
    argv = ["uvm", str(BENCH_A), str(BENCH_A.with_name("bench_a_tb.sv")),
            "--config", str(tmp_path / "none.toml"), "--env", "bench_a_env",
            "-o", str(tmp_path)]
    for engine, warned in (("py", True), ("c", False)):
        assert cli.main(argv + ["--engine", engine]) == 0
        assert ("--engine py cannot run" in capsys.readouterr().err) is warned


def test_language_options_reach_the_build(tmp_path, capsys):
    """The filelist's keyword version goes to Verilator; for another
    simulator psslift says that it does not pass it on."""
    fl = tmp_path / "b.f"
    fl.write_text(f"+1364-2001ext+v\n--timescale 1ns/10ps\n{BENCH_A}\n")
    argv = ["uvm", "-f", str(fl), "--config", str(tmp_path / "none.toml"),
            "--top", "t"]
    for sim, passed in (("vlt", True), ("vcs", False)):
        out = tmp_path / sim
        assert cli.main(argv + ["--sim", sim, "-o", str(out)]) == 0
        assert ("does not pass on" in capsys.readouterr().err) is not passed
        assert ('args: ["+1364-2001ext+v", "--timescale", "1ns/10ps"]'
                in (out / "flow.yaml").read_text()) is passed


def test_build_args_reach_the_build(tmp_path):
    """--build-arg options follow the filelist's, in order, for any simulator."""
    fl = tmp_path / "b.f"
    fl.write_text(f"+1364-2001ext+v\n{BENCH_A}\n")
    argv = ["uvm", "-f", str(fl), "--config", str(tmp_path / "none.toml"),
            "--top", "t", "--build-arg=--no-assert-case",
            '--build-arg=-DN="x"']
    for sim, first in (("vlt", '"+1364-2001ext+v", '), ("vcs", "")):
        out = tmp_path / sim
        assert cli.main(argv + ["--sim", sim, "-o", str(out)]) == 0
        assert (f'args: [{first}"--no-assert-case", "-DN=\\"x\\""]'
                in (out / "flow.yaml").read_text())

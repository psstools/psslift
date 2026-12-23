"""psslift.frontend: filelists, options, compilation, elaboration rows
(plan P1a)."""
import os
import pathlib

import pytest

from psslift import frontend
from psslift.frontend import load, read_inputs
from psslift.loc import Loc


def _w(path: pathlib.Path, text: str) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.fixture
def bench(tmp_path):
    """A package whose parameter needs an include dir and two defines."""
    _w(tmp_path / "inc" / "defs.svh", "`define W 8\n")
    _w(tmp_path / "rtl" / "a.sv",
       '`include "defs.svh"\n'
       "package p;\n"
       "  localparam int X = `W + `VAL;\n"
       "  localparam string S = `STR;\n"
       "endpackage\n")
    return tmp_path


def _param(fe, name):
    return fe.compilation.getPackage("p").find(name).value


def test_nested_filelists_cwd_relative(bench):
    _w(bench / "rtl" / "a.f", "+incdir+inc  // comment\nrtl/a.sv\n")
    _w(bench / "top.f", "# top\n-f rtl/a.f\n+define+VAL=3+STR=\"s\"\n")
    fe = load(["-f", "top.f"], uvm=None, cwd=bench)
    assert fe.diags == []
    assert fe.inputs.files == [str(bench / "rtl" / "a.sv")]
    assert fe.inputs.incdirs == [str(bench / "inc")]
    assert str(_param(fe, "X")) == "11"


def test_dash_F_is_relative_to_the_filelist(bench):
    _w(bench / "rtl" / "a.f", "+incdir+../inc\na.sv\n")
    fe = load(["-F", "rtl/a.f", "-D", "VAL=1", '-DSTR="x"'], uvm=None, cwd=bench)
    assert fe.diags == []
    assert str(_param(fe, "X")) == "9"


def test_define_value_with_spaces(bench):
    fe = load(["+incdir+inc", "rtl/a.sv", "+define+VAL=0",
               '-D', 'STR="a b"'], uvm=None, cwd=bench)
    assert fe.ok, [str(r) for r in fe.diags]
    assert str(_param(fe, "S")) == '"a b"'


def test_env_vars_expand(bench, monkeypatch):
    monkeypatch.setenv("BENCH", str(bench))
    inputs = read_inputs(["$BENCH/rtl/a.sv", "+incdir+${BENCH}/inc"], cwd="/")
    assert inputs.files == [str(bench / "rtl" / "a.sv")]
    assert inputs.incdirs == [str(bench / "inc")]
    assert inputs.rows == []


def test_missing_file_is_located_at_its_filelist_line(bench):
    f = _w(bench / "top.f", "+incdir+inc\n\n  rtl/gone.sv\n")
    fe = load(["-f", "top.f"], uvm=None, cwd=bench)
    (row,) = fe.diags
    assert row.category == "elaboration" and row.severity == "error"
    assert row.reason == "source file not found: rtl/gone.sv"
    assert row.loc == Loc(str(f), 3, 3)
    assert not fe.ok


def test_missing_filelist_and_incdir(bench):
    rows = read_inputs(["-f", "nope.f", "+incdir+nodir", "+foo"], cwd=bench).rows
    assert [(r.severity, r.reason.split(":")[0]) for r in rows] == [
        ("error", "filelist not found"),
        ("warning", "include directory not found"),
        ("warning", "option ignored"),
    ]


def test_filelist_cycle_is_reported(bench):
    _w(bench / "loop.f", "-f loop.f\n")
    rows = read_inputs(["-f", "loop.f"], cwd=bench).rows
    assert len(rows) == 1 and "nested deeper" in rows[0].reason


def test_compile_error_becomes_row_at_macro_call_site(tmp_path):
    src = _w(tmp_path / "bad.sv",
             "`define SET(x) x = 1\n"
             "module m; initial begin `SET(zz); end endmodule\n")
    fe = load([str(src)], uvm=None)
    (row,) = fe.diags
    assert row.category == "elaboration"
    assert "zz" in row.reason
    assert row.loc.file == str(src) and row.loc.line == 2
    assert row.loc.macro == "SET"


def test_no_sources():
    fe = load([], uvm=None)
    assert fe.compilation is None
    assert [r.reason for r in fe.diags] == ["no source files"]


def test_uvm_path_missing_package(tmp_path):
    src = _w(tmp_path / "m.sv", "module m; endmodule\n")
    fe = load([str(src), "--uvm", str(tmp_path)])
    assert any("uvm_pkg.sv" in r.reason for r in fe.diags)


@pytest.mark.uvm
@pytest.mark.skipif(not frontend.REPO_UVM.is_dir(), reason="packages/uvm/src absent")
def test_default_uvm_compiles_a_sequence(tmp_path):
    src = _w(tmp_path / "seq.sv",
             "`include \"uvm_macros.svh\"\n"
             "package s; import uvm_pkg::*;\n"
             "  class item extends uvm_sequence_item; `uvm_object_utils(item)\n"
             "    function new(string name = \"item\"); super.new(name); endfunction\n"
             "  endclass\n"
             "  class seq extends uvm_sequence #(item); `uvm_object_utils(seq)\n"
             "    function new(string name = \"seq\"); super.new(name); endfunction\n"
             "  endclass\n"
             "endpackage\n")
    fe = load([str(src)])
    assert fe.ok, [str(r) for r in fe.diags]
    assert fe.inputs.uvm == os.path.normpath(str(frontend.REPO_UVM))
    assert fe.inputs.files[0:1] == [str(src)]       # UVM is not a user file
    assert fe.compilation.getPackage("s").find("seq") is not None


# -- what simulators accept and slang does not by default (pss-uvm-pkg plan Q0)

def test_keyword_version_by_extension(tmp_path):
    """``+1364-2001ext+v``: `int` is an identifier in .v files only."""
    _w(tmp_path / "old.v", "module old(input int, output o); assign o = int; endmodule\n")
    _w(tmp_path / "old2.v", "module old2; reg logic; endmodule\n")
    _w(tmp_path / "new.sv", "module new_m; int i; logic l; endmodule\n")
    _w(tmp_path / "b.f", "+1364-2001ext+v\nnew.sv\nold.v\nold2.v\nnew.sv\n")
    fe = load(["-f", "b.f", "old.v"], uvm=None, cwd=tmp_path)
    assert not [r for r in fe.diags if "redefinition" not in r.reason
                and "duplicate" not in r.reason], [str(r) for r in fe.diags]
    # The bracketing is not part of what the bench names.
    assert [os.path.basename(f) for f in fe.inputs.files] == [
        "new.sv", "old.v", "old2.v", "new.sv", "old.v"]
    assert fe.inputs.keywords == {"v": "1364-2001"}


def test_without_the_extension_option_sv_keywords_apply(tmp_path):
    src = _w(tmp_path / "old.v", "module old(input int); endmodule\n")
    assert not load([str(src)], uvm=None).ok


def test_unknown_keyword_version_is_ignored_with_a_row():
    rows = read_inputs(["+1492-2001ext+v"]).rows
    assert [(r.severity, r.reason) for r in rows] == [
        ("warning", "option ignored: +1492-2001ext+v")]


def test_mixed_timescales_are_accepted(tmp_path):
    a = _w(tmp_path / "a.sv", "module a; endmodule\n")
    b = _w(tmp_path / "b.sv", "`timescale 1ns/1ns\nmodule b; endmodule\n")
    fe = load([str(a), str(b)], uvm=None)
    assert fe.ok, [str(r) for r in fe.diags]


@pytest.mark.parametrize("opt", ["--timescale 1ps/1ps", "--timescale=1ps/1ps",
                                 "-timescale=1ps/1ps"])
def test_timescale_option(tmp_path, opt):
    _w(tmp_path / "a.sv", "module a; endmodule\n")
    _w(tmp_path / "b.f", opt + "\na.sv\n")
    fe = load(["-f", "b.f"], uvm=None, cwd=tmp_path)
    assert fe.diags == []
    assert fe.inputs.timescale == "1ps/1ps"


def test_bad_timescale_is_a_row(tmp_path):
    _w(tmp_path / "a.sv", "module a; endmodule\n")
    _w(tmp_path / "b.f", "--timescale soon\na.sv\n")
    (row,) = load(["-f", "b.f"], uvm=None, cwd=tmp_path).diags
    assert "soon" in row.reason and row.loc.line == 1


def test_use_before_declaration(tmp_path):
    """Of a value; slang always refuses a type used before its typedef."""
    src = _w(tmp_path / "a.sv",
             "module a; initial q = 1; logic q; endmodule\n")
    fe = load([str(src)], uvm=None)
    assert fe.ok, [str(r) for r in fe.diags]


def test_keep_going_turns_semantic_errors_into_warnings(tmp_path):
    src = _w(tmp_path / "a.sv", "module a; initial zz = 1; endmodule\n")
    assert not load([str(src)], uvm=None).ok
    fe = load([str(src)], uvm=None, keep_going=True)
    assert fe.ok
    (row,) = fe.diags
    assert row.severity == "warning" and "zz" in row.reason
    assert row.loc.line == 1


def test_keep_going_does_not_accept_syntax_errors_or_missing_files(tmp_path):
    src = _w(tmp_path / "a.sv", "module a; initial = ; endmodule\n")
    assert not load([str(src)], uvm=None, keep_going=True).ok
    ok = _w(tmp_path / "b.sv", "module b; endmodule\n")
    assert not load([str(ok), "gone.sv"], uvm=None, cwd=tmp_path, keep_going=True).ok

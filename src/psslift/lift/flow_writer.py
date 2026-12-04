"""The run flow for a lifted bench (design §7, §13 step 2; plan P1c).

``flow`` writes a dv-flow ``flow.yaml`` that repeats the WB DMA bench's
command sequence (pssc ``examples/fw_wb_dma_uvm``) for the lifted model:

1. ``pss-api``: ``pssc build --image`` of ``<comp>_lift.pss`` with every
   action exported, then ``pssc sv-api`` for its typed SV package, both into
   ``build/`` beside the flow; ``-D pss=...`` adds PSS files (a scenario
   written against the lifted actions).
2. The SV runtime (by default pyvm, pssc's Python VM, over pyhdl-if; or
   pssc's C engine over DPI-C, so no Python in the simulator), the sv-api
   package, the user's bench, ``psslift_pkg``, the
   glue and ``<comp>_lift_test_pkg``, compiled into one image by the chosen
   simulator (Verilator by default) with UVM.
3. ``run``: ``+UVM_TESTNAME=`` (``-D test=...``, default
   ``<comp>_lift_test``), ``+pssvm.img=`` the image, ``+psslift.export=``
   the action to run (``-D export=...``), ``+psslift.count=`` and
   ``+pssvm.seed=`` and ``+psslift.root=`` (``-D count=``, ``-D seed=``,
   ``-D root=``).

Runtime paths come from ``pssc sv-pssvm-path`` (``pssc_paths``) when psslift
runs, so the flow names the pssc it was lifted with.
"""
from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from typing import List, Sequence, Tuple


@dataclass(frozen=True)
class PsscPaths:
    """Where the SV runtime of a ``pssc build --image`` image lives."""
    rt_bc: str         #: zsp_rt_bc_pkg.sv, the engine's variant
    rt_bc_incdir: str  #: its include directory
    pssvm_dir: str     #: pssvm_pkg.sv, pssvm_uvm_pkg.sv, pssc_reg_pkg.sv
    lib: str           #: the engine's DPI library (libpyhdl_if.so for py)
    engine: str = "c"  #: ``py`` (pyvm over pyhdl-if) or ``c`` (C engine)
    hdl_if_dpi: str = ""  #: py: pyhdl-if's share/dpi (pyhdl_if.sv)
    pythonpath: str = ""  #: py: the PYTHONPATH the simulation needs

ENGINES = ("py", "c")


def pssc_paths(python: str = sys.executable, engine: str = "py") -> PsscPaths:
    """Ask the installed pssc (``pssc sv-pssvm-path``) for the runtime of
    *engine*; for ``py`` also ask pyhdl-if (``python -m hdl_if``)."""
    def ask(mod: str, *opt: str) -> str:
        return subprocess.run([python, "-m", mod, *opt],
                              check=True, capture_output=True,
                              text=True).stdout.strip()
    rt, inc, sv = (ask("pssc", "sv-pssvm-path", "--rt-bc", engine),
                   ask("pssc", "sv-pssvm-path", "--rt-bc-incdir"),
                   ask("pssc", "sv-pssvm-path"))
    if engine == "c":
        return PsscPaths(rt, inc, sv, ask("pssc", "sv-pssvm-path", "--lib"))
    return PsscPaths(rt, inc, sv, ask("hdl_if", "libs").splitlines()[0],
                     "py", os.path.join(ask("hdl_if", "share"), "dpi"),
                     ask("pssc", "sv-pssvm-path", "--py"))


def _runs(files: Sequence[str]) -> List[Tuple[str, List[str]]]:
    """*files* as (directory, names) runs, keeping compile order."""
    runs: List[Tuple[str, List[str]]] = []
    for f in files:
        d, n = os.path.split(f)
        if runs and runs[-1][0] == d:
            runs[-1][1].append(n)
        else:
            runs.append((d, [n]))
    return runs


def _list(items: Sequence[str]) -> str:
    return "[" + ", ".join(items) + "]"


def _py_rt(paths: PsscPaths) -> List[str]:
    """pyhdl-if's SV package and the PYTHONPATH pyvm needs (py engine)."""
    if paths.engine != "py":
        return []
    return ["  - name: pyhdl-if",
            "    uses: std.FileSet",
            "    with:",
            "      type: systemVerilogSource",
            f"      base: {paths.hdl_if_dpi}",
            "      include: [pyhdl_if.sv]",
            f"      incdirs: [{paths.hdl_if_dpi}]",
            "  - name: py-env",
            "    desc: pssc's Python VM and its shim on PYTHONPATH",
            "    uses: std.SetEnv",
            "    with:",
            "      prepend_path:",
            f"        PYTHONPATH: \"{paths.pythonpath}\""]


def flow(comp: str, bench: Sequence[str], top: Sequence[str],
         paths: PsscPaths, share_sv: str, incdirs: Sequence[str] = (),
         defines: Sequence[str] = (), export: str = "",
         sim: str = "vlt", header: Tuple[str, ...] = ()) -> str:
    """``flow.yaml`` for the outputs of a lift of *comp*, in the directory
    that holds them. *bench* is the user's source files in compile order,
    *top* the bench's top modules, *share_sv* the directory of
    ``psslift_pkg.sv``."""
    zbc, api = f"build/{comp}.zbc", f"build/{comp}_rt_pkg.sv"
    rt_dir, rt_name = os.path.split(paths.rt_bc)
    out = [f"# {h}" for h in header]
    out += ["# yaml-language-server: $schema=https://dv-flow.github.io/flow.dv.schema.json",
            "package:",
            f"  name: {comp}_lift",
            "  with:",
            "    export:",
            "      type: str",
            f"      value: \"{export}\"",
            "      desc: The lifted action to run (+psslift.export=)",
            "    count:",
            "      type: int",
            "      value: 1",
            "      desc: How many times to run it (+psslift.count=)",
            "    seed:",
            "      type: int",
            "      value: 0",
            "      desc: The PSS VM's seed (+pssvm.seed=)",
            "    root:",
            "      type: str",
            "      value: \"\"",
            "      desc: Run under this env instance, not the lifted one (+psslift.root=)",
            "    test:",
            "      type: str",
            f"      value: \"{comp}_lift_test\"",
            "      desc: The UVM test (+UVM_TESTNAME=); a bench test runs natively",
            "    pss:",
            "      type: str",
            "      value: \"\"",
            "      desc: More PSS files to compile with the lifted model, space-separated"
            " (absolute, or relative to this directory), such as a scenario",
            "  imports:",
            f"  - hdlsim.{sim}",
            "  tasks:",
            "  - name: pss-api",
            "    desc: The PSS image and its typed SV API (pssc build, pssc sv-api)",
            "    shell: bash",
            "    run: |",
            "      set -e",
            "      cd ${{ srcdir }} && mkdir -p build",
            f"      pssc build --image {zbc} --root {comp} --api "
            f"--export-action '*' {comp}_lift.pss ${{{{ pss }}}}",
            f"      pssc sv-api -o {api} {zbc}",
            "  - name: uvm",
            f"    uses: hdlsim.{sim}.SimLibUVM",
            *_py_rt(paths),
            "  - name: pss-rt",
            "    desc: " + ("pssc's SV runtime, pyvm over pyhdl-if"
                           if paths.engine == "py" else
                           "pssc's SV runtime, the C engine over DPI-C"),
            "    uses: std.FileSet",
            "    with:",
            "      type: systemVerilogSource",
            f"      base: {rt_dir}",
            f"      include: [{rt_name}]",
            f"      incdirs: [{paths.rt_bc_incdir}]",
            "  - name: pssvm",
            "    uses: std.FileSet",
            "    with:",
            "      type: systemVerilogSource",
            f"      base: {paths.pssvm_dir}",
            "      include: [pssc_reg_pkg.sv, pssvm_pkg.sv, pssvm_uvm_pkg.sv]",
            "  - name: pss-sv",
            "    uses: std.FileSet",
            "    needs: [pss-api]",
            "    with:",
            "      type: systemVerilogSource",
            "      base: build",
            f"      include: [{os.path.basename(api)}]"]
    bench_tasks = []
    for k, (d, names) in enumerate(_runs(bench)):
        name = f"bench-{k}"
        bench_tasks.append(name)
        out += [f"  - name: {name}",
                "    uses: std.FileSet",
                "    with:",
                "      type: systemVerilogSource",
                f"      base: {d}",
                f"      include: {_list(names)}"]
        if k == 0 and incdirs:
            out.append(f"      incdirs: {_list(incdirs)}")
        if k == 0 and defines:
            out.append(f"      defines: {_list(defines)}")
    out += ["  - name: psslift-sv",
            "    uses: std.FileSet",
            "    with:",
            "      type: systemVerilogSource",
            f"      base: {share_sv}",
            "      include: [psslift_pkg.sv]",
            "  - name: glue",
            "    uses: std.FileSet",
            "    with:",
            "      type: systemVerilogSource",
            "      base: .",
            f"      include: [{comp}_lift_glue_pkg.sv, {comp}_lift_test_pkg.sv]",
            "      incdirs: [.]",
            "  - name: build",
            f"    uses: hdlsim.{sim}.SimImage",
            "    needs: " + _list(["uvm", *(["pyhdl-if"] if paths.engine == "py"
                                           else []), "pss-rt", "pssvm", "pss-sv",
                                  *bench_tasks, "psslift-sv", "glue"]),
            "    with:",
            f"      top: {_list(top)}",
            f"      dpilibs: [{paths.lib}]",
            "  - name: run",
            f"    uses: hdlsim.{sim}.SimRun",
            "    needs: " + _list(["build", *(["py-env"] if paths.engine
                                             == "py" else [])]),
            "    with:",
            "      plusargs:",
            "      - \"UVM_TESTNAME=${{ test }}\"",
            f"      - \"pssvm.img=${{{{ srcdir }}}}/{zbc}\"",
            "      - \"psslift.export=${{ export }}\"",
            "      - \"psslift.count=${{ count }}\"",
            "      - \"pssvm.seed=${{ seed }}\"",
            "      - \"psslift.root=${{ root }}\"",
            ""]
    return "\n".join(out)

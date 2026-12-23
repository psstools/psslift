"""The run flow for a lifted bench (design §7, §13 step 2; plan P1c).

``flow`` writes a dv-flow ``flow.yaml`` that repeats the WB DMA bench's
command sequence (pssc ``examples/fw_wb_dma_uvm``) for the lifted model:

1. ``pss-api``: ``pssc build --image`` of ``<comp>_lift.pss`` with every
   action exported, then ``pssc sv-api`` for its typed SV package, both into
   ``build/`` beside the flow. pss-uvm-pkg's PSS package is compiled with
   the model, so a scenario can import it; ``-D pss=...`` adds PSS files (a scenario
   written against the lifted actions). It runs every time, so an edited
   PSS file takes effect, and replaces the SV package only if it differs.
2. The SV runtime (by default pssc's C engine over DPI-C, so no Python in the
   simulator; or pyvm, pssc's Python VM, over pyhdl-if), pss-uvm-pkg, the
   sv-api package, the user's bench, the
   glue and ``<comp>_lift_test_pkg``, compiled into one image by the chosen
   simulator (Verilator by default) with UVM.
3. ``run``: ``+UVM_TESTNAME=`` (``-D test=...``, default
   ``<comp>_lift_test``), ``+pssvm.img=`` the image, ``+psslift.export=``
   the action to run (``-D export=...``), ``+psslift.count=`` and
   ``+pssvm.seed=`` and ``+psslift.root=`` (``-D count=``, ``-D seed=``,
   ``-D root=``). ``seed`` also seeds the simulator (``_sim_seed``).

Runtime paths come from ``pssc sv-pssvm-path`` (``pssc_paths``) when psslift
runs, so the flow names the pssc it was lifted with. pss-uvm-pkg is a source
tree, found by ``pss_uvm_dir``.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from typing import List, Mapping, Optional, Sequence, Tuple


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


ENGINES = ("c", "py")

#: The environment variable that names the pss-uvm-pkg source tree.
PSS_UVM_ENV = "PSS_UVM"
_PSS_UVM_PSS = os.path.join("src", "pss", "pss_uvm_pkg.pss")


def pssc_paths(python: str = sys.executable, engine: str = "c") -> PsscPaths:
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


def pss_uvm_dir(option: Optional[str] = None,
                cwd: Optional[str] = None) -> str:
    """The pss-uvm-pkg source tree: *option* (``--pss-uvm``), else
    ``$PSS_UVM``, else ``packages/pss-uvm-pkg`` (where ivpm puts it) in *cwd*
    or a directory above it, else in the checkout psslift runs from.
    ``FileNotFoundError`` says what to set when there is none."""
    base = os.path.abspath(cwd or os.getcwd())
    for given, what in ((option, "--pss-uvm"),
                        (os.environ.get(PSS_UVM_ENV), f"${PSS_UVM_ENV}")):
        if given:
            d = os.path.normpath(os.path.join(base, given))
            if not os.path.isfile(os.path.join(d, _PSS_UVM_PSS)):
                raise FileNotFoundError(
                    f"{what} names {d}, which has no {_PSS_UVM_PSS}")
            return d
    dirs = [base]
    while os.path.dirname(dirs[-1]) != dirs[-1]:
        dirs.append(os.path.dirname(dirs[-1]))
    dirs.append(os.path.normpath(os.path.join(
        os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))
    for d in dirs:
        d = os.path.join(d, "packages", "pss-uvm-pkg")
        if os.path.isfile(os.path.join(d, _PSS_UVM_PSS)):
            return d
    raise FileNotFoundError(
        f"pss-uvm-pkg not found: name its source tree with --pss-uvm or "
        f"${PSS_UVM_ENV}")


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


#: How each simulator takes the seed of its own randomization: the ``SimRun``
#: parameter and its values.
_SEED = {"vlt": ("plusargs", ("verilator+seed+${{ seed }}",)),
         "vcs": ("plusargs", ("ntb_random_seed=${{ seed }}",)),
         "xzm": ("plusargs", ("seed=${{ seed }}",)),
         "mti": ("args", ("-sv_seed", "${{ seed }}")),
         "xcm": ("args", ("-svseed", "${{ seed }}"))}


def _sim_seed(sim: str) -> List[str]:
    """The end of the ``run`` task: the simulator's own seed. A leaf action's
    sequence body makes choices the PSS VM never sees (``randcase``, an item's
    ``randomize``), so the VM's seed alone would repeat them in every run."""
    if sim not in _SEED:
        return []
    param, values = _SEED[sim]
    out = [] if param == "plusargs" else [f"      {param}:"]
    return out + [f"      - \"{v}\"" for v in values]


def language_args(sim: str, keywords: Mapping[str, str],
                  timescale: Optional[str]) -> List[str]:
    """The options of *sim* for the filelist's ``+1364-2001ext+v`` (*keywords*,
    extension -> version) and ``--timescale``: Verilator's, whose spelling
    the filelist uses. Empty for the others, which the caller reports."""
    if sim != "vlt":
        return []
    out = [f"+{version}ext+{ext}" for ext, version in keywords.items()]
    return out + (["--timescale", timescale] if timescale else [])


def flow(comp: str, bench: Sequence[str], top: Sequence[str],
         paths: PsscPaths, pss_uvm: str, incdirs: Sequence[str] = (),
         defines: Sequence[str] = (), export: str = "",
         sim: str = "vlt", header: Tuple[str, ...] = (),
         args: Sequence[str] = ()) -> str:
    """``flow.yaml`` for the outputs of a lift of *comp*, in the directory
    that holds them. *bench* is the user's source files in compile order,
    *top* the bench's top modules, *pss_uvm* the pss-uvm-pkg source tree
    (``pss_uvm_dir``), *args* more options for the simulator's build
    (``language_args``)."""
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
            "      value: 1",
            "      desc: The seed of the PSS VM (+pssvm.seed=)"
            + (" and of the simulator" if sim in _SEED else ""),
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
            # dfm sees no change of the .pss files themselves: always run
            "    uptodate: false",
            "    shell: bash",
            "    run: |",
            "      set -e",
            "      cd ${{ srcdir }} && mkdir -p build",
            f"      pssc build --image {zbc} --root {comp} --api "
            f"--export-action '*' {pss_uvm}/src/pss/pss_uvm_pkg.pss "
            f"{comp}_lift.pss ${{{{ pss }}}}",
            f"      pssc sv-api -o {api}.new {zbc}",
            # an unchanged API keeps its time, so the simulator is not rebuilt
            f"      if cmp -s {api}.new {api}; then rm {api}.new; "
            f"else mv {api}.new {api}; fi",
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
            "  - name: pss-uvm-pkg",
            "    desc: The UVM side of PSS, which the glue is built on",
            "    uses: std.FileSet",
            "    with:",
            "      type: systemVerilogSource",
            f"      base: {pss_uvm}/src/sv",
            "      include: [pss_uvm_pkg.sv, pss_uvm_pssvm_pkg.sv]",
            f"      incdirs: [{pss_uvm}/src/sv]",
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
    out += ["  - name: glue",
            "    uses: std.FileSet",
            "    with:",
            "      type: systemVerilogSource",
            "      base: .",
            f"      include: [{comp}_lift_glue_pkg.sv, {comp}_lift_test_pkg.sv]",
            "      incdirs: [.]",
            "  - name: build",
            f"    uses: hdlsim.{sim}.SimImage",
            "    needs: " + _list(["uvm", *(["pyhdl-if"] if paths.engine == "py"
                                           else []), "pss-rt", "pssvm",
                                  "pss-uvm-pkg", "pss-sv", *bench_tasks,
                                  "glue"]),
            "    with:",
            f"      top: {_list(top)}",
            f"      dpilibs: [{paths.lib}]",
            *(["      args: [" + ", ".join(map(json.dumps, args)) + "]"]
              if args else []),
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
            *_sim_seed(sim),
            ""]
    return "\n".join(out)

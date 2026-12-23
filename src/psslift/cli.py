"""The ``psslift`` command line.

Each subcommand is registered with its real flags so the docs and the doc
test can name them; a subcommand whose step has not landed says so and exits
with status 2.
"""
from __future__ import annotations

import argparse
import dataclasses
import os
import subprocess
import sys
from typing import List, Mapping, Optional, Sequence, Tuple

from .__version__ import version
from .report import Row

#: Exit status of a subcommand that is registered but not built yet.
NOT_IMPLEMENTED = 2
#: Exit status when the bench does not elaborate, the config is bad, or
#: ``--strict`` finds rows to answer.
FAILED = 1


def _add_env_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument("--env", metavar="CLASS",
                   help="the uvm_env (or test) class whose tree becomes the PSS root")
    p.add_argument("--root-inst", metavar="PATH", default="uvm_test_top.env",
                   help="the UVM instance path of --env (default: "
                        "uvm_test_top.env)")


def _add_bench_args(p: argparse.ArgumentParser) -> None:
    """The bench inputs shared by every subcommand that reads SV source."""
    p.add_argument("sources", nargs="*", metavar="FILE",
                   help="SystemVerilog source files")
    p.add_argument("-f", dest="filelists", action="append", default=[],
                   metavar="FILELIST",
                   help="read source files and options from FILELIST")
    p.add_argument("--uvm", metavar="PATH",
                   help="UVM library source tree (default: packages/uvm/src)")
    p.add_argument("--keep-going", action="store_true",
                   help="report errors in the SystemVerilog as warnings and "
                        "lift what remains, for code the simulator accepts "
                        "and slang does not; syntax errors still stop")
    p.add_argument("--config", metavar="TOML",
                   help="psslift.toml with names and choices (default: ./psslift.toml)")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="psslift",
        description="Lift a UVM testbench into PSS.")
    p.add_argument("--version", action="version", version=f"psslift {version}")
    sub = p.add_subparsers(dest="command", metavar="COMMAND")

    uvm = sub.add_parser("uvm", help="lift a UVM bench into PSS and SV glue")
    _add_bench_args(uvm)
    _add_env_arg(uvm)
    uvm.add_argument("-o", "--out", metavar="DIR", default="psslift-out",
                     help="output directory (default: psslift-out)")
    uvm.add_argument("--comp", metavar="NAME",
                     help="the PSS component holding the actions when there "
                          "is no --env; names every output (default: lift_c; "
                          "with --env, <env>_c)")
    uvm.add_argument("--top", metavar="MODULE", action="append", default=[],
                     help="a top module for flow.yaml (default: the bench's "
                          "top modules)")
    uvm.add_argument("--export", metavar="ACTION", default="",
                     help="the action flow.yaml runs, e.g. lift_c::wr_seq_a, or the "
                          "SV sequence class it lifts, e.g. pkg::wr_seq")
    uvm.add_argument("--test-base", metavar="CLASS", default="uvm_test",
                     help="the class the generated test extends (default: uvm_test)")
    uvm.add_argument("--test-import", metavar="PKG", action="append",
                     default=[],
                     help="a package the test package imports (the one "
                          "declaring --test-base)")
    uvm.add_argument("--test-before", metavar="STMT", action="append",
                     default=[],
                     help="an SV statement the generated test runs before the "
                          "PSS action, such as a call of a --test-base task "
                          "that waits for reset; repeat for several, in order")
    uvm.add_argument("--test-after", metavar="STMT", action="append",
                     default=[],
                     help="the same, after the PSS action")
    uvm.add_argument("--sim", metavar="SIM", default="vlt",
                     help="the dv-flow hdlsim simulator for flow.yaml (default: vlt)")
    uvm.add_argument("--build-arg", metavar="ARG", action="append",
                     default=[],
                     help="an option for the simulator's build, passed on in "
                          "flow.yaml; write --build-arg=--no-assert-case; "
                          "repeat for several")
    uvm.add_argument("--engine", choices=("c", "py"), default="c",
                     help="the PSS engine in the simulation: c (the C engine, "
                          "the default) or py (pyvm over pyhdl-if, which "
                          "cannot run a model lifted with --env)")
    uvm.add_argument("--pss-uvm", metavar="DIR",
                     help="the pss-uvm-pkg source tree flow.yaml compiles "
                          "(default: $PSS_UVM, else packages/pss-uvm-pkg here "
                          "or in a directory above)")
    uvm.add_argument("--activities", action="store_true",
                     help="lift a sequence that only starts other sequences "
                          "to a PSS activity of their actions (default: one "
                          "action that runs its body in SV); also "
                          "`activities = true` in psslift.toml")
    uvm.add_argument("--strict", action="store_true",
                     help="exit 1 when the report has a constraint or body "
                          "row to answer")

    obs = sub.add_parser("observe",
                         help="build the observer package and report on a run")
    _add_bench_args(obs)
    obs.add_argument("-o", "--out", metavar="DIR", default="psslift-observe",
                     help="output directory (default: psslift-observe)")

    exp = sub.add_parser("explore",
                         help="write an explore.pss over the lifted actions")
    _add_bench_args(exp)
    _add_env_arg(exp)
    exp.add_argument("-o", "--out", metavar="DIR", default="psslift-out",
                     help="output directory (default: psslift-out)")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return NOT_IMPLEMENTED
    if args.command == "uvm":
        return _uvm(args)
    print(f"psslift {args.command}: not implemented yet", file=sys.stderr)
    return NOT_IMPLEMENTED


def _bench_argv(args: argparse.Namespace) -> List[str]:
    argv = list(args.sources)
    for f in args.filelists:
        argv += ["-f", f]
    if args.uvm:
        argv += ["--uvm", args.uvm]
    return argv


def _write(out: str, name: str, text: str) -> None:
    with open(os.path.join(out, name), "w") as f:
        f.write(text)


def _export(name: str, classes: Mapping[str, str],
            homes: Mapping[str, str], comp: str) -> str:
    """--export *name* as a PSS action name: a lifted SV class
    (``pkg::seq``) becomes ``<its component>::<its action>``; anything else
    is kept as given."""
    action = classes.get(name)
    return name if action is None else f"{homes.get(name, comp)}::{action}"


def _uvm(args: argparse.Namespace) -> int:
    """``psslift uvm``: the PSS, glue, test, flow and report of a bench
    (design §7) in ``--out``."""
    from . import config
    from .frontend import load
    from .lift import (actions, components, flow_writer, pss_writer, report,
                       sv_writer)
    from .model.uvm.seqr import bind, resolve
    from .model.uvm.sequences import sequences
    from .model.uvm.tree import tree

    try:
        cfg = config.load(args.config or "psslift.toml")
    except config.ConfigError as e:
        print(f"psslift uvm: {e}", file=sys.stderr)
        return FAILED
    if args.activities:
        cfg = dataclasses.replace(cfg, activities=True)
    root = os.getcwd()
    fe = load(_bench_argv(args), keep_going=args.keep_going)
    out, comp = args.out, args.comp or "lift_c"
    if args.env and args.comp:
        print("psslift uvm: --comp is ignored with --env: the root "
              "component is named after the env", file=sys.stderr)
    os.makedirs(out, exist_ok=True)
    if not fe.ok:
        report.write(report.build((), actions.lift_actions(()),
                                  diags=fe.diags, cfg=cfg, root=root), out)
        print(f"psslift uvm: the bench does not elaborate; see "
              f"{os.path.join(out, 'lift-report.md')}. If the simulator "
              f"accepts it, try --keep-going", file=sys.stderr)
        return FAILED

    read = sequences(fe)
    seqs = config.apply(cfg, read)
    header = (f"Generated by psslift {version}; do not edit.",)
    tree_rows: Tuple[Row, ...] = ()
    if args.env:
        try:
            t = tree(fe, args.env, path=args.root_inst)
        except KeyError as e:
            print(f"psslift uvm: --env: {e.args[0]}", file=sys.stderr)
            return FAILED
        bindings, bind_rows = bind(fe, seqs, t, sequencers=cfg.sequencer)
        seqs = resolve(fe, seqs, t, bindings)
        # Placement needs the lift; a [sequencer] entry then only names the
        # sequencer of a class placed in the root (the others find theirs
        # under their component).
        placed = components.components(
            t, actions.lift_actions(seqs, root=root, renames=cfg.rename),
            seqs, bindings).placed
        by_name = {s.cls: s for s in seqs}
        fallback = {p.cls: actions.seqr_path(by_name[p.cls], by_name,
                                             cfg.sequencer)
                    for p in placed if p.seqr is None and not p.handle
                    and p.cls in by_name}
        lift = actions.lift_actions(
            seqs, root=root, renames=cfg.rename,
            sequencers={c: v for c, v in fallback.items() if v is not None})
        c = components.components(t, lift, seqs, bindings)
        comp = c.root
        tree_rows = t.rows + bind_rows + c.rows
        pss = components.pss_file(c, lift, header)
        seqrs = {p.cls: p.seqr for p in c.placed if p.seqr is not None}
        homes = {p.cls: p.comp for p in c.placed}
        handles = {p.cls: p.handle for p in c.placed if p.handle}
        optional = bool(c.imports)
    else:
        lift = actions.lift_actions(seqs, root=root, renames=cfg.rename,
                                     sequencers=cfg.sequencer)
        pss = actions.pss_file(lift, comp, header)
        seqrs = {}
        homes = {}
        handles = {}
        optional = False
    _write(out, f"{comp}_lift.pss", pss_writer.write(pss))
    _write(out, f"{comp}_lift_glue_pkg.sv",
           sv_writer.glue(seqs, lift, comp, header, seqrs,
                          args.root_inst if args.env else "",
                          at_root=[k for k, v in homes.items() if v == comp],
                          optional=optional, handles=handles))
    _write(out, f"{comp}_lift_test.svh",
           sv_writer.host_test(comp, args.test_base, header,
                               args.test_before, args.test_after))
    _write(out, f"{comp}_lift_test_pkg.sv",
           sv_writer.wrap_test(comp, args.test_import, header))
    rep = report.build(read, lift, diags=fe.diags, cfg=cfg, root=root,
                       tree=tree_rows, handles=handles)
    report.write(rep, out)

    if args.engine == "py" and args.env:
        print("psslift uvm: warning: --engine py cannot run a model lifted "
              "with --env: it cannot look up UVM components while the model "
              "is created; use --engine c", file=sys.stderr)
    top = args.top or [i.name for i in fe.compilation.getRoot().topInstances]
    if not top:
        print("psslift uvm: no flow.yaml: the bench has no top module "
              "(pass --top)", file=sys.stderr)
    else:
        try:
            pss_uvm = flow_writer.pss_uvm_dir(args.pss_uvm)
            paths = flow_writer.pssc_paths(engine=args.engine)
        except FileNotFoundError as e:
            print(f"psslift uvm: no flow.yaml: {e}", file=sys.stderr)
        except (OSError, subprocess.CalledProcessError) as e:
            print(f"psslift uvm: no flow.yaml: pssc did not name its "
                  f"runtime ({e})", file=sys.stderr)
        else:
            bench = [os.path.abspath(f) for f in fe.inputs.files]
            language = (args.sim, fe.inputs.keywords, fe.inputs.timescale)
            build_args = flow_writer.language_args(*language)
            if any(language[1:]) and not build_args:
                print("psslift uvm: warning: flow.yaml does not pass on the "
                      "keyword version (+...ext+) and --timescale for "
                      f"--sim {args.sim}: give that simulator's options "
                      "with --build-arg", file=sys.stderr)
            _write(out, "flow.yaml", flow_writer.flow(
                comp, bench, top, paths, pss_uvm,
                incdirs=[os.path.abspath(d) for d in fe.inputs.incdirs],
                defines=fe.inputs.defines,
                export=_export(args.export, dict(lift.classes),
                               homes, comp),
                sim=args.sim, header=header,
                args=build_args + args.build_arg))

    print(f"psslift uvm: {len(lift.classes)} actions, "
          f"{rep.count('error')} errors, {rep.count('warning')} warnings; "
          f"see {os.path.join(out, 'lift-report.md')}", file=sys.stderr)
    if args.strict and rep.strict_failures():
        print(f"psslift uvm: --strict: {rep.strict_failures()} rows to "
              f"answer", file=sys.stderr)
        return FAILED
    return 0


if __name__ == "__main__":
    sys.exit(main())

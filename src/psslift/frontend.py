"""Read a bench: filelists and options -> a live pyslang compilation (design
§2.1, §4; plan P1a).

psslift reads its filelists itself, so a missing file is reported at the
filelist line that names it, then hands slang plain files, include
directories and defines through ``pyslang.driver.Driver``. With
``psslift.model``, the only code that imports pyslang
(tests/unit/test_layering.py).

Options, on the command line or in a filelist:

- ``FILE``: a source file.
- ``-f LIST``: a filelist whose relative paths are relative to the current
  directory, as simulators read it; ``-F LIST``: relative to LIST's own
  directory. Filelists nest. ``#`` and ``//`` start a comment;
  ``$VAR``/``${VAR}`` are expanded. Quotes are kept as written
  (``+define+S="x"`` defines S as ``"x"``), except around a whole path.
- ``+incdir+DIR[+DIR...]``, ``-I DIR``: include directories.
- ``+define+NAME[=VALUE][+...]``, ``-D NAME[=VALUE]``: defines.
- ``--uvm PATH``: the UVM source tree, added as ``+incdir+PATH`` and
  ``PATH/uvm_pkg.sv`` ahead of the bench. Default: ``packages/uvm/src`` in
  this repo when present.
- ``+1364-2001ext+v`` (any IEEE 1364 or 1800 version ``begin_keywords``
  knows): the keywords reserved in files with that extension, so RTL with a
  port named ``int`` reads.
- ``--timescale UNIT/PRECISION``: for design elements that have none.
  Default ``1ns/1ps``; nothing psslift lifts depends on it.

A variable or parameter used before its declaration is accepted, as
simulators do (a type is not: slang has no option for it).

All files are one compilation unit (slang ``--single-unit``), as a single
simulator compile command treats them, so macros defined in one file are seen
by the files after it. Only errors become report rows: slang's lint warnings
on UVM alone run to a thousand. slang refuses some code that simulators
accept; ``keep_going`` (``psslift uvm --keep-going``) reports semantic errors
as warnings and lifts what remains. A syntax error or a missing file is
always an error.
"""
from __future__ import annotations

import os
import pathlib
import re
import shlex
import tempfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import pyslang
from pyslang.driver import Driver

from .loc import Loc, loc_of
from .report import Row

PathLike = Union[str, os.PathLike]

#: The UVM tree that ``ivpm update`` puts in this repo.
REPO_UVM = pathlib.Path(__file__).resolve().parents[2] / "packages" / "uvm" / "src"

#: ``uvm=`` default of ``load``: ``--uvm`` from the arguments, else ``REPO_UVM``.
DEFAULT = object()

#: Filelists nested deeper than this are reported as a cycle.
MAX_NESTING = 32

DEFAULT_TIMESCALE = "1ns/1ps"

#: The versions `` `begin_keywords`` names (IEEE 1800-2023 22.14).
KEYWORD_VERSIONS = frozenset((
    "1364-1995", "1364-2001", "1364-2005", "1800-2005", "1800-2009",
    "1800-2012", "1800-2017", "1800-2023"))

_KEYWORD_EXT = re.compile(r"\+(\d+-\d+)ext\+(.+)")
_TIMESCALE = re.compile(r"10{0,2}[munpf]?s/10{0,2}[munpf]?s")


@dataclass
class Inputs:
    """What the arguments and filelists name, in order."""
    files: List[str] = field(default_factory=list)
    incdirs: List[str] = field(default_factory=list)
    defines: List[str] = field(default_factory=list)   # "NAME" or "NAME=VALUE"
    uvm: Optional[str] = None
    keywords: Dict[str, str] = field(default_factory=dict)  # extension -> version
    timescale: Optional[str] = None
    rows: List[Row] = field(default_factory=list)


@dataclass
class Frontend:
    """A compiled bench. ``driver`` is kept so the compilation's source
    manager stays alive."""
    compilation: Any
    source_manager: Any
    driver: Any
    inputs: Inputs
    diags: List[Row]

    @property
    def ok(self) -> bool:
        return not any(r.severity == "error" for r in self.diags)


def _missing(what: str, path: str, loc: Optional[Loc]) -> Row:
    return Row("elaboration", f"{what} not found: {path}", loc)


class _Reader:
    def __init__(self, cwd: pathlib.Path):
        self.cwd = cwd
        self.out = Inputs()

    def _path(self, p: str, base: pathlib.Path) -> str:
        p = os.path.expanduser(os.path.expandvars(p))
        return os.path.normpath(os.path.join(base, p))

    def args(self, argv: Sequence[str], base: pathlib.Path,
             locs: Optional[Sequence[Optional[Loc]]] = None, depth: int = 0):
        argv = list(argv)
        locs = list(locs) if locs is not None else [None] * len(argv)
        i = 0
        while i < len(argv):
            a, loc = argv[i], locs[i]
            i += 1

            def value() -> Optional[str]:
                nonlocal i
                if i < len(argv):
                    i += 1
                    return argv[i - 1]
                self.out.rows.append(Row("elaboration", f"{a} needs a value", loc))
                return None

            if a in ("-f", "-F"):
                v = value()
                if v is not None:
                    self.filelist(self._path(v, base), a == "-F", loc, depth + 1)
            elif a.startswith("+incdir+"):
                for d in filter(None, a[len("+incdir+"):].split("+")):
                    self.incdir(self._path(d, base), loc)
            elif a == "-I" or (a.startswith("-I") and len(a) > 2):
                v = value() if a == "-I" else a[2:]
                if v is not None:
                    self.incdir(self._path(v, base), loc)
            elif a.startswith("+define+"):
                self.out.defines.extend(filter(None, a[len("+define+"):].split("+")))
            elif a == "-D" or (a.startswith("-D") and len(a) > 2):
                v = value() if a == "-D" else a[2:]
                if v is not None:
                    self.out.defines.append(v)
            elif a == "--uvm" or a.startswith("--uvm="):
                v = value() if a == "--uvm" else a[len("--uvm="):]
                if v is not None:
                    self.out.uvm = self._path(v, base)
            elif a.split("=")[0] in ("--timescale", "-timescale"):
                v = a.split("=", 1)[1] if "=" in a else value()
                if v is not None:
                    self.timescale(v, loc)
            elif (m := _KEYWORD_EXT.fullmatch(a)) and m[1] in KEYWORD_VERSIONS:
                for ext in filter(None, m[2].split("+")):
                    self.out.keywords[ext.lstrip(".")] = m[1]
            elif a.startswith(("+", "-")):
                self.out.rows.append(Row("elaboration", f"option ignored: {a}", loc,
                                         severity="warning"))
            else:
                p = self._path(a, base)
                if os.path.isfile(p):
                    self.out.files.append(p)
                else:
                    self.out.rows.append(_missing("source file", a, loc))

    def timescale(self, v: str, loc: Optional[Loc]):
        if _TIMESCALE.fullmatch(v):
            self.out.timescale = v
        else:
            self.out.rows.append(Row("elaboration", f"not a timescale: {v}", loc))

    def incdir(self, d: str, loc: Optional[Loc]):
        if not os.path.isdir(d):
            self.out.rows.append(Row("elaboration", f"include directory not found: {d}",
                                     loc, severity="warning"))
        self.out.incdirs.append(d)

    def filelist(self, path: str, own_dir: bool, loc: Optional[Loc], depth: int):
        if depth > MAX_NESTING:
            self.out.rows.append(Row("elaboration",
                                     f"filelists nested deeper than {MAX_NESTING}: {path}", loc))
            return
        try:
            text = pathlib.Path(path).read_text(encoding="utf-8")
        except OSError:
            self.out.rows.append(_missing("filelist", path, loc))
            return
        argv: List[str] = []
        locs: List[Optional[Loc]] = []
        for n, line in enumerate(text.splitlines(), start=1):
            for tok, col in _tokens(line):
                argv.append(tok)
                locs.append(Loc(path, n, col))
        base = pathlib.Path(path).parent if own_dir else self.cwd
        self.args(argv, base, locs, depth)


def _tokens(line: str) -> List[Tuple[str, int]]:
    """Tokens of one filelist line with their 1-based columns."""
    lex = shlex.shlex(line, posix=False)
    lex.whitespace_split = True
    lex.commenters = "#"
    out, pos = [], 0
    try:
        for tok in lex:
            if tok.startswith("//"):
                break
            at = line.find(tok, pos)
            col = at + 1 if at >= 0 else pos + 1
            pos = at + len(tok) if at >= 0 else pos
            if len(tok) > 1 and tok[0] == tok[-1] and tok[0] in "\"'":
                tok = tok[1:-1]         # a quoted path; quotes inside a define stay
            out.append((tok, col))
    except ValueError:          # unbalanced quote: take the rest literally
        out.append((line[pos:].strip(), pos + 1))
    return out


def read_inputs(argv: Sequence[str], cwd: Optional[PathLike] = None) -> Inputs:
    """The files, include directories, defines and UVM path *argv* names,
    with an ``elaboration`` row for each file that is missing."""
    base = pathlib.Path(cwd) if cwd is not None else pathlib.Path.cwd()
    r = _Reader(base)
    r.args(argv, base)
    return r.out


def _with_keywords(files: Sequence[str], keywords: Dict[str, str],
                   tmp: str) -> List[str]:
    """*files* with each run of files whose extension has a keyword version
    between a `` `begin_keywords`` and an `` `end_keywords`` file in *tmp*.
    (slang's own ``--map-keyword-version`` leaks into the files after it
    under ``--single-unit``.)"""
    def aux(name: str, text: str) -> str:
        p = os.path.join(tmp, name)
        pathlib.Path(p).write_text(text)
        return p

    out: List[str] = []
    current: Optional[str] = None
    for f in list(files) + [None]:
        version = keywords.get(os.path.splitext(f)[1][1:]) if f else None
        if version != current:
            # A name of its own each time: slang reads a repeated path once.
            n = len(out)
            if current is not None:
                out.append(aux(f"end_keywords_{n}.sv", "`end_keywords\n"))
            if version is not None:
                out.append(aux(f"begin_keywords_{n}.sv",
                               f'`begin_keywords "{version}"\n'))
            current = version
        if f:
            out.append(f)
    return out


def load(argv: Sequence[str], *, uvm: Any = DEFAULT,
         cwd: Optional[PathLike] = None, keep_going: bool = False) -> Frontend:
    """Compile the bench *argv* names.

    *uvm*: ``DEFAULT`` takes ``--uvm`` from *argv*, else ``REPO_UVM`` when it
    exists; a path overrides both; ``None`` compiles without UVM.
    *keep_going*: semantic errors become warning rows, so ``ok`` holds.
    """
    inputs = read_inputs(argv, cwd)
    if uvm is DEFAULT:
        uvm = inputs.uvm or (str(REPO_UVM) if REPO_UVM.is_dir() else None)
    files, incdirs = list(inputs.files), list(inputs.incdirs)
    if uvm is not None:
        uvm = os.path.normpath(os.path.join(cwd or os.getcwd(), os.fspath(uvm)))
        pkg = os.path.join(uvm, "uvm_pkg.sv")
        if os.path.isfile(pkg):
            files.insert(0, pkg)
            incdirs.insert(0, uvm)
        else:
            inputs.rows.append(_missing("UVM package (uvm_pkg.sv)", pkg, None))
        inputs.uvm = uvm

    cmd = ["slang", "--single-unit", "--allow-use-before-declare",
           "--timescale", inputs.timescale or DEFAULT_TIMESCALE]
    cmd += [f"+incdir+{d}" for d in incdirs]
    for d in inputs.defines:
        cmd += ["-D", d]
    driver = Driver()
    driver.addStandardArgs()
    diags = list(inputs.rows)
    compilation = None
    with tempfile.TemporaryDirectory(prefix="psslift-") as tmp:
        cmd += _with_keywords(files, inputs.keywords, tmp)
        if not driver.parseCommandLine(" ".join(shlex.quote(a) for a in cmd)):
            raise RuntimeError(f"slang rejected the command line: {cmd}")
        driver.processOptions()
        parsed = bool(files) and driver.parseAllSources()
    if parsed:
        compilation = driver.createCompilation()
        sm = driver.sourceManager
        engine = driver.diagEngine
        syntax = {(str(d.code), d.location) for d in compilation.getParseDiagnostics()}
        for d in compilation.getAllDiagnostics():
            sev = engine.getSeverity(d.code, d.location)
            if sev not in (pyslang.DiagnosticSeverity.Error, pyslang.DiagnosticSeverity.Fatal):
                continue
            going = keep_going and (str(d.code), d.location) not in syntax
            diags.append(Row("elaboration", engine.formatMessage(d),
                             loc_of(sm, d.location),
                             severity="warning" if going else "error"))
    elif not files and not any(r.severity == "error" for r in diags):
        diags.append(Row("elaboration", "no source files", None))
    return Frontend(compilation=compilation, source_manager=driver.sourceManager,
                    driver=driver, inputs=inputs, diags=diags)

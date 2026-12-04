"""Classify every user class by the UVM base it derives from (plan P1a).

A class's kind is the first ``uvm_pkg`` class in its ``baseClass`` chain that
is one of ``UVM_BASES``, nearest first: a ``uvm_test`` is a test, not a
component, and a sequence (``uvm_sequence_base`` derives from
``uvm_sequence_item``) is a sequence, not an item. Base classes the bench
writes itself (``base_seq``) are walked through, so a derived class gets the
kind of its user base.

User classes are those in packages other than ``uvm_pkg``/``std``, in
compilation units (``$unit``) and in top module bodies. A parameterized
class is classified through its default specialization or, if its
parameters have no defaults, the first specialization another class
extends; with neither it is reported with no kind.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Iterator, List, Optional, Tuple

from pyslang.ast import GenericClassDefSymbol, SymbolKind

from psslift.loc import Loc, loc_of

UVM_PKG = "uvm_pkg"

#: Packages whose classes are library, not bench.
LIBRARY_PACKAGES = (UVM_PKG, "std")

#: Bound on ``baseClass`` chain length (a guard against a cyclic chain).
MAX_DEPTH = 64


class UvmKind(str, Enum):
    SEQUENCE = "sequence"
    SEQUENCER = "sequencer"
    AGENT = "agent"
    TEST = "test"
    COMPONENT = "component"
    SEQUENCE_ITEM = "sequence_item"
    REG_BLOCK = "reg_block"
    REG = "reg"


#: ``uvm_pkg`` class name -> kind. Only what P1 needs; P2/P3 extend it.
UVM_BASES: Dict[str, UvmKind] = {
    "uvm_sequence_base": UvmKind.SEQUENCE,
    "uvm_sequencer_base": UvmKind.SEQUENCER,
    "uvm_agent": UvmKind.AGENT,
    "uvm_test": UvmKind.TEST,
    "uvm_component": UvmKind.COMPONENT,
    "uvm_sequence_item": UvmKind.SEQUENCE_ITEM,
    "uvm_reg_block": UvmKind.REG_BLOCK,
    "uvm_reg": UvmKind.REG,
}


@dataclass(frozen=True)
class ClassInfo:
    """One user class and what it is.

    ``path`` is the lexical path (``pkg::name``, or ``name`` in ``$unit``).
    ``bases`` are the lexical paths of its ancestors, nearest first, up to
    and including ``uvm_base``. ``symbol`` is the pyslang ``ClassType``
    (the specialization used, for a parameterized class).
    """
    name: str
    path: str
    kind: Optional[UvmKind]
    uvm_base: Optional[str]
    bases: Tuple[str, ...]
    abstract: bool
    generic: bool
    loc: Optional[Loc]
    symbol: Any = field(default=None, compare=False, repr=False, hash=False)


def _package_of(sym: Any) -> str:
    path = str(sym.lexicalPath)
    return path.split("::", 1)[0] if "::" in path else ""


def _ancestors(cls: Any) -> Iterator[Any]:
    base = cls.baseClass
    for _ in range(MAX_DEPTH):
        if base is None or not getattr(base, "isClass", False):
            return
        yield base
        base = getattr(base, "baseClass", None)


def classify(cls: Any) -> Tuple[Optional[UvmKind], Optional[str], Tuple[str, ...]]:
    """``(kind, uvm_base, bases)`` of pyslang ``ClassType`` *cls*."""
    bases: List[str] = []
    for base in _ancestors(cls):
        bases.append(str(base.lexicalPath))
        if _package_of(base) == UVM_PKG and str(base.name) in UVM_BASES:
            return UVM_BASES[str(base.name)], str(base.name), tuple(bases)
    return None, None, tuple(bases)


def _members(compilation: Any) -> Iterator[Tuple[Any, Any]]:
    """``(scope, member)`` for each member of every user scope."""
    for pkg in compilation.getPackages():
        if str(pkg.name) not in LIBRARY_PACKAGES:
            for m in pkg:
                yield pkg, m
    root = compilation.getRoot()
    for unit in root.compilationUnits:
        for m in unit:
            yield unit, m
    for inst in root.topInstances:
        for m in inst.body:
            yield inst.body, m


def _specializations(classes: List[Any]) -> Dict[str, Any]:
    """First specialization of each generic class that *classes* extend,
    keyed by the generic class's lexical path (pyslang wrappers are not
    identity-stable)."""
    found: Dict[str, Any] = {}
    for cls in classes:
        for base in _ancestors(cls):
            generic = getattr(base, "genericClass", None)
            if generic is not None:
                found.setdefault(str(generic.lexicalPath), base)
    return found


def user_classes(fe: Any) -> List[ClassInfo]:
    """Every user class in ``Frontend`` *fe*: packages first, then ``$unit``,
    then top module bodies, each in declaration order."""
    entries: List[Tuple[Any, Any]] = []      # (declared symbol, ClassType or None)
    for scope, m in _members(fe.compilation):
        if m.kind == SymbolKind.ClassType:
            entries.append((m, m))
        elif m.kind == SymbolKind.GenericClassDef:
            spec = GenericClassDefSymbol.defaultSpecialization.fget(m, scope)
            entries.append((m, spec if getattr(spec, "isClass", False) else None))
    seen = _specializations([c for _, c in entries if c is not None])
    out: List[ClassInfo] = []
    for decl, cls in entries:
        generic = decl.kind == SymbolKind.GenericClassDef
        if cls is None:
            cls = seen.get(str(decl.lexicalPath))
        kind, uvm_base, bases = classify(cls) if cls is not None else (None, None, ())
        out.append(ClassInfo(
            name=str(decl.name), path=str(decl.lexicalPath), kind=kind,
            uvm_base=uvm_base, bases=bases,
            abstract=bool(getattr(cls, "isAbstract", False)) if cls is not None
            else _is_virtual(decl),
            generic=generic, loc=loc_of(fe.source_manager, decl.location),
            symbol=cls))
    return out


def _is_virtual(decl: Any) -> bool:
    syntax = decl.syntax
    tok = getattr(syntax, "virtualOrInterface", None)
    return tok is not None and str(tok.valueText) == "virtual"


def by_kind(classes: List[ClassInfo], kind: UvmKind) -> List[ClassInfo]:
    return [c for c in classes if c.kind == kind]

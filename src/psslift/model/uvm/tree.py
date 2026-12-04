"""The component tree under a root class, read from ``build_phase`` (plan P2).

Each class's ``build_phase`` (its own and those of its user bases, base
first, so a derived class's creation of a member replaces its base's) is
walked for creation sites assigned to a class member::

    seqr = bus_sequencer::type_id::create("seqr", this);
    mon  = new("mon", this);

The created class is the call's type (the factory's ``T``) or, for ``new``,
the member's type. A creation of a component class gives an ``Inst`` named
by its string argument, at ``<parent path>.<name>``; its class's
``build_phase`` is walked in turn. A creation under ``if`` keeps the
condition text (``Inst.cond``) and is reported; one in a loop, or with a
name that is not a string literal, is reported, and the loop's is left out.

An agent is an instance whose class derives from ``uvm_agent`` or that
creates a sequencer; its sequencers are its ``Agent.sequencers``.

Factory overrides in any method of a class in the tree are collected
(``Tree.overrides``) before that class's creations are read, so a test's
overrides reach the env it builds::

    set_type_override_by_type(item::get_type(), item2::get_type());
    set_inst_override_by_type("agt.*", drv::get_type(), drv2::get_type());
    item::type_id::set_type_override(item2::get_type());
    drv::type_id::set_inst_override(drv2::get_type(), "agt.*", this);

and the ``uvm_factory`` methods and ``*_by_name`` forms of these. A created
class that is overridden (instance overrides first, then type overrides,
followed to the last replacement) is replaced, in ``Inst.cls`` and in the
walk. An override is reported (category ``override``) when the replacement
has other rand fields than the original, or for a component, is another
kind; or when its classes or path cannot be read from the text.
"""
from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import pyslang.ast as ast
from pyslang.ast import SymbolKind, VisitAction

from psslift.loc import loc_of
from psslift.model import Agent, Env, Inst, SeqrMember
from psslift.report import Row
from psslift.model.uvm.classes import (
    UVM_PKG, ClassInfo, UvmKind, _ancestors, _package_of, classify, user_classes,
)
from psslift.model.uvm.sequences import _own, _rand_fields, _user_chain

#: Kinds of class that are components (an instance in the tree).
COMPONENT_KINDS = (UvmKind.COMPONENT, UvmKind.AGENT, UvmKind.SEQUENCER,
                   UvmKind.TEST)

#: Bound on tree depth (a guard against a class that creates itself).
MAX_DEPTH = 32

_LOOPS = (ast.ForLoopStatement, ast.ForeachLoopStatement,
          ast.WhileLoopStatement, ast.DoWhileLoopStatement,
          ast.RepeatLoopStatement, ast.ForeverLoopStatement)


@dataclass(frozen=True)
class Override:
    """A factory override: class *orig* (lexical path) is created as
    *repl*; *inst* is the full instance-path glob of an instance override,
    ``None`` for a type override."""
    orig: str
    repl: str
    inst: Optional[str]
    loc: Any


@dataclass(frozen=True)
class Tree:
    """The tree under one root: ``env`` (the root and its instances),
    every agent in it (tree order), the factory overrides found (in the
    order they are set) and the rows reported on the way."""
    env: Env
    agents: Tuple[Agent, ...] = ()
    rows: Tuple[Row, ...] = ()
    overrides: Tuple[Override, ...] = ()


@dataclass
class _Ctx:
    fe: Any
    classes: List[ClassInfo]
    rows: List[Row]
    syms: Dict[str, Any]
    ovs: List[Tuple[Override, Any, Any]]     # (override, orig sym, repl sym)


@dataclass(frozen=True)
class _Site:
    member: str
    name: str
    cls: Any                    # pyslang ClassType created
    loc: Any
    cond: Optional[str]


def tree(fe: Any, root: str, *, path: str = "uvm_test_top",
         classes: Optional[List[ClassInfo]] = None) -> Tree:
    """The component tree of class *root* (name or ``pkg::name``) in
    ``Frontend`` *fe*, rooted at instance path *path*."""
    if classes is None:
        classes = user_classes(fe)
    ci = next((c for c in classes if root in (c.path, c.name)), None)
    if ci is None or ci.symbol is None:
        raise KeyError(f"no class {root!r} in the bench")
    cx = _Ctx(fe=fe, classes=classes, rows=[], syms={}, ovs=[])
    children = _children(cx, ci.symbol, path, 0)
    env = Env(cls=ci.path, inst_path=path, loc=ci.loc, children=children)
    agents: List[Agent] = []
    _agents(children, cx.syms, agents)
    for ov, o, r in cx.ovs:
        _check_override(cx, ov, o, r)
    return Tree(env=env, agents=tuple(agents), rows=tuple(cx.rows),
                overrides=tuple(ov for ov, _, _ in cx.ovs))


def _children(cx: _Ctx, cls: Any, path: str, depth: int) -> Tuple[Inst, ...]:
    fe, rows, syms = cx.fe, cx.rows, cx.syms
    if depth >= MAX_DEPTH:
        rows.append(Row("elaboration", f"component tree deeper than "
                        f"{MAX_DEPTH} at {path}; stopped", None))
        return ()
    sites: Dict[str, _Site] = {}
    for c in reversed(list(_user_chain(cls))):
        for sub in _own(c, SymbolKind.Subroutine):
            if sub.body is not None:
                _overrides(cx, sub.body, path)
    for c in reversed(list(_user_chain(cls))):
        for sub in _own(c, SymbolKind.Subroutine):
            if str(sub.name) == "build_phase" and sub.body is not None:
                _walk(fe, sub.body, (), sites, rows)
    out: List[Inst] = []
    for s in sites.values():
        p = f"{path}.{s.name}"
        s = _replace(s, _resolve(cx, s.cls, p))
        kind, _, _ = classify(s.cls)
        if kind not in COMPONENT_KINDS:
            continue
        syms[p] = s.cls
        if s.cond is not None:
            rows.append(Row("elaboration", f"{p} is created only if "
                            f"{s.cond}; lifted as always present",
                            s.loc, severity="warning"))
        out.append(Inst(name=s.name, cls=str(s.cls.lexicalPath), path=p,
                        loc=s.loc, member=s.member, cond=s.cond,
                        children=_children(cx, s.cls, p, depth + 1)))
    return tuple(out)


def _replace(s: _Site, cls: Any) -> _Site:
    return s if cls is s.cls else _Site(member=s.member, name=s.name, cls=cls,
                                        loc=s.loc, cond=s.cond)


def _resolve(cx: _Ctx, cls: Any, path: str) -> Any:
    """The class the factory creates for *cls* at *path*."""
    for _ in range(MAX_DEPTH):
        name = str(cls.lexicalPath)
        hit = next((r for ov, _, r in reversed(cx.ovs) if ov.orig == name
                    and ov.inst is not None
                    and fnmatch.fnmatchcase(path, ov.inst)), None)
        if hit is None:
            hit = next((r for ov, _, r in reversed(cx.ovs)
                        if ov.orig == name and ov.inst is None), None)
        if hit is None or str(hit.lexicalPath) == name:
            return cls
        cls = hit
    return cls


#: Override methods: name -> (form, by_name). On ``uvm_component``, a
#: "comp_type" takes ``(orig, repl)`` and a "comp_inst" ``(rel_path, orig,
#: repl)``; on ``uvm_factory`` an instance override takes ``(orig, repl,
#: full_path)``; on a ``T::type_id`` registry, ``(repl[, path, parent])``.
_OVERRIDE_CALLS = {
    "set_type_override_by_type": ("comp_type", False),
    "set_type_override_by_name": ("comp_type", True),
    "set_inst_override_by_type": ("comp_inst", False),
    "set_inst_override_by_name": ("comp_inst", True),
    "set_type_override": ("comp_type", True),
    "set_inst_override": ("comp_inst", True),
}

_REGISTRIES = ("uvm_component_registry", "uvm_object_registry")


def _overrides(cx: _Ctx, body: Any, path: str) -> None:
    def visit(x: Any) -> Any:
        if isinstance(x, ast.CallExpression) and not x.isSystemCall \
                and str(x.subroutineName) in _OVERRIDE_CALLS:
            _override(cx, x, path)
        return VisitAction.Advance
    body.visit(visit)


def _override(cx: _Ctx, x: Any, path: str) -> None:
    name = str(x.subroutineName)
    form, by_name = _OVERRIDE_CALLS[name]
    args = list(x.arguments)
    loc = loc_of(cx.fe.source_manager, x.sourceRange.start)
    reg = _registry_t(x.subroutine)
    inst: Optional[str] = None
    if reg is not None:                       # T::type_id::set_*_override
        if not args:
            return
        orig_e, repl_e, by_name = None, args[0], False
        if name == "set_inst_override":
            rel = _string(args[1]) if len(args) > 1 else None
            if rel is None:
                return _unread(cx, name, "an instance path", loc)
            parent = args[2] if len(args) > 2 else None
            while isinstance(parent, ast.ConversionExpression):
                parent = parent.operand
            absolute = parent is None or isinstance(parent, ast.NullLiteral)
            inst = rel if absolute else f"{path}.{rel}"
    elif form == "comp_inst" and _is_factory(x.subroutine):
        orig_e, repl_e = args[0], args[1]     # uvm_factory: (orig, repl, full)
        inst = _string(args[2]) if len(args) > 2 else None
        if inst is None:
            return _unread(cx, name, "an instance path", loc)
    elif form == "comp_inst":
        if len(args) < 3:
            return
        rel = _string(args[0])
        if rel is None:
            return _unread(cx, name, "an instance path", loc)
        inst = f"{path}.{rel}" if rel else path
        orig_e, repl_e = args[1], args[2]
    else:
        if len(args) < 2:
            return
        orig_e, repl_e = args[0], args[1]
    orig = reg if reg is not None else _cls_arg(cx, orig_e, by_name)
    repl = _cls_arg(cx, repl_e, by_name)
    if orig is None or repl is None:
        return _unread(cx, name, "its classes", loc)
    cx.ovs.append((Override(orig=str(orig.lexicalPath),
                            repl=str(repl.lexicalPath), inst=inst, loc=loc),
                   orig, repl))


def _unread(cx: _Ctx, call: str, what: str, loc: Any) -> None:
    cx.rows.append(Row("override", f"{call}: {what} not read from the text; "
                       "override not applied", loc, severity="warning"))


def _declarer(sub: Any) -> str:
    """Name of the class that declares method *sub* (``uvm_component``)."""
    parts = str(sub.lexicalPath).split("::")
    return parts[-2] if len(parts) > 1 else ""


def _is_factory(sub: Any) -> bool:
    return _declarer(sub) in ("uvm_factory", "uvm_default_factory")


def _registry_t(sub: Any) -> Optional[Any]:
    """``T`` of the factory registry that declares method *sub*, else ``None``."""
    if _declarer(sub) not in _REGISTRIES:
        return None
    t = sub.parentScope.find("T")
    if t is None or t.kind != SymbolKind.TypeParameter:
        return None
    t = t.targetType.type.canonicalType
    return t if t.isClass else None


def _cls_arg(cx: _Ctx, e: Any, by_name: bool) -> Optional[Any]:
    """The class an override argument names: ``C::get_type()`` or, for a
    ``*_by_name`` form, a string literal naming a user class."""
    while isinstance(e, ast.ConversionExpression):
        e = e.operand
    if by_name:
        s = _string(e)
        ci = next((c for c in cx.classes if s in (c.name, c.path)), None)
        return ci.symbol if ci is not None else None
    if isinstance(e, ast.CallExpression) and not e.isSystemCall \
            and str(e.subroutineName) == "get_type":
        t = e.type.canonicalType
        if getattr(t, "isClass", False) and str(t.name) in _REGISTRIES:
            p = t.find("T")
            if p is not None and p.kind == SymbolKind.TypeParameter:
                t = p.targetType.type.canonicalType
                return t if t.isClass else None
    return None


def _check_override(cx: _Ctx, ov: Override, orig: Any, repl: Any) -> None:
    where = f" at {ov.inst}" if ov.inst is not None else ""
    kind, rkind = classify(orig)[0], classify(repl)[0]
    if kind in COMPONENT_KINDS or rkind in COMPONENT_KINDS:
        if kind != rkind:
            cx.rows.append(Row("override", f"{ov.orig} ({_kind(kind)}) is "
                               f"overridden by {ov.repl} ({_kind(rkind)})"
                               f"{where}", ov.loc, severity="warning"))
        return
    a = [f.name for f in _rand_fields(cx.fe, list(_user_chain(orig)))]
    b = [f.name for f in _rand_fields(cx.fe, list(_user_chain(repl)))]
    if a == b:
        return
    diff = [f"adds {', '.join(n for n in b if n not in a)}"] \
        if any(n not in a for n in b) else []
    if any(n not in b for n in a):
        diff.append(f"drops {', '.join(n for n in a if n not in b)}")
    cx.rows.append(Row("override", f"{ov.orig} is overridden by {ov.repl}"
                       f"{where}, which {' and '.join(diff) or 'reorders'} "
                       f"rand fields; lifted actions keep {ov.orig}'s",
                       ov.loc, severity="warning"))


def _kind(k: Optional[UvmKind]) -> str:
    return k.value if k is not None and hasattr(k, "value") else "class"


def _walk(fe: Any, s: Any, conds: Tuple[str, ...], sites: Dict[str, _Site],
          rows: List[Row]) -> None:
    if isinstance(s, ast.StatementList):
        for x in s.list:
            _walk(fe, x, conds, sites, rows)
    elif isinstance(s, ast.BlockStatement):
        _walk(fe, s.body, conds, sites, rows)
    elif isinstance(s, ast.ConditionalStatement):
        text = " && ".join(_text(c.expr) for c in s.conditions)
        _walk(fe, s.ifTrue, conds + (text,), sites, rows)
        if s.ifFalse is not None:
            _walk(fe, s.ifFalse, conds + (f"!({text})",), sites, rows)
    elif isinstance(s, _LOOPS):
        found: Dict[str, _Site] = {}
        _walk(fe, s.body, conds, found, rows)
        for site in found.values():
            rows.append(Row("elaboration", f"{site.member} is created in a "
                            "loop; not lifted", site.loc, severity="warning"))
    elif isinstance(s, ast.ExpressionStatement):
        site = _site(fe, s.expr, conds, rows)
        if site is not None:
            sites[site.member] = site


def _site(fe: Any, e: Any, conds: Tuple[str, ...],
          rows: List[Row]) -> Optional[_Site]:
    if not isinstance(e, ast.AssignmentExpression):
        return None
    lhs, rhs = e.left, e.right
    target = lhs
    while isinstance(target, ast.ElementSelectExpression):
        target = target.value
    if not isinstance(target, ast.NamedValueExpression):
        return None
    member = str(target.symbol.name)
    if isinstance(rhs, ast.CallExpression) and not rhs.isSystemCall \
            and str(rhs.subroutineName) == "create":
        created = rhs.type.canonicalType
    elif isinstance(rhs, ast.NewClassExpression):
        created = lhs.type.canonicalType
        rhs = rhs.constructorCall
    else:
        return None
    if not getattr(created, "isClass", False):
        return None
    loc = loc_of(fe.source_manager, e.sourceRange.start)
    args = list(rhs.arguments) if rhs is not None else []
    name = _string(args[0]) if args else None
    if name is None:
        name = member
        rows.append(Row("elaboration", f"instance name of {member} is not a "
                        "string literal; using the member name", loc,
                        severity="warning"))
    return _Site(member=member, name=name, cls=created, loc=loc,
                 cond=" && ".join(f"({c})" if len(conds) > 1 else c
                                  for c in conds) or None)


def _string(e: Any) -> Optional[str]:
    while isinstance(e, ast.ConversionExpression):
        e = e.operand
    return str(e.value) if isinstance(e, ast.StringLiteral) else None


def _text(e: Any) -> str:
    return " ".join(str(e.syntax).split()) if e.syntax is not None else "?"


def _agents(insts: Tuple[Inst, ...], syms: Dict[str, Any],
            out: List[Agent]) -> None:
    for i in insts:
        seqrs = [c for c in i.children
                 if classify(syms[c.path])[0] == UvmKind.SEQUENCER]
        if seqrs or classify(syms[i.path])[0] == UvmKind.AGENT:
            out.append(Agent(cls=i.cls, loc=i.loc, sequencers=tuple(
                SeqrMember(name=c.member or c.name,
                           item_type=_seqr_item(syms[c.path]),
                           path=c.path, loc=c.loc) for c in seqrs)))
        _agents(i.children, syms, out)


def _seqr_item(sym: Any) -> Optional[str]:
    """``REQ`` of the ``uvm_sequencer_param_base`` sequencer *sym* derives from."""
    for base in [sym, *_ancestors(sym)]:
        if _package_of(base) == UVM_PKG and str(base.name) == "uvm_sequencer_param_base":
            for m in _own(base, SymbolKind.TypeParameter):
                if str(m.name) == "REQ":
                    t = m.targetType.type.canonicalType
                    return str(t.lexicalPath) if t.isClass else str(t)
    return None

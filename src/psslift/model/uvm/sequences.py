"""Sequence discovery: every user sequence as a ``SeqClass`` (plan P1a).

For each class ``classes.user_classes`` classifies as a sequence:

- ``item_type``: the ``REQ`` parameter of the ``uvm_pkg::uvm_sequence``
  specialization in its base chain (``None`` for a class built directly on
  ``uvm_sequence_base``).
- ``p_sequencer``: the class-typed property ``p_sequencer`` that
  `` `uvm_declare_p_sequencer `` declares, here or in a user base.
- ``rand_fields``: ``rand``/``randc`` properties, inherited ones first, each
  with its declaring class; ``disabled`` when the class or a user base calls
  ``<name>.rand_mode(0)``.
- ``outputs``: public non-rand user properties that ``body`` writes before it
  reads them (a straight-line scan in statement order; branches are not
  told apart).
- ``body``: ``abstract`` for a virtual class, and for one with no ``body`` of
  its own or from a base other than UVM's empty one; ``reactive`` when ``body``
  has a ``forever``, or calls ``get_response``/``peek`` in a loop that
  does not call ``start``; ``compositional`` when ``model/bodies.py``
  finds it compound and ``activity.py`` lifts its activity; else ``leaf``.
  The nearest ``body`` in the user chain is used.
- ``compound`` / ``body_refusal`` / ``activity``: the verdict over the
  body's activity tree (``walker.py``); a compound body whose activity
  does not lift stays ``leaf`` with a ``body_refusal`` row.
"""
from __future__ import annotations

from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

import pyslang.ast as ast
from pyslang.ast import SymbolKind, VisitAction

from psslift.loc import loc_of
from psslift.model import BodyClass, ConstraintBlock, Field, RandField, SeqClass
from psslift.model.constraints import lift_block, toggled_blocks
from psslift.model.bodies import classify
from psslift.model.types import lift_type
from psslift.report import Row
from psslift.model.uvm.classes import (
    UVM_PKG, ClassInfo, UvmKind, _ancestors, _package_of, by_kind, user_classes)
from psslift.model.uvm.activity import build
from psslift.model.uvm.walker import NodeKind, iter_nodes, walk

#: Calls that wait on the driver; in a loop they make a body reactive.
RESPONSE_CALLS = ("get_response", "peek")

_LOOPS = (
    ast.ForeverLoopStatement, ast.WhileLoopStatement, ast.DoWhileLoopStatement,
    ast.ForLoopStatement, ast.RepeatLoopStatement, ast.ForeachLoopStatement,
)


def sequences(fe: Any, classes: Optional[List[ClassInfo]] = None) -> List[SeqClass]:
    """Every user sequence in ``Frontend`` *fe*, in ``user_classes`` order."""
    if classes is None:
        classes = user_classes(fe)
    return [_seq_class(fe, ci) for ci in by_kind(classes, UvmKind.SEQUENCE)
            if ci.symbol is not None]


def _seq_class(fe: Any, ci: ClassInfo) -> SeqClass:
    chain = list(_user_chain(ci.symbol))          # the class, then user bases
    body_sub = _find_sub(chain, "body")
    fields = _rand_fields(fe, chain)
    if ci.abstract or not _has_body(ci.symbol):
        kind = BodyClass.ABSTRACT
    elif body_sub is not None and _is_reactive(body_sub.body):
        kind = BodyClass.REACTIVE
    else:
        kind = BodyClass.LEAF
    compound, refusal, activity = False, None, ()
    if kind is BodyClass.LEAF and body_sub is not None:
        compound, refusal, activity = _compound(fe, body_sub, fields)
        if activity:
            kind = BodyClass.COMPOSITIONAL
    return SeqClass(
        cls=ci.path,
        base=ci.bases[0] if ci.bases else None,
        loc=ci.loc,
        item_type=_item_type(ci.symbol),
        p_sequencer=_p_sequencer(chain),
        rand_fields=fields,
        constraints=_constraints(fe, chain, fields),
        outputs=_outputs(fe, chain, body_sub),
        body=kind,
        response=body_sub is not None
        and "get_response" in _calls(body_sub.body),
        compound=compound,
        body_refusal=refusal,
        activity=activity,
    )


def _compound(fe: Any, body_sub: Any, fields: Tuple[RandField, ...]
              ) -> Tuple[bool, Optional[Row], Tuple[Any, ...]]:
    """Whether *body_sub* is compositional (§6.6), its activity when that
    lifts, and, for a body that starts sequences but does not lift as an
    activity, the ``body`` row at the refused node."""
    nodes = walk(fe, body_sub)
    v = classify(nodes)
    if v.compound:
        cache: Dict[str, Dict[str, RandField]] = {}

        def seq_fields(t: Any) -> Dict[str, RandField]:
            key = str(t.lexicalPath)
            if key not in cache:
                cache[key] = {f.name: f for f in _rand_fields(
                    fe, list(_user_chain(t)))}
            return cache[key]

        b = build(fe.source_manager, nodes, {f.name: f for f in fields},
                  seq_fields)
        if b.refusal is None:
            return True, None, b.activity
        return False, _leaf_row(b.refusal.why, b.refusal.loc), ()
    if v.refused is None or not any(
            n.kind is NodeKind.SEQUENCE for n in iter_nodes(nodes)):
        return False, None, ()
    return False, _leaf_row(f"{v.why} among sequence starts",
                            v.refused.loc), ()


def _leaf_row(why: str, loc: Any) -> Row:
    return Row("body", f"§6.6: {why}: lifted as a leaf; split the "
               "sequence to lift its starts as an activity", loc,
               severity="warning")


def _user_chain(cls: Any) -> Iterator[Any]:
    """*cls*, then its ancestors up to (not including) the first in uvm_pkg."""
    yield cls
    for base in _ancestors(cls):
        if _package_of(base) == UVM_PKG:
            return
        yield base


def _own(cls: Any, kind: SymbolKind) -> Iterator[Any]:
    for m in cls:
        if m.kind == kind:
            yield m


def _find_sub(chain: List[Any], name: str) -> Optional[Any]:
    for cls in chain:
        for m in _own(cls, SymbolKind.Subroutine):
            if str(m.name) == name and m.body is not None:
                return m
    return None


#: UVM's sequence classes whose ``body`` does nothing.
_NO_BODY = ("uvm_sequence", "uvm_sequence_base")


def _has_body(cls: Any) -> bool:
    """Whether *cls* or a base has a ``body`` that does something: an
    ``extern`` one, or one of a UVM library sequence, counts."""
    for c in (cls, *_ancestors(cls)):
        if _package_of(c) == UVM_PKG and str(c.name) in _NO_BODY:
            return False
        if any(str(m.name) == "body" for k in (SymbolKind.Subroutine,
                                               SymbolKind.MethodPrototype)
               for m in _own(c, k)):
            return True
    return False


def _item_type(cls: Any) -> Optional[str]:
    for base in _ancestors(cls):
        if _package_of(base) == UVM_PKG and str(base.name) == "uvm_sequence":
            for m in _own(base, SymbolKind.TypeParameter):
                if str(m.name) == "REQ":
                    t = m.targetType.type.canonicalType
                    return str(t.lexicalPath) if t.isClass else str(t)
    return None


def _p_sequencer(chain: List[Any]) -> Optional[str]:
    for cls in chain:
        for m in _own(cls, SymbolKind.ClassProperty):
            if str(m.name) == "p_sequencer" and m.type.isClass:
                return str(m.type.canonicalType.lexicalPath)
    return None


def _rand_mode(m: Any) -> Optional[str]:
    mode = str(m.randMode).rsplit(".", 1)[-1]
    return {"Rand": "rand", "RandC": "randc"}.get(mode)


def _rand_fields(fe: Any, chain: List[Any]) -> Tuple[RandField, ...]:
    disabled: Set[str] = set()
    for cls in chain:
        for sub in _own(cls, SymbolKind.Subroutine):
            if sub.body is not None:
                disabled |= _rand_mode_off(sub.body)
    fields: Dict[str, RandField] = {}
    for cls in reversed(chain):                   # bases first; a redeclaration wins
        for m in _own(cls, SymbolKind.ClassProperty):
            mode = _rand_mode(m)
            if mode is None:
                fields.pop(str(m.name), None)
                continue
            fields.pop(str(m.name), None)
            loc = loc_of(fe.source_manager, m.location)
            tl = _lift(cls, m, loc)
            notes = tl.notes
            if mode == "randc":
                notes = (Row("type", "§6.2: randc lifts as rand: PSS has no "
                             "cyclic randomization", loc, severity="warning"),
                         ) + notes
            fields[str(m.name)] = RandField(
                name=str(m.name), sv_type=str(m.type),
                declared_in=str(cls.lexicalPath), rand_mode=mode, loc=loc,
                disabled=str(m.name) in disabled, pss_type=tl.type,
                pss_decls=tl.decls, notes=notes, refusal=tl.refusal,
                hidden=m.visibility != ast.Visibility.Public)
    return tuple(fields.values())


def _lift(cls: Any, m: Any, loc: Any) -> Any:
    """§6.2 for property *m* of *cls*; an anonymous type is named after both."""
    return lift_type(m.type, loc, anon=f"{cls.name}_{m.name}")


def _rand_mode_off(body: Any) -> Set[str]:
    """Names ``x`` in ``x.rand_mode(0)`` calls."""
    off: Set[str] = set()

    def visit(x: Any) -> Any:
        if (isinstance(x, ast.CallExpression) and x.isSystemCall
                and str(x.subroutineName) == "rand_mode"):
            args = list(x.arguments)
            if (len(args) == 2 and isinstance(args[0], ast.NamedValueExpression)
                    and isinstance(args[1], ast.IntegerLiteral)
                    and int(args[1].value) == 0):
                off.add(str(args[0].symbol.name))
        return VisitAction.Advance

    body.visit(visit)
    return off


def _constraints(fe: Any, chain: List[Any],
                 fields: Tuple[RandField, ...]) -> Tuple[ConstraintBlock, ...]:
    by_name = {f.name: f for f in fields}
    toggled: Set[str] = set()
    for cls in chain:
        for sub in _own(cls, SymbolKind.Subroutine):
            if sub.body is not None:
                toggled |= toggled_blocks(sub.body)
    blocks: Dict[str, ConstraintBlock] = {}
    for cls in reversed(chain):
        for m in _own(cls, SymbolKind.ConstraintBlock):
            flags = str(m.flags)
            blocks.pop(str(m.name), None)
            bl = lift_block(m, fe.source_manager, by_name, toggled)
            blocks[str(m.name)] = ConstraintBlock(
                name=str(m.name), declared_in=str(cls.lexicalPath),
                loc=loc_of(fe.source_manager, m.location),
                items=bl.items, notes=bl.notes,
                pure="Pure" in flags, static="Static" in flags)
    return tuple(blocks.values())


def _calls(body: Any) -> Set[str]:
    names: Set[str] = set()

    def visit(x: Any) -> Any:
        if isinstance(x, ast.CallExpression):
            names.add(str(x.subroutineName))
        return VisitAction.Advance

    body.visit(visit)
    return names


def _is_reactive(body: Any) -> bool:
    found = [False]

    def visit(x: Any) -> Any:
        if isinstance(x, ast.ForeverLoopStatement):
            found[0] = True
            return VisitAction.Interrupt
        if isinstance(x, _LOOPS):
            calls = _calls(x)
            if any(c in calls for c in RESPONSE_CALLS) and "start" not in calls:
                found[0] = True
                return VisitAction.Interrupt
        return VisitAction.Advance

    body.visit(visit)
    return found[0]


def _outputs(fe: Any, chain: List[Any], body_sub: Optional[Any]) -> Tuple[Field, ...]:
    if body_sub is None:
        return ()
    candidates: Dict[str, Tuple[Any, Any]] = {}   # name -> (property, declaring class)
    for cls in reversed(chain):
        for m in _own(cls, SymbolKind.ClassProperty):
            candidates[str(m.name)] = (m, cls)
    candidates = {n: pc for n, pc in candidates.items()
                  if _rand_mode(pc[0]) is None and n != "p_sequencer"
                  and pc[0].visibility == ast.Visibility.Public}
    read: Set[str] = set()
    written: List[str] = []

    def note_read(x: Any) -> Any:
        if isinstance(x, ast.AssignmentExpression):
            x.right.visit(note_read)
            _write(x.left)
            return VisitAction.Skip
        if isinstance(x, ast.NamedValueExpression):
            name = str(x.symbol.name)
            if name in candidates and name not in written:
                read.add(name)
        return VisitAction.Advance

    def _write(lhs: Any) -> None:
        if isinstance(lhs, ast.NamedValueExpression):
            name = str(lhs.symbol.name)
            if (name in candidates and name not in read
                    and name not in written):
                written.append(name)
        else:                                     # a[i] = ..., s.f = ...: reads
            lhs.visit(note_read)

    body_sub.body.visit(note_read)
    out = []
    for name in written:
        m, cls = candidates[name]
        loc = loc_of(fe.source_manager, m.location)
        tl = _lift(cls, m, loc)
        out.append(Field(name=name, sv_type=str(m.type),
                         declared_in=str(cls.lexicalPath), loc=loc,
                         pss_type=tl.type, pss_decls=tl.decls, notes=tl.notes,
                         refusal=tl.refusal))
    return tuple(out)

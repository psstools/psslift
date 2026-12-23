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
- ``settings``: public non-rand user properties that nothing in the class
  writes (``_settings``), with their default values.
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

from psslift.lift import ir
from psslift.loc import loc_of
from psslift.model import (
    BodyClass, ConstraintBlock, Field, ObjClass, RandField, SeqClass)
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
    settings = _settings(fe, chain)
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
        constraints=_constraints(fe, chain, fields, settings),
        outputs=_outputs(fe, chain, body_sub),
        body=kind,
        response=body_sub is not None
        and "get_response" in _calls(body_sub.body),
        compound=compound,
        body_refusal=refusal,
        activity=activity,
        settings=settings,
        endless=_endless(fe, chain, body_sub),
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
    changed = _own_writes(chain, ("post_randomize",))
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
            if str(m.name) in changed:
                notes += (Row("type", f"§6.4: post_randomize writes `{m.name}`"
                              ": SV may run with another value than PSS chose",
                              loc, severity="warning"),)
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
                 fields: Tuple[RandField, ...], settings: Tuple[Field, ...]
                 ) -> Tuple[ConstraintBlock, ...]:
    by_name: Dict[str, Any] = {f.name: f for f in fields}
    by_name.update((f.name, f) for f in settings if f.default is not None)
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


#: The methods UVM and SV call when a sequence is made and runs. Not
#: ``do_copy`` and the like: a field they write can still be a setting.
_HOOKS = ("new", "pre_randomize", "post_randomize", "pre_start", "pre_body",
          "pre_do", "mid_do", "post_do", "body", "post_body", "post_start")

#: Array methods that leave the array as it is.
_READ_METHODS = ("size", "num", "exists", "first", "last", "next", "prev",
                 "sum", "product", "and", "or", "xor", "min", "max", "unique",
                 "find", "find_index", "find_first", "find_first_index",
                 "find_last", "find_last_index", "len", "name")


def _own_writes(chain: List[Any], hooks: Tuple[str, ...] = _HOOKS) -> Set[str]:
    """The properties that the methods in *hooks*, and those they call,
    write in any way (an element, ``++``, an output argument, ``push_back``)."""
    out: Set[str] = set()
    todo = [_find_sub(chain, n) for n in hooks]
    seen: Set[str] = set()

    def write(lhs: Any) -> None:
        while True:
            if isinstance(lhs, ast.MemberAccessExpression):
                v = lhs.value
                if isinstance(v, ast.NamedValueExpression) \
                        and str(v.symbol.name) in ("this", "super"):
                    out.add(str(lhs.member.name))
                    return
                if v.type.isClass:                # a field of another object
                    return
                lhs = v
            elif isinstance(lhs, (ast.ElementSelectExpression,
                                  ast.RangeSelectExpression)):
                lhs = lhs.value
            elif isinstance(lhs, ast.ConcatenationExpression):
                for x in lhs.operands:
                    write(x)
                return
            elif isinstance(lhs, ast.ConversionExpression):
                lhs = lhs.operand
            else:
                break
        if isinstance(lhs, ast.NamedValueExpression) \
                and lhs.symbol.kind == SymbolKind.ClassProperty:
            out.add(str(lhs.symbol.name))

    def visit(x: Any) -> Any:
        if isinstance(x, ast.AssignmentExpression):    # output arguments too
            write(x.left)
        elif isinstance(x, ast.UnaryExpression) \
                and str(x.op).rsplit(".", 1)[-1] in (
                    "Preincrement", "Predecrement",
                    "Postincrement", "Postdecrement"):
            write(x.operand)
        elif isinstance(x, ast.CallExpression):
            args = list(x.arguments)
            if x.isSystemCall:
                name = str(x.subroutineName)
                if args and not name.startswith("$") \
                        and name not in _READ_METHODS:
                    write(args[0])
            else:
                todo.append(x.subroutine)
                todo.append(_find_sub(chain, str(x.subroutineName)))
                for a, formal in zip(args, x.subroutine.arguments):
                    if str(formal.direction).endswith("Ref"):
                        write(a)
        return VisitAction.Advance

    own = {f"{c.lexicalPath}{sep}" for c in chain for sep in ("::", ".")}
    while todo:
        sub = todo.pop()
        if sub is None or sub.body is None:
            continue
        key, name = str(sub.lexicalPath), str(sub.name)
        if key[:len(key) - len(name)] in own and key not in seen:
            seen.add(key)
            sub.body.visit(visit)
    return out


def _endless(fe: Any, chain: List[Any], body_sub: Any) -> Optional[Row]:
    """The row for a loop or ``wait`` of the body whose condition reads only
    fields that the sequence never writes, so that only another thread can
    end it. A loop that something else may leave (``break``, ``return``) is
    not reported."""
    if body_sub is None or body_sub.body is None:
        return None
    mine = _own_writes(chain)
    found: List[Row] = []

    def frozen(cond: Any) -> Tuple[str, ...]:
        """The fields *cond* reads, or () when it reads anything else."""
        names: Dict[str, None] = {}
        other = [False]

        def visit(x: Any) -> Any:
            if isinstance(x, (ast.CallExpression, ast.MemberAccessExpression,
                              ast.HierarchicalValueExpression)):
                other[0] = True
            elif isinstance(x, ast.NamedValueExpression):
                if x.symbol.kind == SymbolKind.ClassProperty \
                        and str(x.symbol.name) not in mine:
                    names[str(x.symbol.name)] = None
                elif x.symbol.kind not in (SymbolKind.Parameter,
                                           SymbolKind.EnumValue):
                    other[0] = True
            return VisitAction.Advance

        cond.visit(visit)
        return () if other[0] else tuple(names)

    def leaves(x: Any) -> bool:
        """Whether loop body *x* has a way out that does not wait for the
        same kind of field."""
        out = [False]

        def visit(y: Any) -> Any:
            if isinstance(y, ast.ConditionalStatement) and y.ifFalse is None \
                    and all(frozen(c.expr) for c in y.conditions):
                return VisitAction.Skip
            if isinstance(y, (ast.BreakStatement, ast.ReturnStatement,
                              ast.DisableStatement)):
                out[0] = True
            return VisitAction.Advance

        x.visit(visit)
        return out[0]

    def visit(x: Any) -> Any:
        if isinstance(x, (ast.WhileLoopStatement, ast.DoWhileLoopStatement,
                          ast.WaitStatement)):
            names = frozen(x.cond)
            wait = isinstance(x, ast.WaitStatement)
            if names and (wait or not leaves(x.body)):
                text = " ".join(str(x.cond.syntax).split())
                which = " or ".join(f"`{n}`" for n in names)
                found.append(Row(
                    "body", f"§6.6: {'waits for' if wait else 'loops while'} "
                    f"`{text}`, and the sequence itself never changes {which}: "
                    "the action does not end until another thread does. Start "
                    "it in the test instead, and list it under `skip`, or run "
                    "it from PSS only beside something that stops it",
                    loc_of(fe.source_manager, x.sourceRange.start),
                    severity="warning"))
                return VisitAction.Interrupt
        return VisitAction.Advance

    body_sub.body.visit(visit)
    return found[0] if found else None


def _settings(fe: Any, chain: List[Any], held: bool = False
              ) -> Tuple[Field, ...]:
    """The public fields that whoever starts the sequence is to set, as
    ``Field``s with a ``default``, an ``obj`` or a ``refusal``. A field the
    class writes itself is its own state, and is left out. *held*: the class
    is one of an object that a sequence holds; its own handles get no
    ``obj``."""
    props: Dict[str, Tuple[Any, Any]] = {}
    for cls in reversed(chain):
        for m in _own(cls, SymbolKind.ClassProperty):
            props.pop(str(m.name), None)
            props[str(m.name)] = (m, cls)
    mine = _own_writes(chain)
    results = {f.name for i in range(1, len(chain))
               for f in _outputs(fe, chain[i:], _find_sub(chain[i:], "body"))}
    inherited = {f.name for f in _settings(fe, chain[1:], held)
                 if f.refusal is None} if len(chain) > 1 else set()
    out: List[Field] = []
    for name, (m, cls) in props.items():
        if _rand_mode(m) is not None or name == "p_sequencer" \
                or m.visibility != ast.Visibility.Public \
                or ast.VariableFlags.Const in m.flags \
                or m.type.canonicalType.kind == SymbolKind.EventType:
            continue
        loc = loc_of(fe.source_manager, m.location)
        decls: Tuple[object, ...] = ()
        t = default = obj = None
        notes: Tuple[Row, ...] = ()
        if name in mine:
            if name not in inherited:
                continue
            why = f"{cls.name if len(chain) < 2 else chain[0].name} sets it " \
                "itself, so the value of the inherited action field is not used"
        elif m.lifetime == ast.VariableLifetime.Static:
            why = "it is static, one variable for all runs"
        elif name in results:
            why = "it is a result of the action it extends"
        else:
            obj = None if held else _object(fe, m.type.canonicalType)
            if obj is None:
                t, decls, notes, default, why = _setting(cls, m, loc)
            else:
                notes = (Row("type", f"§6.4: nothing sets the handle `{name}`: "
                             f"each run gets a new {m.type}, with the contents "
                             "that PSS chooses", loc, severity="info"),)
        out.append(Field(
            name=name, sv_type=str(m.type), declared_in=str(cls.lexicalPath),
            loc=loc, pss_type=t, pss_decls=decls, notes=notes, default=default,
            obj=obj,
            refusal=None if default is not None or obj is not None else Row(
                "type", f"§6.4: `{name}` cannot be set from PSS: {why}", loc,
                severity="warning")))
    return tuple(out)


def _object(fe: Any, t: Any) -> Optional[ObjClass]:
    """The contents of an object of type *t*, when the glue can create one and
    PSS has something to choose in it: a concrete user class, no component or
    sequence, registered with the factory, with a rand field that lifts."""
    if not t.isClass or t.isAbstract \
            or getattr(t, "genericClass", None) is not None \
            or _package_of(t) == UVM_PKG:
        return None
    uvm = {str(c.name) for c in _ancestors(t) if _package_of(c) == UVM_PKG}
    if "uvm_object" not in uvm or uvm & {"uvm_component", "uvm_sequence_base"} \
            or not any(str(m.name) == "type_id" for m in t):
        return None
    chain = list(_user_chain(t))
    fields = _rand_fields(fe, chain)
    if not any(f.pss_type is not None and not f.disabled and not f.hidden
               for f in fields):
        return None
    settings = _settings(fe, chain, held=True)
    return ObjClass(cls=str(t.lexicalPath),
                    loc=loc_of(fe.source_manager, t.location),
                    rand_fields=fields,
                    constraints=_constraints(fe, chain, fields, settings),
                    settings=settings)


def _setting(cls: Any, m: Any, loc: Any) -> Tuple[Any, ...]:
    """(PSS type, declarations, notes, default, "") of *m*, or no default and
    the reason."""
    def no(why: str) -> Tuple[Any, ...]:
        return None, (), (), None, why

    kind = m.type.canonicalType
    if kind.isClass:
        return no(f"it is a handle ({m.type}), and nothing else sets it; "
                  "set it in the sequence")
    tl = _lift(cls, m, loc)
    if not isinstance(tl.type, (ir.Bit, ir.Int, ir.EnumRef)):
        return no(f"its type ({m.type}) is not an integer or an enum")
    if (getattr(tl.type, "width", None) or 0) > 64:
        return no("it is wider than the 64 bits sv-api passes")
    if m.initializer is not None:
        cv = m.initializer.eval(ast.EvalContext(ast.ASTContext(
            m.parentScope, ast.LookupLocation.max)))
        v = cv.value if cv is not None else None
        if v is None:
            return no("its default is not a constant")
    else:
        v = m.type.defaultValue.value
    if v.hasUnknown:
        return no("its default has x or z bits; give it an initial value")
    n = int(v)
    if not isinstance(tl.type, ir.EnumRef):
        return tl.type, tl.decls, tl.notes, ir.Lit(n), ""
    enum = next(d for d in tl.decls if d.name == tl.type.name)
    item = next((i for i, x in enum.items if x == n), None)
    if item is None:
        return no(f"its default, {n}, is no item of {m.type}")
    return tl.type, tl.decls, tl.notes, ir.EnumItem(enum.name, item), ""

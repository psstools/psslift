"""SV field types -> PSS IR types (design §6.2, plan P1b.2).

``lift_type`` takes a pyslang type (a class property's ``type``) and returns
a ``TypeLift``: the ``ir`` type, the enum/struct declarations it uses, and
report rows, either notes (``warning``) or the refusal (``error``) that
says why the type has no PSS form. Every row is in category ``type`` and
its reason starts with ``§6.2``.

Rows of the §6.2 table, as pyslang shows them:

- 2-state unsigned integral (``bit``, ``bit[N]``, unsigned predefined) ->
  ``bit``/``bit[N]``; signed -> ``int[N]``; ``int`` -> ``int``.
- ``logic``/``reg``/``integer``: as above, with a 4-state note.
- enum -> ``EnumRef`` plus an ``EnumDecl`` with every item's value written
  out; named by the SV type name (P1b.4 resolves clashes between scopes).
- ``string`` -> ``string``, input only. SV itself rejects ``rand string``,
  so this row only ever applies to non-rand fields.
- packed struct -> ``StructRef`` plus a ``StructDecl`` of ``rand`` fields,
  each lifted by these rules.
- fixed-size unpacked array of the above -> ``Array``; one dimension only,
  as PSS arrays have one.
- everything else is refused: dynamic arrays, queues, associative arrays,
  class handles, ``real``, ``chandle``, ``event``, virtual interfaces,
  unions and unpacked structs.

Widths above 64 lift, with a note that pssc's C targets refuse them.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, List, Optional, Tuple, Union

from psslift.lift import ir
from psslift.loc import Loc
from psslift.report import Row

Decl = Union[ir.EnumDecl, ir.StructDecl]


@dataclass(frozen=True)
class TypeLift:
    type: Optional[ir.Type]          # None when refused
    decls: Tuple[Decl, ...] = ()     # in the order a writer must emit them
    notes: Tuple[Row, ...] = ()
    refusal: Optional[Row] = None


def lift_type(t: Any, loc: Optional[Loc] = None, anon: str = "anon") -> TypeLift:
    """Lift pyslang type *t*; rows carry *loc*. *anon* names an anonymous
    enum or struct (the caller passes ``<class>_<field>``)."""
    ctx = _Ctx(loc)
    pss = ctx.lift(t, anon)
    if ctx.refusal is not None:
        return TypeLift(None, notes=tuple(ctx.notes), refusal=ctx.refusal)
    return TypeLift(pss, tuple(ctx.decls), tuple(ctx.notes))


class _Ctx:
    def __init__(self, loc: Optional[Loc]):
        self.loc = loc
        self.decls: List[Decl] = []
        self.notes: List[Row] = []
        self.refusal: Optional[Row] = None

    def note(self, reason: str) -> None:
        row = Row("type", "§6.2: " + reason, self.loc, severity="warning")
        if row not in self.notes:
            self.notes.append(row)

    def refuse(self, reason: str) -> None:
        if self.refusal is None:
            self.refusal = Row("type", "§6.2: " + reason, self.loc)

    def lift(self, t: Any, anon: str) -> Optional[ir.Type]:
        c = t.canonicalType
        what = _spell(t)
        if c.isEnum:
            return self._enum(c, anon)
        if c.isStruct:
            if c.isUnpackedStruct:
                self.refuse(f"unpacked struct {what} has no PSS form")
                return None
            return self._struct(c, str(t.name) if t.isAlias else anon + "_s")
        if c.isPackedUnion or c.isUnpackedUnion or c.isTaggedUnion:
            self.refuse(f"union {what} has no PSS form")
            return None
        if c.isIntegral:
            return self._integral(c, what)
        if c.isString:
            self.note(f"string {what} is an input only: sv-api has no string return")
            return ir.Str()
        if c.isUnpackedArray:
            return self._array(c, what, anon)
        self.refuse(_refused(c, what))
        return None

    def _integral(self, c: Any, what: str) -> ir.Type:
        w = int(c.bitWidth)
        if c.isFourState:
            self.note(f"4-state {what} lifts as 2-state; the glue passes 2-state values")
        if w > 64:
            self.note(f"{what} is {w} bits wide: pssc's C targets refuse widths above 64")
        if c.isSigned:
            return ir.Int() if w == 32 else ir.Int(w)
        return ir.Bit() if w == 1 else ir.Bit(w)

    def _enum(self, c: Any, anon: str) -> ir.Type:
        name = str(c.name) or anon + "_e"
        items = tuple((str(v.name), int(v.value.value)) for v in c)
        self._declare(ir.EnumDecl(name, items))
        return ir.EnumRef(name)

    def _struct(self, c: Any, name: str) -> Optional[ir.Type]:
        fields = []
        for f in c:
            ft = self.lift(f.type, f"{name}_{f.name}")
            if ft is None:
                return None
            fields.append(ir.Field(str(f.name), ft, rand=True))
        self._declare(ir.StructDecl(name, tuple(fields)))
        return ir.StructRef(name)

    def _array(self, c: Any, what: str, anon: str) -> Optional[ir.Type]:
        if not c.hasFixedRange or c.isDynamicallySizedArray or c.isAssociativeArray:
            self.refuse(_refused(c, what))
            return None
        if c.arrayElementType.canonicalType.isUnpackedArray:
            self.refuse(f"{what} is a multi-dimensional unpacked array, which "
                        "has no PSS form; it is left to the bench")
            return None
        elem = self.lift(c.arrayElementType, anon)
        if elem is None:
            return None
        return ir.Array(elem, int(c.fixedRange.width))

    def _declare(self, d: Decl) -> None:
        if d not in self.decls:
            self.decls.append(d)


def _spell(t: Any) -> str:
    """*t* as SV spells it; pyslang writes unpacked dimensions as ``$[..]``."""
    return str(t).replace("$[", "[")


def _refused(c: Any, what: str) -> str:
    if c.isQueue:
        kind = "a queue"
    elif c.isAssociativeArray:
        kind = "an associative array"
    elif c.isDynamicallySizedArray or c.isUnpackedArray:
        kind = "a dynamic array"
    elif c.isClass:
        kind = "a class handle"
    elif c.isFloating:
        kind = "a real"
    elif c.isCHandle:
        kind = "a chandle"
    elif c.isEvent:
        kind = "an event"
    elif c.isVirtualInterface:
        kind = "a virtual interface"
    else:
        kind = "a type"
    return f"{what} is {kind}, which has no PSS form; it is left to the bench"

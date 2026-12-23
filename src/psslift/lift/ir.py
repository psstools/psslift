"""psslift.lift.ir: the small PSS IR the lifter builds and the writer prints.

Frozen dataclasses, no pyslang (tests/unit/test_layering.py), so writer
tests build it by hand. Collections are tuples so nodes hash. Order is kept
where PSS gives it meaning (fields, parameters, constraint items,
statements); the writer sorts the rest (lift/pss_writer.py).

Spellings pssparser accepts and the design text gets wrong (checked against
pssparser, P1b.1):

- ``dist`` is a directive, ``dist len in [1..2 := 3, 4 :/ 1];``, not the SV
  ``len dist {...}``.
- An import declared inside a component must be ``static``
  (``import target static function ...``); at file or package scope it
  need not be (``Import.static``).
- A ``string`` field cannot be ``rand`` (LRM 7.1); P1b.2/P1b.4 decide how a
  string input reaches the action.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Optional, Set, Tuple, Union

from psslift.loc import Loc


# --- Types ---------------------------------------------------------------

@dataclass(frozen=True)
class Bit:
    """``bit`` (width 1 when ``width`` is None) or ``bit[N]``."""
    width: Optional[int] = None


@dataclass(frozen=True)
class Int:
    """``int`` (32-bit signed when ``width`` is None) or ``int[N]``."""
    width: Optional[int] = None


@dataclass(frozen=True)
class Bool:
    """``bool``. pssparser requires Boolean operands for ``!``, ``&&``,
    ``||`` and a ``?:`` condition, so an SV integral used as a condition
    lifts as ``x != 0`` (P1b.3)."""


@dataclass(frozen=True)
class Str:
    """``string``."""


@dataclass(frozen=True)
class Chandle:
    """``chandle``: a handle from pss-uvm-pkg, a ``chandle`` in SV too."""


@dataclass(frozen=True)
class EnumRef:
    """A use of an enum type declared by an ``EnumDecl``."""
    name: str


@dataclass(frozen=True)
class StructRef:
    """A use of a struct type declared by a ``StructDecl``."""
    name: str


@dataclass(frozen=True)
class CompRef:
    """A use of a component type, for a sub-component instance field."""
    name: str


@dataclass(frozen=True)
class Array:
    """A fixed-size array; printed after the field name (``bit[8] d[4]``)."""
    elem: "Type"
    size: int


Type = Union[Bit, Int, Bool, Str, Chandle, EnumRef, StructRef, CompRef, Array]


# --- Expressions ---------------------------------------------------------

@dataclass(frozen=True)
class Lit:
    """An integer literal. ``width`` set prints a sized literal
    (``8'hff``); ``radix`` is ``"d"``, ``"h"`` or ``"b"``."""
    value: int
    width: Optional[int] = None
    radix: str = "d"


@dataclass(frozen=True)
class StrLit:
    value: str


@dataclass(frozen=True)
class Ref:
    """A name in scope: a field, an index variable, ``comp``."""
    name: str


@dataclass(frozen=True)
class EnumItem:
    """``<enum>::<item>``."""
    enum: str
    item: str


@dataclass(frozen=True)
class Member:
    """``base.name``."""
    base: "Expr"
    name: str


@dataclass(frozen=True)
class Index:
    """``base[index]``."""
    base: "Expr"
    index: "Expr"


@dataclass(frozen=True)
class Slice:
    """Part select ``base[hi:lo]``."""
    base: "Expr"
    hi: "Expr"
    lo: "Expr"


@dataclass(frozen=True)
class Unary:
    """``op operand``; ``op`` is one of ``! ~ - +``."""
    op: str
    operand: "Expr"


@dataclass(frozen=True)
class Binary:
    """``lhs op rhs``; ``op`` is a PSS binary operator (``&&``, ``==``,
    ``<<``, ``->`` is not one: use ``Implies``)."""
    op: str
    lhs: "Expr"
    rhs: "Expr"


@dataclass(frozen=True)
class Cond:
    """``cond ? then : else_``."""
    cond: "Expr"
    then: "Expr"
    else_: "Expr"


@dataclass(frozen=True)
class Cast:
    """``(type)expr``, for comparisons across widths (LRM 8.7)."""
    type: Type
    expr: "Expr"


@dataclass(frozen=True)
class Call:
    """``name(args)``."""
    name: str
    args: Tuple["Expr", ...] = ()


@dataclass(frozen=True)
class Range:
    """``lo..hi`` inside an ``In`` or ``Dist`` list."""
    lo: "Expr"
    hi: "Expr"


@dataclass(frozen=True)
class In:
    """``expr in [items]``; each item is an ``Expr`` or a ``Range``."""
    expr: "Expr"
    items: Tuple[Union["Expr", Range], ...]


Expr = Union[Lit, StrLit, Ref, EnumItem, Member, Index, Slice, Unary, Binary,
             Cond, Cast, Call, In]


# --- Constraints ---------------------------------------------------------

@dataclass(frozen=True)
class ExprC:
    """An expression constraint; ``soft`` prints ``soft expr;``."""
    expr: Expr
    soft: bool = False


@dataclass(frozen=True)
class DistItem:
    """One ``dist`` entry: ``value`` (an ``Expr`` or ``Range``) with an
    optional weight; ``per_range`` prints ``:/`` rather than ``:=``."""
    value: Union[Expr, Range]
    weight: Optional[Expr] = None
    per_range: bool = False


@dataclass(frozen=True)
class Dist:
    """``dist expr in [items];``."""
    expr: Expr
    items: Tuple[DistItem, ...]


@dataclass(frozen=True)
class Implies:
    """``cond -> body``; a body of one ``ExprC`` prints on one line."""
    cond: Expr
    body: Tuple["Constraint", ...]


@dataclass(frozen=True)
class IfElse:
    cond: Expr
    then: Tuple["Constraint", ...]
    else_: Tuple["Constraint", ...] = ()


@dataclass(frozen=True)
class Foreach:
    """``foreach (array[index]) { body }``."""
    array: Expr
    index: str
    body: Tuple["Constraint", ...]


@dataclass(frozen=True)
class Unique:
    """``unique {exprs};``."""
    exprs: Tuple[Expr, ...]


@dataclass(frozen=True)
class Residual:
    """An SV constraint item that did not lift, kept as a comment:
    ``// residual (file:line): <sv>``. ``reason`` is for the report and is
    not printed. ``reads`` names the fields of the class it mentions."""
    sv_text: str
    loc: Optional[Loc] = None
    reason: str = ""
    reads: Tuple[str, ...] = field(default=(), compare=False)


@dataclass(frozen=True)
class Comment:
    """A comment line among constraint items or statements (e.g. the note
    for a dropped ``solve before``)."""
    text: str


Constraint = Union[ExprC, Dist, Implies, IfElse, Foreach, Unique, Residual,
                   Comment]


def names(x: object) -> Set[str]:
    """The names that ``Ref``s and ``Residual``s anywhere in *x* mention."""
    if isinstance(x, Ref):
        return {x.name}
    if isinstance(x, Residual):
        return set(x.reads)
    if isinstance(x, tuple):
        return set().union(*(names(y) for y in x))
    if dataclasses.is_dataclass(x) and not isinstance(x, type):
        return set().union(*(names(getattr(x, f.name))
                             for f in dataclasses.fields(x)))
    return set()


@dataclass(frozen=True)
class ConstraintBlock:
    name: Optional[str]
    items: Tuple[Constraint, ...]


# --- Statements (exec bodies) --------------------------------------------

@dataclass(frozen=True)
class CallStmt:
    call: Call


@dataclass(frozen=True)
class Assign:
    lhs: Expr
    rhs: Expr


@dataclass(frozen=True)
class Local:
    """``type name = init;``: a variable of the exec body."""
    name: str
    type: Type
    init: Expr


Stmt = Union[CallStmt, Assign, Local, Comment]


@dataclass(frozen=True)
class Exec:
    """``exec <kind> { stmts }``; ``kind`` is ``body``, ``pre_solve``, ..."""
    kind: str
    stmts: Tuple[Stmt, ...]


# --- Declarations --------------------------------------------------------

@dataclass(frozen=True)
class Field:
    """An attribute; ``comment`` prints after it on the same line."""
    name: str
    type: Type
    rand: bool = False
    comment: Optional[str] = None


@dataclass(frozen=True)
class EnumDecl:
    """``enum name { A = 0, B }``; an item's value None prints no ``=``."""
    name: str
    items: Tuple[Tuple[str, Optional[int]], ...]


@dataclass(frozen=True)
class StructDecl:
    """``defaults`` print as ``constraint default <field> == <value>;``."""
    name: str
    fields: Tuple[Field, ...]
    constraints: Tuple[ConstraintBlock, ...] = ()
    defaults: Tuple[Tuple[str, Expr], ...] = ()
    comment: Optional[str] = None


@dataclass(frozen=True)
class Param:
    name: str
    type: Type


@dataclass(frozen=True)
class Import:
    """``import target [static ]function <ret|void> name(params);``.
    Inside a component ``static`` must be set (pssparser enforces it)."""
    name: str
    params: Tuple[Param, ...] = ()
    ret: Optional[Type] = None
    static: bool = False
    platform: str = "target"


# --- Activities (design §6.6) ---------------------------------------------
# A compound action's body. Each tuple of activity statements runs in order;
# the writer wraps a multi-statement branch of parallel/select/match in
# ``sequence { }``.

@dataclass(frozen=True)
class Traverse:
    """``do <action> [with { ... }];``: the anonymous traversal, the form
    pssc runs (P2.6), e.g. ``with { comp == this.comp.agent1; }``."""
    action: str
    with_: Tuple["Constraint", ...] = ()
    comment: Optional[str] = None


@dataclass(frozen=True)
class Parallel:
    """``parallel { }``; each branch is one statement or a sequence."""
    branches: Tuple[Tuple["Activity", ...], ...]


@dataclass(frozen=True)
class Repeat:
    """``repeat ([index :] count) { body }``."""
    count: Expr
    body: Tuple["Activity", ...]
    index: Optional[str] = None


@dataclass(frozen=True)
class ForeachA:
    """``foreach (array[index]) { body }``."""
    array: Expr
    index: str
    body: Tuple["Activity", ...]


@dataclass(frozen=True)
class IfA:
    """``if (cond) { then } [else { else_ }]``."""
    cond: Expr
    then: Tuple["Activity", ...]
    else_: Tuple["Activity", ...] = ()


@dataclass(frozen=True)
class MatchArm:
    """``[v, lo..hi]: body``; no values is ``default:``."""
    values: Tuple[Union[Expr, Range], ...]
    body: Tuple["Activity", ...]


@dataclass(frozen=True)
class Match:
    subject: Expr
    arms: Tuple[MatchArm, ...]


@dataclass(frozen=True)
class SelectBranch:
    """``[weight]: body`` (the bracket is the weight; a parenthesised
    expression would be a guard)."""
    body: Tuple["Activity", ...]
    weight: Optional[Expr] = None


@dataclass(frozen=True)
class Select:
    branches: Tuple[SelectBranch, ...]


Activity = Union[Traverse, Parallel, Repeat, ForeachA, IfA, Match, Select,
                 Comment]


@dataclass(frozen=True)
class Action:
    """``activity`` set makes it a compound action (design §6.6).
    ``defaults``: (field, value), each a ``constraint default f == v;``."""
    name: str
    extends: Optional[str] = None
    abstract: bool = False
    fields: Tuple[Field, ...] = ()
    constraints: Tuple[ConstraintBlock, ...] = ()
    execs: Tuple[Exec, ...] = ()
    comment: Optional[str] = None
    activity: Tuple[Activity, ...] = ()
    defaults: Tuple[Tuple[str, Expr], ...] = ()


@dataclass(frozen=True)
class Component:
    """``component name[ : extends] { ... }``."""
    name: str
    fields: Tuple[Field, ...] = ()
    imports: Tuple[Import, ...] = ()
    actions: Tuple[Action, ...] = ()
    comment: Optional[str] = None
    execs: Tuple[Exec, ...] = ()
    extends: Optional[str] = None


@dataclass(frozen=True)
class PssFile:
    """One generated ``.pss`` file. ``header`` lines print first as ``//``
    comments; keep them free of dates and versions so output is stable.
    ``uses`` names the packages imported whole (``import p::*;``)."""
    header: Tuple[str, ...] = ()
    enums: Tuple[EnumDecl, ...] = ()
    structs: Tuple[StructDecl, ...] = ()
    imports: Tuple[Import, ...] = ()
    components: Tuple[Component, ...] = ()
    uses: Tuple[str, ...] = ()

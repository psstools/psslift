"""SV constraint blocks -> PSS IR constraints (design §6.3, plan P1b.3).

``lift_block`` takes a bound ``ConstraintBlockSymbol`` and returns a
``BlockLift``: one ``ir`` constraint per SV item, either lifted or an
``ir.Residual`` that keeps the SV text and says why. The glue enforces the
whole SV block regardless, so a residual narrows what PSS can reason about,
never what is legal.

Rows of the §6.3 table, as slang binds them:

- ``ExpressionConstraint``: relational, equality, logical, ``?:``,
  arithmetic, bitwise, shifts, bit and part selects, array elements, struct
  members, enum items, ``inside`` (-> ``in``) and ``dist`` lift. Residual
  when an operand is a function call, a non-rand class member that is not
  a setting (``Field`` with a ``default``: an input of the action) or a
  ``const`` with a constant initializer (its value), a field
  whose type did not lift or that has ``rand_mode(0)``, a hierarchical
  reference, ``$``, a string, or an operator PSS lacks (``**``, ``~^``,
  ``>>>``, reductions, ``->`` and ``<->`` inside an expression). SV itself
  rejects ``===``/``!==`` in constraints.
- PSS ``!``, ``&&``, ``||``, ``?:`` and a constraint itself need ``bool``;
  an SV integral in that place lifts as ``x != 0`` (``!x`` as ``x == 0``).
- ``{a, b}`` lifts as its parts, cast to the width of the whole, shifted into
  place and joined with ``|``; its constant parts make one literal.
- ``a -> b``, ``if``/``else``, ``foreach`` (one dimension of a fixed array)
  lift when every item inside does; else the whole item is residual.
- ``unique {...}`` lifts unless an item is a part select.
- ``solve a before b`` is dropped, with a comment and a note.
- ``soft`` lifts as ``soft`` (``soft dist`` is residual).
- ``disable soft``, or ``<block>.constraint_mode(...)`` anywhere in the
  class or a user base: every item of the block is residual.

Types flow from the bound operands: slang widens both sides of a binary
operator to a common type; where two non-literal operands differ in width
or sign, the narrower ones get an explicit cast to that type (LRM 8.7).
Literals take no cast, so ``len inside {[1:16]}`` lifts to
``len in [1..16]``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple, Union

import pyslang.ast as ast
from pyslang.ast import SymbolKind, VisitAction

from psslift.lift import ir
from psslift.loc import Loc, loc_of
from psslift.model.types import lift_type
from psslift.report import Row

_BINARY = {
    "Add": "+", "Subtract": "-", "Multiply": "*", "Divide": "/", "Mod": "%",
    "BinaryAnd": "&", "BinaryOr": "|", "BinaryXor": "^",
    "Equality": "==", "Inequality": "!=",
    "GreaterThanEqual": ">=", "GreaterThan": ">",
    "LessThanEqual": "<=", "LessThan": "<",
    "LogicalAnd": "&&", "LogicalOr": "||",
    "LogicalShiftLeft": "<<", "LogicalShiftRight": ">>",
    "ArithmeticShiftLeft": "<<",
}
_COMPARE = {"==", "!=", ">=", ">", "<=", "<"}
_LOGICAL = {"&&", "||"}
#: Expressions whose PSS value fits the width of their SV type.
_SIMPLE = (ast.NamedValueExpression, ast.MemberAccessExpression,
           ast.ElementSelectExpression, ast.RangeSelectExpression,
           ast.ConversionExpression, ast.ConcatenationExpression)
_UNARY = {"Plus": "+", "Minus": "-", "BitwiseNot": "~", "LogicalNot": "!"}


@dataclass(frozen=True)
class BlockLift:
    items: Tuple[ir.Constraint, ...]
    notes: Tuple[Row, ...] = ()      # warning rows: dropped ``solve before``


class _Residual(Exception):
    """Raised inside an item; the item becomes ``ir.Residual(reason)``."""


def lift_block(block: Any, sm: Any, fields: Dict[str, Any],
               toggled: Set[str]) -> BlockLift:
    """Lift ``ConstraintBlockSymbol`` *block*. *sm* is the source manager;
    *fields* maps names to the class's ``RandField``s and settings; *toggled* names the
    blocks whose ``constraint_mode`` the class calls."""
    ctx = _Ctx(sm, fields)
    items = _items(block.constraints)
    whole = None
    if str(block.name) in toggled:
        whole = "§6.3: constraint_mode is called on this block; PSS has no " \
                "run-time toggling"
    elif any(c.kind.name == "DisableSoft" for c in items):
        whole = "§6.3: disable soft has no PSS form; the whole block stays SV"
    if whole is not None:
        return BlockLift(tuple(ctx.residual(c, whole) for c in items))
    return BlockLift(tuple(ctx.item(c) for c in items), tuple(ctx.notes))


def lift_expr(e: Any, sm: Any, fields: Dict[str, Any], *, as_: str = "number",
              iters: Iterable[str] = ()) -> Union[ir.Expr, ir.Range, ir.Residual]:
    """Expression *e* of a sequence body (design §6.6) by the §6.3 rules:
    ``as_`` is ``number``, ``cond`` (a PSS ``bool``) or ``member`` (a
    ``match`` label); *iters* are loop indices in scope. ``ir.Residual``
    when it does not lift."""
    ctx = _Ctx(sm, fields)
    ctx.iters.update(iters)
    try:
        return {"number": ctx.number, "cond": ctx.cond,
                "member": ctx.member}[as_](e)
    except _Residual as r:
        return ctx.residual(e, str(r))


def lift_items(c: Any, sm: Any, fields: Dict[str, Any], *,
               iters: Iterable[str] = ()) -> Tuple[ir.Constraint, ...]:
    """An inline ``with { }`` constraint *c*, over *fields* of the class
    it randomizes."""
    ctx = _Ctx(sm, fields)
    ctx.iters.update(iters)
    return tuple(ctx.item(x) for x in _items(c))


def toggled_blocks(body: Any) -> Set[str]:
    """Names ``b`` in ``b.constraint_mode(...)`` calls in statement *body*."""
    out: Set[str] = set()

    def visit(x: Any) -> Any:
        if (isinstance(x, ast.CallExpression) and x.isSystemCall
                and str(x.subroutineName) == "constraint_mode"):
            args = list(x.arguments)
            sym = getattr(args[0], "symbol", None) if args else None
            if sym is not None:                   # ArbitrarySymbolExpression
                out.add(str(sym.name))
        return VisitAction.Advance

    body.visit(visit)
    return out


def _items(c: Any) -> List[Any]:
    if c.kind.name == "List":
        out: List[Any] = []
        for x in c.list:
            out += _items(x)
        return out
    return [c]


def _text(syntax: Any) -> str:
    return " ".join(str(syntax).split()) if syntax is not None else ""


def _reads(c: Any) -> Tuple[str, ...]:
    """The class properties that constraint or expression *c* names."""
    out: Dict[str, None] = {}

    def visit(x: Any) -> Any:
        if isinstance(x, ast.NamedValueExpression) \
                and x.symbol.kind == SymbolKind.ClassProperty:
            out[str(x.symbol.name)] = None
        return VisitAction.Advance

    def walk(c: Any) -> None:
        if isinstance(c, ast.Expression):
            c.visit(visit)
            return
        for part in ("expr", "predicate", "arrayRef", "target", "body",
                     "ifBody", "elseBody"):
            x = getattr(c, part, None)
            if x is not None:
                walk(x)
        for x in (*getattr(c, "items", ()), *getattr(c, "list", ())):
            walk(x)

    walk(c)
    return tuple(out)


def _strip(e: Any) -> Any:
    """*e* without slang's implicit conversions."""
    while isinstance(e, ast.ConversionExpression) and e.isImplicit:
        e = e.operand
    return e


def _is_bool(e: Any) -> bool:
    """Whether *e* lifts to a PSS ``bool`` expression."""
    e = _strip(e)
    if isinstance(e, ast.BinaryExpression):
        return _BINARY.get(e.op.name) in _COMPARE | _LOGICAL
    if isinstance(e, ast.UnaryExpression):
        return e.op.name == "LogicalNot"
    return isinstance(e, ast.InsideExpression)


class _Ctx:
    def __init__(self, sm: Any, fields: Dict[str, Any]):
        self.sm = sm
        self.fields = fields
        self.notes: List[Row] = []
        self.iters: Set[str] = set()

    def loc(self, c: Any) -> Optional[Loc]:
        s = getattr(c, "syntax", None)
        if s is None:
            return None
        return loc_of(self.sm, s.sourceRange.start)

    def residual(self, c: Any, reason: str) -> ir.Residual:
        return ir.Residual(_text(c.syntax), self.loc(c), reason, _reads(c))

    # --- constraint items ------------------------------------------------

    def item(self, c: Any) -> ir.Constraint:
        try:
            return self._item(c)
        except _Residual as r:
            return self.residual(c, str(r))

    def _body(self, c: Any) -> Tuple[ir.Constraint, ...]:
        return tuple(self._item(x) for x in _items(c))

    def _item(self, c: Any) -> ir.Constraint:
        k = c.kind.name
        if k == "Expression":
            e = _strip(c.expr)
            if isinstance(e, ast.DistExpression):
                if c.isSoft:
                    raise _Residual("§6.3: soft dist has no PSS form")
                return self.dist(e)
            return ir.ExprC(self.cond(c.expr), soft=bool(c.isSoft))
        if k == "Implication":
            return ir.Implies(self.cond(c.predicate), self._body(c.body))
        if k == "Conditional":
            els = self._body(c.elseBody) if c.elseBody is not None else ()
            return ir.IfElse(self.cond(c.predicate), self._body(c.ifBody), els)
        if k == "Foreach":
            return self.foreach(c)
        if k == "Uniqueness":
            exprs = []
            for x in c.items:
                if isinstance(_strip(x), ast.RangeSelectExpression):
                    raise _Residual("§6.3: unique over a slice is not "
                                    "enforced by pssc (CS.25)")
                exprs.append(self.expr(x))
            return ir.Unique(tuple(exprs))
        if k == "SolveBefore":
            text = _text(c.syntax).rstrip(";")
            self.notes.append(Row(
                "constraint", f"§6.3: `{text}` dropped: pssc's solver does "
                "not need solve order for correctness", self.loc(c),
                severity="warning"))
            return ir.Comment(f"dropped: {text}")
        raise _Residual(f"§6.3: {k} constraint has no PSS form")

    def foreach(self, c: Any) -> ir.Foreach:
        dims = list(c.loopDims)
        if len(dims) != 1 or dims[0].loopVar is None:
            raise _Residual("§6.3: foreach over more than one dimension")
        arr = self.expr(c.arrayRef)
        t = _strip(c.arrayRef).type.canonicalType
        if not t.hasFixedRange:
            raise _Residual("§6.3: foreach over an array that is not "
                            "fixed-size")
        var = str(dims[0].loopVar.name)
        self.iters.add(var)
        try:
            body = self._body(c.body)
        finally:
            self.iters.discard(var)
        return ir.Foreach(arr, var, body)

    def dist(self, e: Any) -> ir.Dist:
        items = []
        for it in e.items:
            w = None
            per_range = False
            if it.weight is not None:
                w = self.expr(it.weight.expr)
                if not isinstance(w, ir.Lit):
                    raise _Residual("§6.3: dist weight is not a constant")
                per_range = it.weight.kind.name == "PerRange"
            items.append(ir.DistItem(self.member(it.value), w, per_range))
        return ir.Dist(self.expr(e.left), tuple(items))

    # --- expressions -----------------------------------------------------

    def cond(self, e: Any) -> ir.Expr:
        """*e* as a PSS ``bool``."""
        x = self.expr(e)
        if _is_bool(e):
            return x
        return ir.Binary("!=", x, ir.Lit(0))

    def member(self, e: Any) -> Any:
        """An ``inside``/``dist`` list element: a constant, a rand field, or
        a range of those."""
        e = _strip(e)
        if isinstance(e, ast.ValueRangeExpression):
            return ir.Range(self.member(e.left), self.member(e.right))
        x = self.expr(e)
        if not isinstance(x, (ir.Lit, ir.EnumItem, ir.Ref)):
            raise _Residual(f"§6.3: `{_text(e.syntax)}` in a set is not a "
                            "constant or rand field")
        return x

    def expr(self, e: Any) -> ir.Expr:
        if e.hasHierarchicalReference:
            raise _Residual("§6.3: hierarchical reference")
        e = _strip(e)
        if isinstance(e, ast.ConversionExpression):
            t = lift_type(e.type)
            if t.type is None:
                raise _Residual(f"§6.3: cast to `{e.type}`")
            return ir.Cast(t.type, self.expr(e.operand))
        if isinstance(e, ast.IntegerLiteral):
            return self.literal(e)
        if isinstance(e, ast.NamedValueExpression):
            return self.named(e)
        if isinstance(e, ast.ElementSelectExpression):
            return ir.Index(self.selected(e.value), self.expr(e.selector))
        if isinstance(e, ast.RangeSelectExpression):
            if e.selectionKind.name != "Simple":
                raise _Residual("§6.3: indexed part select (+: / -:)")
            return ir.Slice(self.selected(e.value), self.expr(e.left),
                            self.expr(e.right))
        if isinstance(e, ast.MemberAccessExpression):
            return ir.Member(self.expr(e.value), str(e.member.name))
        if isinstance(e, ast.UnaryExpression):
            return self.unary(e)
        if isinstance(e, ast.BinaryExpression):
            return self.binary(e)
        if isinstance(e, ast.ConditionalExpression):
            conds = list(e.conditions)
            if len(conds) != 1 or conds[0].pattern is not None:
                raise _Residual("§6.3: ?: with a pattern condition")
            return ir.Cond(self.cond(conds[0].expr), self.number(e.left),
                           self.number(e.right))
        if isinstance(e, ast.ConcatenationExpression):
            return self.concat(e)
        if isinstance(e, ast.InsideExpression):
            return ir.In(self.expr(e.left),
                         tuple(self.member(r) for r in e.rangeList))
        if isinstance(e, ast.CallExpression):
            raise _Residual(f"§6.3: call to `{e.subroutineName}`")
        if isinstance(e, ast.UnboundedLiteral):
            raise _Residual("§6.3: `$` has no PSS form here")
        if isinstance(e, ast.StringLiteral):
            raise _Residual("§6.3: string operand")
        raise _Residual(f"§6.3: {e.kind.name} expression has no PSS form")

    def selected(self, e: Any) -> ir.Expr:
        """*e*, of which a bit, a part or an element is selected."""
        x = self.expr(e)
        if isinstance(x, ir.Lit):
            raise _Residual("§6.3: select of a constant has no PSS form")
        return x

    def number(self, e: Any) -> ir.Expr:
        """*e* where PSS wants a number: a comparison there is residual."""
        if _is_bool(e):
            raise _Residual("§6.3: a condition used as a number")
        return self.expr(e)

    def concat(self, e: Any) -> ir.Expr:
        """``{a, b}`` as ``(bit[W])a << <width of b> | (bit[W])b``."""
        if not e.type.isIntegral:
            raise _Residual("§6.3: concatenation that is not a packed value")
        width = shift = int(e.type.bitWidth)
        if width > 64:
            raise _Residual("§6.3: concatenation wider than 64 bits")
        whole = ir.Bit(width)
        const, out = 0, None
        for p in e.operands:
            own = int(p.type.bitWidth)
            shift -= own
            if not isinstance(lift_type(p.type).type,
                              (ir.Bit, ir.Int, ir.EnumRef)):
                raise _Residual(f"§6.3: `{_text(p.syntax)}` in a "
                                "concatenation is not an integer or an enum")
            x = self.number(p)
            if isinstance(x, ir.Lit):
                const |= (x.value & ((1 << own) - 1)) << shift
                continue
            # No sign extension, and no carry out of the part's own width.
            if own < width and (p.type.isSigned
                                or not isinstance(_strip(p), _SIMPLE)):
                x = ir.Cast(ir.Bit(own), x)
            x = ir.Cast(whole, x)
            if shift:
                x = ir.Binary("<<", x, ir.Lit(shift))
            out = x if out is None else ir.Binary("|", out, x)
        if out is None:
            return ir.Lit(const, width, "h")
        return ir.Binary("|", out, ir.Lit(const, width, "h")) if const else out

    def literal(self, e: Any) -> ir.Lit:
        v = int(e.value)
        if e.isDeclaredUnsized:
            return ir.Lit(v)
        text = str(e.syntax).strip().lower() if e.syntax is not None else ""
        radix = "b" if "'b" in text or "'sb" in text else \
            "d" if "'d" in text or "'sd" in text else "h"
        return ir.Lit(v, int(e.type.bitWidth), radix)

    def named(self, e: Any) -> ir.Expr:
        sym = e.symbol
        name = str(sym.name)
        if sym.kind in (SymbolKind.Iterator, SymbolKind.Variable) \
                and name in self.iters:
            return ir.Ref(name)
        if sym.kind == SymbolKind.EnumValue:
            enum = str(e.type.canonicalType.name)
            if not enum:
                raise _Residual(f"§6.3: item `{name}` of an anonymous enum")
            return ir.EnumItem(enum, name)
        if sym.kind == SymbolKind.Parameter:
            try:
                return ir.Lit(int(sym.value.value))
            except (AttributeError, TypeError, ValueError):
                raise _Residual(f"§6.3: parameter `{name}` is not an "
                                "integer") from None
        if sym.kind == SymbolKind.ClassProperty:
            f = self.fields.get(name)
            if f is None and ast.VariableFlags.Const in sym.flags:
                return self.constant(sym)
            if f is None:
                raise _Residual(f"§6.3: reads non-rand member `{name}`")
            if f.refusal is not None:
                raise _Residual(f"§6.3: field `{name}` has no PSS type")
            if getattr(f, "disabled", False):     # a setting has none
                raise _Residual(f"§6.3: field `{name}` has rand_mode(0)")
            if str(e.type).startswith("string"):
                raise _Residual("§6.3: string operand")
            return ir.Ref(name)
        raise _Residual(f"§6.3: `{name}` is not a rand field of the class")

    def constant(self, sym: Any) -> ir.Expr:
        """The value of the ``const`` class member *sym*."""
        cv = None
        if sym.initializer is not None:
            cv = sym.initializer.eval(ast.EvalContext(ast.ASTContext(
                sym.parentScope, ast.LookupLocation.max)))
        t = sym.type.canonicalType
        v = getattr(cv, "value", None)
        if v is None or not t.isIntegral or v.hasUnknown:
            raise _Residual(f"§6.3: the value of const member `{sym.name}` is "
                            "not a constant integer before the run")
        if not t.isEnum:
            return ir.Lit(int(v))
        item = next((str(i.name) for i in t if int(i.value.value) == int(v)),
                    None)
        if item is None or not str(t.name):
            raise _Residual(f"§6.3: const member `{sym.name}` is no item of a "
                            "named enum")
        return ir.EnumItem(str(t.name), item)

    def unary(self, e: Any) -> ir.Expr:
        op = _UNARY.get(e.op.name)
        if op is None:
            raise _Residual(f"§6.3: unary {e.op.name} has no PSS form")
        if op == "!":
            if _is_bool(e.operand):
                return ir.Unary("!", self.expr(e.operand))
            return ir.Binary("==", self.expr(e.operand), ir.Lit(0))
        return ir.Unary(op, self.number(e.operand))

    def binary(self, e: Any) -> ir.Expr:
        op = _BINARY.get(e.op.name)
        if op is None:
            raise _Residual(f"§6.3: operator {e.op.name} has no PSS form")
        if op in _LOGICAL:
            return ir.Binary(op, self.cond(e.left), self.cond(e.right))
        lhs, rhs = self.number(e.left), self.number(e.right)
        if op in ("<<", ">>"):
            return ir.Binary(op, lhs, rhs)
        return ir.Binary(op, self.widen(e.left, lhs, e.right),
                         self.widen(e.right, rhs, e.left))

    def widen(self, e: Any, x: ir.Expr, other: Any) -> ir.Expr:
        """Cast lifted operand *x* of bound *e* to the type slang widened it
        to, when it and the *other* operand are non-literals of differing
        width or sign."""
        if not isinstance(e, ast.ConversionExpression) or not e.isImplicit:
            return x
        inner, peer = _strip(e), _strip(other)
        if _is_lit(inner) or _is_lit(peer):
            return x
        if _same(inner.type, peer.type) or _same(inner.type, e.type):
            return x
        t = lift_type(e.type).type
        return ir.Cast(t, x) if t is not None else x


def _is_lit(e: Any) -> bool:
    """A literal, possibly negated, a parameter or a const member: PSS sizes these from
    context, so they take no cast."""
    if isinstance(e, ast.UnaryExpression) and e.op.name in ("Minus", "Plus"):
        e = _strip(e.operand)
    if isinstance(e, ast.NamedValueExpression):
        return e.symbol.kind == SymbolKind.Parameter or (
            e.symbol.kind == SymbolKind.ClassProperty
            and ast.VariableFlags.Const in e.symbol.flags)
    return isinstance(e, ast.IntegerLiteral)


def _same(a: Any, b: Any) -> bool:
    return (a.isIntegral and b.isIntegral and a.bitWidth == b.bitWidth
            and a.isSigned == b.isSigned)

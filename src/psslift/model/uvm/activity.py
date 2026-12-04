"""A compound body's activity tree -> pyslang-free activity (design §6.6,
plan P3a.4b).

``build(sm, nodes, fields, seq_fields)`` maps the walker nodes of a body
that ``bodies.classify`` found compound to ``ir`` activity nodes, with a
``model.Start`` for each sequence start (its sequencer is resolved later,
``seqr.resolve``):

- SEQUENCE -> ``Start`` (inline ``with`` over the started class's fields,
  then the compound's own);
- FORK ``join`` -> ``ir.Parallel``, one branch per arm;
- LOOP ``repeat`` -> ``ir.Repeat``; ``foreach`` over one dimension ->
  ``ir.ForeachA``; ``for (int i = 0; i < N; i++)`` -> ``ir.Repeat(i: N)``;
- DECISION ``if`` -> ``ir.IfA``; ``case`` -> ``ir.Match``;
- RANDCASE -> ``ir.Select`` with the weights;
- an OTHER ``decl`` is dropped.

Expressions lift by the §6.3 rules over the compound's own rand fields
(``model/constraints.py``). The first one that does not, or a ``for``
loop of another shape, is a ``Refusal``; the sequence then stays a leaf.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

import pyslang.ast as ast

from psslift.lift import ir
from psslift.loc import Loc
from psslift.model import Start
from psslift.model.constraints import lift_expr, lift_items
from psslift.model.uvm.walker import Node, NodeKind


class Refusal(Exception):
    def __init__(self, why: str, loc: Optional[Loc]):
        super().__init__(why)
        self.why = why
        self.loc = loc


class Built(NamedTuple):
    activity: Tuple[Any, ...]
    refusal: Optional[Refusal]


def build(sm: Any, nodes: Tuple[Node, ...], fields: Dict[str, Any],
          seq_fields: Callable[[Any], Dict[str, Any]]) -> Built:
    """The activity of *nodes*; *fields* are the compound's rand fields by
    name, *seq_fields* those of a started class (by its slang type)."""
    try:
        return Built(_Builder(sm, fields, seq_fields).seq(nodes, ()), None)
    except Refusal as r:
        return Built((), r)


class _Builder:
    def __init__(self, sm: Any, fields: Dict[str, Any],
                 seq_fields: Callable[[Any], Dict[str, Any]]):
        self.sm = sm
        self.fields = fields
        self.seq_fields = seq_fields

    def expr(self, e: Any, n: Node, iters: Tuple[str, ...],
             as_: str = "number") -> Any:
        x = lift_expr(e, self.sm, self.fields, as_=as_, iters=iters)
        if isinstance(x, ir.Residual):
            raise Refusal(f"`{x.sv_text}`: {x.reason}", x.loc or n.loc)
        return x

    def seq(self, nodes: Tuple[Node, ...], it: Tuple[str, ...]) -> Tuple[Any, ...]:
        out: List[Any] = []
        for n in nodes:
            a = self.node(n, it)
            if a is not None:
                out.append(a)
        return tuple(out)

    def node(self, n: Node, it: Tuple[str, ...]) -> Any:
        k = n.kind
        if k is NodeKind.SEQUENCE:
            return self.start(n, it)
        if k is NodeKind.FORK:
            return ir.Parallel(tuple(self.seq(b.children, it)
                                     for b in n.children))
        if k is NodeKind.LOOP:
            return self.loop(n, it)
        if k is NodeKind.DECISION and n.name == "if":
            then = n.children[0]
            return ir.IfA(self.expr(then.expr, n, it, "cond"),
                          self.seq(then.children, it),
                          self.seq(n.children[1].children, it)
                          if len(n.children) > 1 else ())
        if k is NodeKind.DECISION:
            return ir.Match(self.expr(n.expr, n, it), tuple(
                ir.MatchArm(tuple(self.expr(v, b, it, "member")
                                  for v in b.labels),
                            self.seq(b.children, it))
                for b in n.children))
        if k is NodeKind.RANDCASE:
            return ir.Select(tuple(
                ir.SelectBranch(self.seq(b.children, it), ir.Lit(b.weight))
                for b in n.children))
        if k is NodeKind.OTHER and n.name == "decl":
            return None
        raise Refusal(f"{k.value} node outside the activities table", n.loc)

    def start(self, n: Node, it: Tuple[str, ...]) -> Start:
        with_: Tuple[Any, ...] = ()
        if n.constraints is not None:
            # As in SV and PSS, a name is the started class's field first,
            # then the compound's own.
            fields = dict(self.fields)
            if n.cls_type is not None:
                fields.update(self.seq_fields(n.cls_type))
            with_ = lift_items(n.constraints, self.sm, fields, iters=it)
            res = next((c for c in with_ if isinstance(c, ir.Residual)), None)
            if res is not None:
                raise Refusal(f"inline constraint `{res.sv_text}`: "
                              f"{res.reason}", res.loc or n.loc)
        return Start(n.cls or "", n.target, with_, n.loc)

    def loop(self, n: Node, it: Tuple[str, ...]) -> Any:
        sv = n.sv
        if n.loop == "repeat":
            return ir.Repeat(self.expr(n.expr, n, it),
                             self.seq(n.children, it))
        if n.loop == "foreach":
            dims = list(sv.loopDims)
            if len(dims) != 1 or dims[0].loopVar is None:
                raise Refusal("a foreach over more than one dimension", n.loc)
            var = str(dims[0].loopVar.name)
            return ir.ForeachA(self.expr(sv.arrayRef, n, it), var,
                               self.seq(n.children, it + (var,)))
        if n.loop == "for":
            var, count = self.for_count(sv, n, it)
            return ir.Repeat(count, self.seq(n.children, it + (var,)), var)
        raise Refusal(f"a {n.loop} loop", n.loc)

    def for_count(self, sv: Any, n: Node, it: Tuple[str, ...]) -> Tuple[str, Any]:
        """``i`` and ``N`` of ``for (int i = 0; i < N; i++)``."""
        why = "a for loop that is not `for (int i = 0; i < N; i++)`"
        vars_ = list(sv.loopVars)
        steps = list(sv.steps)
        if len(vars_) != 1 or len(steps) != 1 or sv.stopExpr is None:
            raise Refusal(why, n.loc)
        v = vars_[0]
        init = _strip(v.initializer) if v.initializer is not None else None
        if not (isinstance(init, ast.IntegerLiteral) and int(init.value) == 0):
            raise Refusal(why, n.loc)
        stop = _strip(sv.stopExpr)
        if not (isinstance(stop, ast.BinaryExpression)
                and stop.op.name == "LessThan" and _is_var(stop.left, v)):
            raise Refusal(why, n.loc)
        step = _strip(steps[0])
        if not (isinstance(step, ast.UnaryExpression)
                and step.op.name in ("Preincrement", "Postincrement")
                and _is_var(step.operand, v)):
            raise Refusal(why, n.loc)
        return str(v.name), self.expr(stop.right, n, it)


def _strip(e: Any) -> Any:
    while isinstance(e, ast.ConversionExpression):
        e = e.operand
    return e


def _is_var(e: Any, v: Any) -> bool:
    e = _strip(e)
    return isinstance(e, ast.NamedValueExpression) \
        and str(e.symbol.name) == str(v.name)

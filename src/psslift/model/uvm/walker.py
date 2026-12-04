"""Sequence body walker: a ``body`` task as an activity tree (plan P3a).

``walk(fe, body)`` turns the bound statements of a ``body`` task into a
tuple of ``Node``. Each node has a kind (``NodeKind``), the ``Loc`` of its
statement (``loc.macro`` names the macro the user wrote, if any) and the
fields its kind uses:

- SEQUENCE / ITEM: a sub-sequence started or an item sent. Found from
  `` `uvm_do* ``/`` `uvm_send* ``/`` `uvm_rand_send* ``/`` `uvm_create* ``
  by macro provenance (the whole expansion is one node; the static type of
  its first argument tells a sequence from an item), from ``x.start(...)``,
  and from ``start_item``/``finish_item``. ``subject`` is the variable,
  ``cls`` its class, ``target`` the sequencer as a member path
  (``p_sequencer.seqr1``; ``None`` for the own sequencer or a path that is
  not a plain member chain, ``target_sv`` then holds the expression) and
  ``constraints`` the inline ``randomize() with`` constraint.
- FORK: ``join`` is ``all``/``any``/``none``; one BRANCH per forked
  statement.
- LOOP: ``loop`` is ``repeat``/``for``/``foreach``/``while``/``do_while``/
  ``forever``; ``expr`` the count, condition or array; children the body.
- DECISION: ``name`` is ``if`` or ``case``; one BRANCH per arm (``expr``
  the condition or case expression, ``labels`` the case items; an ``else``
  or ``default`` arm has neither).
- RANDCASE: one BRANCH per arm, ``weight`` its constant weight (``None``
  when not constant) and ``expr`` the weight expression.
- DELAY (``#d``), WAIT (``@``, ``wait``, ``wait fork``, ``get_response``),
  OBJECTION (``raise_/drop_objection``), CONFIG (``uvm_config_db`` /
  ``uvm_resource_db``), CALL (a task call, ``name`` the task) and OTHER
  (anything else: assignments, functions; any other `` `uvm_* `` macro,
  such as a message, is one OTHER named after it).

Sequential blocks are flattened into their parent; declarations without an
initializer and empty statements give no node. ``sv`` keeps the slang
statement for later steps.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Iterator, List, Optional, Tuple

import pyslang.ast as ast
from pyslang.ast import StatementBlockKind, TimingControlKind, VisitAction

from psslift.loc import Loc, loc_of
from psslift.model.uvm.classes import UVM_PKG, _ancestors, _package_of


class NodeKind(str, Enum):
    SEQUENCE = "sequence"
    ITEM = "item"
    FORK = "fork"
    LOOP = "loop"
    DECISION = "decision"
    BRANCH = "branch"
    RANDCASE = "randcase"
    DELAY = "delay"
    WAIT = "wait"
    OBJECTION = "objection"
    CALL = "call"
    CONFIG = "config"
    OTHER = "other"


#: Macros whose whole expansion is one sequence or item start.
SEQ_MACROS = ("uvm_do", "uvm_send", "uvm_rand_send", "uvm_create")

_ITEM_CALLS = ("start_item", "finish_item")
_OBJECTION_CALLS = ("raise_objection", "drop_objection")
_WAIT_CALLS = ("get_response",)
_CONFIG_CLASSES = ("uvm_config_db", "uvm_resource_db")
_JOINS = {StatementBlockKind.JoinAll: "all", StatementBlockKind.JoinAny: "any",
          StatementBlockKind.JoinNone: "none"}
_DELAYS = (TimingControlKind.Delay, TimingControlKind.Delay3,
           TimingControlKind.OneStepDelay, TimingControlKind.CycleDelay)
_LOOPS = (
    (ast.RepeatLoopStatement, "repeat", "count"),
    (ast.ForLoopStatement, "for", "stopExpr"),
    (ast.ForeachLoopStatement, "foreach", "arrayRef"),
    (ast.WhileLoopStatement, "while", "cond"),
    (ast.DoWhileLoopStatement, "do_while", "cond"),
    (ast.ForeverLoopStatement, "forever", None),
)


@dataclass(frozen=True)
class Node:
    kind: NodeKind
    loc: Optional[Loc]
    children: Tuple["Node", ...] = ()
    name: Optional[str] = None        # call/macro/statement name
    subject: Optional[str] = None     # SEQUENCE/ITEM: the variable started
    cls: Optional[str] = None         # SEQUENCE/ITEM: its class
    cls_type: Any = None              # SEQUENCE: its slang class type
    target: Optional[str] = None      # SEQUENCE: sequencer member path
    target_sv: Any = None             # SEQUENCE: sequencer expression
    constraints: Any = None           # SEQUENCE/ITEM: inline constraint
    join: Optional[str] = None        # FORK
    loop: Optional[str] = None        # LOOP
    expr: Any = None                  # LOOP/BRANCH/RANDCASE arm expression
    labels: Tuple[Any, ...] = ()      # BRANCH of a case
    weight: Optional[int] = None      # BRANCH of a randcase
    sv: Any = None                    # the slang statement

    def iter(self) -> Iterator["Node"]:
        """This node, then every node below it, depth first."""
        yield self
        for c in self.children:
            yield from c.iter()


def walk(fe: Any, body: Any) -> Tuple[Node, ...]:
    """The activity tree of *body*: a subroutine symbol or a statement."""
    stmt = body.body if hasattr(body, "isVirtual") else body
    return tuple(_Walker(fe.source_manager).stmts(stmt))


def iter_nodes(nodes: Tuple[Node, ...]) -> Iterator[Node]:
    for n in nodes:
        yield from n.iter()


class _Walker:
    def __init__(self, sm: Any) -> None:
        self.sm = sm

    def loc(self, x: Any) -> Optional[Loc]:
        return loc_of(self.sm, x.sourceRange.start)

    def stmts(self, s: Any) -> List[Node]:
        """Nodes for *s*, a sequential block flattened."""
        if s is None or isinstance(s, ast.EmptyStatement):
            return []
        if isinstance(s, ast.StatementList):
            return [n for x in s.list for n in self.stmts(x)]
        loc = self.loc(s)
        if loc is not None and loc.macro and loc.macro.startswith(SEQ_MACROS):
            return [self.seq_macro(s, loc)]
        if loc is not None and loc.macro and loc.macro.startswith("uvm_"):
            return [Node(NodeKind.OTHER, loc, name=loc.macro, sv=s)]
        if isinstance(s, ast.BlockStatement):
            join = _JOINS.get(s.blockKind)
            if join is None:
                return self.stmts(s.body)
            arms = (list(s.body.list) if isinstance(s.body, ast.StatementList)
                    else [s.body])
            return [Node(NodeKind.FORK, loc, join=join, sv=s, children=tuple(
                Node(NodeKind.BRANCH, self.loc(a), tuple(self.stmts(a)), sv=a)
                for a in arms))]
        if isinstance(s, ast.VariableDeclStatement):
            if s.symbol.initializer is None:
                return []
            return [Node(NodeKind.OTHER, loc, name="decl", sv=s)]
        for typ, name, attr in _LOOPS:
            if isinstance(s, typ):
                return [Node(NodeKind.LOOP, loc, tuple(self.stmts(s.body)),
                             loop=name, expr=getattr(s, attr) if attr else None,
                             sv=s)]
        if isinstance(s, ast.ConditionalStatement):
            arms = [Node(NodeKind.BRANCH, self.loc(s.ifTrue),
                         tuple(self.stmts(s.ifTrue)),
                         expr=s.conditions[0].expr, sv=s.ifTrue)]
            if s.ifFalse is not None:
                arms.append(Node(NodeKind.BRANCH, self.loc(s.ifFalse),
                                 tuple(self.stmts(s.ifFalse)), sv=s.ifFalse))
            return [Node(NodeKind.DECISION, loc, tuple(arms), name="if", sv=s)]
        if isinstance(s, ast.CaseStatement):
            arms = [Node(NodeKind.BRANCH, self.loc(g.stmt), tuple(self.stmts(g.stmt)),
                         labels=tuple(g.expressions), sv=g.stmt) for g in s.items]
            if s.defaultCase is not None:
                arms.append(Node(NodeKind.BRANCH, self.loc(s.defaultCase),
                                 tuple(self.stmts(s.defaultCase)),
                                 sv=s.defaultCase))
            return [Node(NodeKind.DECISION, loc, tuple(arms), name="case",
                         expr=s.expr, sv=s)]
        if isinstance(s, ast.RandCaseStatement):
            return [Node(NodeKind.RANDCASE, loc, sv=s, children=tuple(
                Node(NodeKind.BRANCH, self.loc(it.stmt), tuple(self.stmts(it.stmt)),
                     expr=it.expr, weight=_const_int(it.expr), sv=it.stmt)
                for it in s.items))]
        if isinstance(s, ast.TimedStatement):
            kind = (NodeKind.DELAY if s.timing.kind in _DELAYS
                    else NodeKind.WAIT)
            return [Node(kind, loc, name=str(s.timing.kind).rsplit(".", 1)[-1],
                         expr=s.timing, sv=s)] + self.stmts(s.stmt)
        if isinstance(s, (ast.WaitStatement, ast.WaitForkStatement,
                          ast.WaitOrderStatement)):
            return [Node(NodeKind.WAIT, loc, name=type(s).__name__, sv=s)]
        if isinstance(s, ast.ExpressionStatement) and isinstance(
                s.expr, ast.CallExpression):
            return [self.call(s, s.expr, loc)]
        return [Node(NodeKind.OTHER, loc, name=type(s).__name__, sv=s)]

    def call(self, s: Any, c: Any, loc: Optional[Loc]) -> Node:
        name = str(c.subroutineName)
        if name == "start" and not c.isSystemCall and c.thisClass is not None \
                and _is_sequence(c.thisClass.type):
            args = list(c.arguments)
            target, target_sv = _target(args[0] if args else None)
            return Node(NodeKind.SEQUENCE, loc, name=name,
                        subject=_path(c.thisClass),
                        cls=_class_name(c.thisClass.type),
                        cls_type=c.thisClass.type.canonicalType, target=target,
                        target_sv=target_sv, sv=s)
        if name in _ITEM_CALLS:
            args = list(c.arguments)
            subj = _strip(args[0]) if args else None
            return Node(NodeKind.ITEM, loc, name=name,
                        subject=_path(subj) if subj is not None else None,
                        cls=_class_name(subj.type) if subj is not None else None,
                        sv=s)
        if name in _OBJECTION_CALLS:
            return Node(NodeKind.OBJECTION, loc, name=name, sv=s)
        if name in _WAIT_CALLS:
            return Node(NodeKind.WAIT, loc, name=name, sv=s)
        sub = None if c.isSystemCall else c.subroutine
        owner = str(sub.lexicalPath) if sub is not None else ""
        if any(f"{k}" in owner for k in _CONFIG_CLASSES):
            return Node(NodeKind.CONFIG, loc, name=name, sv=s)
        if sub is not None and "Task" in str(sub.subroutineKind):
            return Node(NodeKind.CALL, loc, name=name, sv=s)
        return Node(NodeKind.OTHER, loc, name=name, sv=s)

    def seq_macro(self, s: Any, loc: Loc) -> Node:
        """One node for a `` `uvm_do* ``-family expansion."""
        subject = target_sv = cons = None
        has_target = False

        def visit(x: Any) -> Any:
            nonlocal subject, target_sv, cons, has_target
            if not isinstance(x, ast.CallExpression):
                return VisitAction.Advance
            name = str(x.subroutineName)
            args = list(x.arguments)
            if name == "create_item" and len(args) >= 2 and not has_target:
                has_target, target_sv = True, _strip(args[1])
            elif name in ("get_type", "is_item") and subject is None \
                    and x.thisClass is not None:
                subject = x.thisClass
            elif name == "$cast" and subject is None and len(args) == 2 \
                    and not isinstance(_strip(args[1]), ast.CallExpression):
                subject = _strip(args[1])
            elif name == "randomize" and x.isSystemCall and cons is None:
                info = x.subroutine.extraInfo
                cons = getattr(info, "inlineConstraints", None)
            return VisitAction.Advance

        s.visit(visit)
        is_seq = subject is not None and _is_sequence(subject.type)
        target, _ = _target(target_sv) if has_target else (None, None)
        if cons is not None and _is_empty(cons):
            cons = None
        return Node(NodeKind.SEQUENCE if is_seq else NodeKind.ITEM, loc,
                    name=loc.macro,
                    subject=_path(subject) if subject is not None else None,
                    cls=_class_name(subject.type) if subject is not None else None,
                    cls_type=subject.type.canonicalType if is_seq else None,
                    target=target, target_sv=target_sv if has_target else None,
                    constraints=cons, sv=s)


def _strip(e: Any) -> Any:
    while isinstance(e, ast.ConversionExpression):
        e = e.operand
    return e


def _path(e: Any) -> Optional[str]:
    """``a.b.c`` for a plain member chain, else ``None``."""
    e = _strip(e)
    if isinstance(e, ast.NamedValueExpression):
        return str(e.symbol.name)
    if isinstance(e, ast.MemberAccessExpression):
        base = _path(e.value)
        return f"{base}.{e.member.name}" if base is not None else None
    return None


def _target(e: Any) -> Tuple[Optional[str], Any]:
    """(member path, expression) of a sequencer argument; the own sequencer
    (``get_sequencer()``, ``m_sequencer``, ``null``) has no path."""
    if e is None:
        return None, None
    e = _strip(e)
    if isinstance(e, ast.CallExpression) and str(e.subroutineName) == "get_sequencer":
        return None, e
    path = _path(e)
    if path in ("m_sequencer", "p_sequencer"):
        return None, e
    return path, e


def _is_sequence(t: Any) -> bool:
    t = t.canonicalType
    if not t.isClass:
        return False
    for c in [t, *_ancestors(t)]:
        if str(c.name) == "uvm_sequence_base" and _package_of(c) == UVM_PKG:
            return True
    return False


def _class_name(t: Any) -> Optional[str]:
    t = t.canonicalType
    return str(t.lexicalPath) if t.isClass else None


def _const_int(e: Any) -> Optional[int]:
    """The value of an integer literal (a randcase weight), else ``None``."""
    e = _strip(e)
    if isinstance(e, ast.IntegerLiteral):
        try:
            return int(e.value)
        except (TypeError, ValueError):
            return None
    return None


def _is_empty(cons: Any) -> bool:
    return isinstance(cons, ast.ConstraintList) and len(list(cons.list)) == 0

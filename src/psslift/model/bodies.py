"""Whole-body classification of a sequence (design §6.6, plan P3a.3).

``classify(nodes)`` reads a body's activity tree (``model/uvm/walker.py``)
and says whether it lifts as a compound action: it starts at least one
sequence, and every node is one the activities table covers. Otherwise the
first node outside the table, depth-first, is the one reported, and the
sequence lifts as a leaf (§6.4).

Covered: SEQUENCE; FORK with ``join``; LOOP ``repeat``/``for``/
``foreach``; DECISION ``if``/``case``; RANDCASE with constant weights;
their BRANCHes; and a declaration with an initializer (an OTHER ``decl``).
Refused: ITEM, DELAY, WAIT, OBJECTION, CONFIG, CALL, any other OTHER,
``join_any``/``join_none``, ``while``/``do while``/``forever`` loops and a
randcase with a weight that is not constant.
"""
from __future__ import annotations

from typing import NamedTuple, Optional, Tuple

from psslift.model.uvm.walker import Node, NodeKind, iter_nodes

_LOOPS = ("repeat", "for", "foreach")

_WHY = {
    NodeKind.ITEM: "sends an item",
    NodeKind.DELAY: "a delay",
    NodeKind.WAIT: "a wait",
    NodeKind.OBJECTION: "an objection",
    NodeKind.CONFIG: "a config_db access",
    NodeKind.CALL: "a task call",
    NodeKind.OTHER: "a statement outside the activities table",
}


class Verdict(NamedTuple):
    """``compound`` with no ``refused`` node; else ``refused`` (``None``
    when nothing is refused but no sequence is started) and ``why``."""
    compound: bool
    refused: Optional[Node]
    why: str


def classify(nodes: Tuple[Node, ...]) -> Verdict:
    """The ``Verdict`` for the top-level *nodes* of a body."""
    for n in iter_nodes(nodes):
        why = _refusal(n)
        if why:
            return Verdict(False, n, why)
    if not any(n.kind is NodeKind.SEQUENCE for n in iter_nodes(nodes)):
        return Verdict(False, None, "starts no sequence")
    return Verdict(True, None, "")


def _refusal(n: Node) -> str:
    """Why *n* is outside the activities table, or ``""``."""
    k = n.kind
    if k in (NodeKind.SEQUENCE, NodeKind.BRANCH, NodeKind.DECISION):
        return ""
    if k is NodeKind.FORK:
        return "" if n.join == "all" else f"a fork with join_{n.join}"
    if k is NodeKind.LOOP:
        return "" if n.loop in _LOOPS else f"a {n.loop.replace('_', ' ')} loop"
    if k is NodeKind.RANDCASE:
        if all(b.weight is not None for b in n.children):
            return ""
        return "a randcase weight that is not a constant"
    if k is NodeKind.OTHER and n.name == "decl":
        return ""
    why = _WHY.get(k, k.value)
    return f"{why} ({n.name})" if n.name and k is not NodeKind.ITEM else why

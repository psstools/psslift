"""Which sequencer each sequence runs on (design §6.5, plan P2.3).

A sequence is bound to sequencer instances of a ``Tree``, by the first
rule that finds any:

1. ``psslift.toml`` ``[sequencer]`` names the class (or a user base of it):
   that path (``toml``).
2. Its ``p_sequencer`` type: every sequencer instance of that class or a
   class derived from it (``p_sequencer``).
3. ``start()`` calls on it (``start``), read from any method of a class in
   the tree, of a class derived from the root (another test on the same
   base), or of a bound sequence. The receiver is the class of its handle,
   or, for a handle of a UVM class, each user sequence class created into
   it in the same method (``s = write_seq::type_id::create("s")``). Its
   sequencer argument is read as in sphinx-systemverilog's
   ``resolve_sequencers``: in a component, a handle path from that
   component (``env.agt.sqr``; ``this.`` stripped, ``[i]`` dropped),
   followed child by child by the member each was created into; in a
   sequence, ``m_sequencer``, ``p_sequencer``, ``get_sequencer()`` or none
   is that sequence's own sequencer, and ``p_sequencer.a.b`` a handle path
   from it. Anything else (a handle from ``config_db``, a function's
   result) is not read.
4. Its item type: every sequencer whose ``REQ`` is the sequence's (``item``).
   Not for UVM's own item class, which says nothing, when rule 5 applies.
5. None: a virtual sequence that reaches the bench through a component handle
   (``dma_env env;``) and is started on ``null`` (``handle``). ``paths`` are
   then the instances of the handle's class, and ``handle`` its name. Read
   are public, non-rand members of the sequence and its user bases. Of
   several, the one nearest the root is taken; the others get a row, as
   nothing sets them.
6. ``psslift.toml`` ``[sequencer]`` ``"*"`` (``toml``).

A sequence with no binding of its own takes its nearest user base's. One
that is still unbound gets a ``sequencer`` row, whose fix is the
``psslift.toml`` line that binds it.

Rules 3's argument reading is ported from sphinx-systemverilog
(``model/uvm_catalog.py`` ``resolve_sequencers``), Apache-2.0.
"""
from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, \
    Set, Tuple

import pyslang.ast as ast
from pyslang.ast import SymbolKind, VisitAction

from psslift.model import BodyClass, Inst, SeqClass, Start
from psslift.report import Row
from psslift.model.uvm.classes import ClassInfo, UvmKind, user_classes
from psslift.model.uvm.sequences import _own, _rand_mode, _user_chain
from psslift.model.uvm.tree import Tree

#: What a sequence's own ``start`` argument can be, to run on the sequencer
#: the sequence itself runs on.
_OWN_SEQUENCER = ("", "null", "m_sequencer", "get_sequencer()", "p_sequencer",
                  "this.m_sequencer", "this.p_sequencer", "this.get_sequencer()")

#: The item class of a ``uvm_sequence`` with no parameter.
_ANY_ITEM = "uvm_pkg::uvm_sequence_item"

#: Bound on passes over sequences' own start calls (nesting depth).
MAX_PASSES = 8


@dataclass(frozen=True)
class Binding:
    """The sequencer instance paths sequence *cls* runs on and the rule
    that found them (``toml``, ``p_sequencer``, ``start``, ``item``,
    ``base``; ``""`` when unbound). For ``handle``, *paths* are the components
    that its member *handle* may be, and it runs on no sequencer."""
    cls: str
    paths: Tuple[str, ...]
    how: str
    handle: str = ""


@dataclass(frozen=True)
class _Start:
    seqs: Tuple[str, ...]        # sequence classes the receiver may be
    arg: str                     # sequencer argument text, blanks removed


def bind(fe: Any, seqs: Sequence[SeqClass], t: Tree, *,
         sequencers: Optional[Mapping[str, str]] = None,
         classes: Optional[List[ClassInfo]] = None
         ) -> Tuple[Dict[str, Binding], Tuple[Row, ...]]:
    """The ``Binding`` of each of *seqs* (by class) in tree *t*, and a
    ``sequencer`` row for each that is unbound."""
    if classes is None:
        classes = user_classes(fe)
    sequencers = sequencers or {}
    by_path = {c.path: c for c in classes}
    by_cls = {s.cls: s for s in seqs}
    seqrs = [m for a in t.agents for m in a.sequencers]
    nodes = {i.path: i for i in _iter(t.env.children)}
    links = _handles(t, classes, by_path, nodes)

    def is_a(cls: str, base: str) -> bool:
        ci = by_path.get(cls)
        return cls == base or (ci is not None and base in ci.bases)

    insts = [(t.env.inst_path, t.env.cls)] + \
        [(i.path, i.cls) for i in _iter(t.env.children)]
    handles = {s.cls: _component_handles(by_path.get(s.cls), insts, is_a)
               for s in seqs}

    def chain(s: SeqClass) -> Iterator[SeqClass]:
        cur: Optional[SeqClass] = s
        for _ in range(32):
            if cur is None:
                return
            yield cur
            cur = by_cls.get(cur.base) if cur.base else None

    # 3: start() calls in components, then in sequences as they bind.
    started: Dict[str, List[str]] = {}
    for holder, sym in _components(t, classes, by_path):
        for st in _starts(sym, by_path):
            for p in _follow(nodes, t.env.children, holder,
                             st.arg.removeprefix("this."), links):
                for c in st.seqs:
                    _add(started, c, p)
    seq_starts = {s.cls: [st for c in _chain_syms(by_path.get(s.cls))
                          for st in _starts(c, by_path)] for s in seqs}

    out: Dict[str, Binding] = {}

    def own(s: SeqClass) -> Binding:
        b = next((Binding(s.cls, (sequencers[c.cls],), "toml")
                  for c in chain(s) if c.cls in sequencers), None)
        if b is not None:
            return b
        if s.p_sequencer:
            paths = tuple(m.path for m in seqrs
                          if is_a(nodes[m.path].cls, s.p_sequencer))
            # A virtual sequencer is outside the agents: any instance.
            paths = paths or tuple(p for p, i in nodes.items()
                                   if is_a(i.cls, s.p_sequencer))
            if paths:
                return Binding(s.cls, paths, "p_sequencer")
        hit = next((c for c in chain(s) if started.get(c.cls)), None)
        if hit is not None:
            return Binding(s.cls, tuple(started[hit.cls]),
                           "start" if hit is s else "base")
        if s.item_type and not (handles[s.cls]
                                and s.item_type == _ANY_ITEM):
            paths = tuple(m.path for m in seqrs if m.item_type == s.item_type)
            if paths:
                return Binding(s.cls, paths, "item")
        return Binding(s.cls, (), "")

    for _ in range(MAX_PASSES):
        out = {s.cls: own(s) for s in seqs}
        for s in seqs:
            if not out[s.cls].paths:
                base = next((out[c.cls] for c in list(chain(s))[1:]
                             if out[c.cls].paths), None)
                if base is not None:
                    out[s.cls] = Binding(s.cls, base.paths, "base")
        grew = False
        for s in seqs:
            for st in seq_starts[s.cls]:
                for here in out[s.cls].paths:
                    for p in _from_sequence(nodes, here, st.arg, links):
                        for c in st.seqs:
                            grew |= _add(started, c, p)
        if not grew:
            break
    unset: List[Row] = []
    for s in seqs:
        if not out[s.cls].paths and handles[s.cls]:
            (name, paths), *more = handles[s.cls]
            out[s.cls] = Binding(s.cls, paths, "handle", name)
            unset += [Row(
                "sequencer", f"{s.cls} is given its component handle `{name}`; "
                f"nothing sets its handle `{n}`: set it in the sequence",
                s.loc, severity="warning") for n, _p in more
                if s.body is not BodyClass.ABSTRACT]
        if not out[s.cls].paths and "*" in sequencers:
            out[s.cls] = Binding(s.cls, (sequencers["*"],), "toml")

    rows = tuple(
        Row("sequencer", f"no sequencer found for {s.cls}: no p_sequencer, "
            "start() call or sequencer of its item type in the tree",
            s.loc, severity="warning",
            fix=f"sequencer.{json.dumps(s.cls)} = \"<sequencer path>\"")
        for s in seqs if not out[s.cls].paths)
    return out, rows + tuple(unset)


def _component_handles(ci: Optional[ClassInfo], insts: List[Tuple[str, str]],
                       is_a: Any) -> List[Tuple[str, Tuple[str, ...]]]:
    """(member, instance paths) of each public, non-rand handle of *ci* and
    its user bases whose class has instances in *insts* (path, class), the
    one nearest the root first."""
    found: Dict[str, Tuple[str, ...]] = {}
    for c in reversed(_chain_syms(ci)):
        for m in _own(c, SymbolKind.ClassProperty):
            if not m.type.isClass or str(m.name) == "p_sequencer" \
                    or m.visibility != ast.Visibility.Public \
                    or _rand_mode(m) is not None:
                continue
            cls = str(m.type.canonicalType.lexicalPath)
            paths = tuple(p for p, i in insts if is_a(i, cls))
            if paths:
                found[str(m.name)] = paths
    return sorted(found.items(),
                  key=lambda f: min(p.count(".") for p in f[1]))


def _add(d: Dict[str, List[str]], cls: str, path: str) -> bool:
    paths = d.setdefault(cls, [])
    if path in paths:
        return False
    paths.append(path)
    return True


def _iter(insts: Tuple[Inst, ...]) -> Iterator[Inst]:
    for i in insts:
        yield i
        yield from _iter(i.children)


def _chain_syms(ci: Optional[ClassInfo]) -> List[Any]:
    return [] if ci is None or ci.symbol is None else list(_user_chain(ci.symbol))


def _components(t: Tree, classes: List[ClassInfo],
                by_path: Dict[str, ClassInfo]) -> Iterator[Tuple[str, Any]]:
    """(instance path, class symbol) of each class whose methods are read:
    the root and the classes derived from it, then every instance's."""
    root = t.env.cls
    for ci in classes:
        if ci.symbol is not None and (ci.path == root or root in ci.bases):
            for c in _user_chain(ci.symbol):
                yield t.env.inst_path, c
    for i in _iter(t.env.children):
        for c in _chain_syms(by_path.get(i.cls)):
            yield i.path, c


def target_paths(fe: Any, t: Tree, here: str, target: Optional[str], *,
                 classes: Optional[List[ClassInfo]] = None) -> Tuple[str, ...]:
    """The sequencer instance a start inside a sequence running on *here*
    runs on, for a walker ``Node.target`` (``p_sequencer.seqr1``; ``None``
    is the own sequencer). Handles set in ``connect_phase``
    (``vseqr.seqr1 = agent.seqr``) are followed."""
    if classes is None:
        classes = user_classes(fe)
    by_path = {c.path: c for c in classes}
    nodes = {i.path: i for i in _iter(t.env.children)}
    return _from_sequence(nodes, here, target or "",
                          _handles(t, classes, by_path, nodes))


def resolve(fe: Any, seqs: Sequence[SeqClass], t: Tree,
            bindings: Mapping[str, Binding], *,
            classes: Optional[List[ClassInfo]] = None) -> Tuple[SeqClass, ...]:
    """*seqs* with each ``Start`` of a compositional activity given the
    sequencer paths it runs on: ``target_paths`` from every path the
    compound itself is bound to, in order."""
    if classes is None:
        classes = user_classes(fe)
    by_path = {c.path: c for c in classes}
    nodes = {i.path: i for i in _iter(t.env.children)}
    links = _handles(t, classes, by_path, nodes)

    def fill(a: Any, here: Tuple[str, ...]) -> Any:
        if isinstance(a, Start):
            paths: List[str] = []
            for h in here:
                for p in _from_sequence(nodes, h, a.target or "", links):
                    if p not in paths:
                        paths.append(p)
            return dataclasses.replace(a, seqr=tuple(paths))
        if isinstance(a, tuple):
            return tuple(fill(x, here) for x in a)
        if dataclasses.is_dataclass(a):
            return dataclasses.replace(a, **{
                f.name: fill(getattr(a, f.name), here)
                for f in dataclasses.fields(a)
                if f.name in ("body", "then", "else_", "branches", "arms")})
        return a

    out = []
    for s in seqs:
        b = bindings.get(s.cls)
        if s.body is BodyClass.COMPOSITIONAL and b is not None:
            s = dataclasses.replace(s, activity=fill(s.activity, b.paths))
        out.append(s)
    return tuple(out)


def _handles(t: Tree, classes: List[ClassInfo], by_path: Dict[str, ClassInfo],
             nodes: Dict[str, Inst]) -> Dict[Tuple[str, str], str]:
    """(instance path, member) -> instance path, from handle assignments
    ``a.b = c.d`` in the methods of the tree's classes, both sides handle
    paths ``_follow`` reads from the class's instance."""
    out: Dict[Tuple[str, str], str] = {}
    for holder, sym in _components(t, classes, by_path):
        for sub in _own(sym, SymbolKind.Subroutine):
            if sub.body is None:
                continue

            def visit(x: Any) -> Any:
                if isinstance(x, ast.AssignmentExpression) \
                        and x.left.type.isClass:
                    lhs = _text(x.left).removeprefix("this.")
                    owner, _, member = lhs.rpartition(".")
                    own = _follow(nodes, t.env.children, holder, owner) \
                        if owner else (holder,)
                    rhs = _follow(nodes, t.env.children, holder,
                                  _text(x.right).removeprefix("this."))
                    if own and rhs and member:
                        out[(own[0], member.split("[", 1)[0])] = rhs[0]
                return VisitAction.Advance
            sub.body.visit(visit)
    return out


def _follow(nodes: Dict[str, Inst], top: Tuple[Inst, ...], holder: str,
            text: str, links: Optional[Dict[Tuple[str, str], str]] = None
            ) -> Tuple[str, ...]:
    """The instance at handle path *text* from instance *holder*; a member
    that is not a child is looked up in *links* (``_handles``)."""
    if not text or "(" in text:
        return ()
    kids = nodes[holder].children if holder in nodes else top
    at = holder
    cur: Optional[Inst] = None
    for part in text.split("."):
        bare = part.split("[", 1)[0]
        cur = next((k for k in kids if (k.member or k.name) == bare), None)
        if cur is None and links and (at, bare) in links:
            cur = nodes.get(links[(at, bare)])
        if cur is None:
            return ()
        kids, at = cur.children, cur.path
    return (cur.path,) if cur is not None else ()


def _from_sequence(nodes: Dict[str, Inst], here: str, arg: str,
                   links: Optional[Dict[Tuple[str, str], str]] = None
                   ) -> Tuple[str, ...]:
    """Where a start inside a sequence running on *here* runs."""
    if arg in _OWN_SEQUENCER:
        return (here,)
    for prefix in ("p_sequencer.", "this.p_sequencer."):
        if arg.startswith(prefix):
            return _follow(nodes, (), here, arg[len(prefix):], links)
    return ()


def _starts(cls: Any, by_path: Dict[str, ClassInfo]) -> List[_Start]:
    """The ``start()`` calls on a user sequence in methods of *cls*."""
    out: List[_Start] = []
    for sub in _own(cls, SymbolKind.Subroutine):
        if sub.body is None:
            continue
        made = _created(sub.body)

        def visit(x: Any) -> Any:
            if isinstance(x, ast.CallExpression) and not x.isSystemCall \
                    and str(x.subroutineName) == "start":
                recv = x.thisClass
                seqs = _receiver(recv, made, by_path) if recv is not None else ()
                if seqs:
                    args = list(x.arguments)
                    arg = _text(args[0]) if args else ""
                    out.append(_Start(seqs=seqs, arg=arg))
            return VisitAction.Advance
        sub.body.visit(visit)
    return out


def _is_seq(name: str, by_path: Dict[str, ClassInfo]) -> bool:
    ci = by_path.get(name)
    return ci is not None and ci.kind == UvmKind.SEQUENCE


def _receiver(recv: Any, made: Dict[Any, Set[str]],
              by_path: Dict[str, ClassInfo]) -> Tuple[str, ...]:
    t = recv.type
    name = str(t.canonicalType.lexicalPath) if t.isClass else ""
    if _is_seq(name, by_path):
        return (name,)
    if isinstance(recv, ast.NamedValueExpression):
        return tuple(sorted(c for c in made.get(recv.symbol, ())
                            if _is_seq(c, by_path)))
    return ()


def _created(body: Any) -> Dict[Any, Set[str]]:
    """Variable -> classes assigned to it in *body* (``v = T::...``)."""
    made: Dict[Any, Set[str]] = {}

    def visit(x: Any) -> Any:
        if isinstance(x, ast.AssignmentExpression) \
                and isinstance(x.left, ast.NamedValueExpression):
            r = x.right
            while isinstance(r, ast.ConversionExpression):
                r = r.operand
            if r.type.isClass:
                made.setdefault(x.left.symbol, set()).add(
                    str(r.type.canonicalType.lexicalPath))
        return VisitAction.Advance
    body.visit(visit)
    return made


def _text(e: Any) -> str:
    while isinstance(e, ast.ConversionExpression) and e.syntax is None:
        e = e.operand
    return "".join(str(e.syntax).split()) if e.syntax is not None else ""

"""The env's component tree -> PSS components (design §6.5, plan P2.4).

``components`` takes a ``Tree``, the ``ActionsLift`` of its sequences and
their ``Binding``s, and returns the PSS components:

- One component type ``<cls>_c`` per UVM component class that is an agent,
  holds a sequencer, or has children that do; other components (drivers,
  monitors, scoreboards) are skipped. The root is the tree's class.
- A class holding one sequencer gets ``resource seqr_r`` and ``pool [1]
  seqr_r seqr_p``; one holding several gets ``<member>_r``/``<member>_p``
  per sequencer member.
- Every component extends pss-uvm-pkg's ``uvm_component_c``, whose
  ``component_h`` is the handle of the UVM component ``fullname``. The root's
  ``exec init_down`` sets every descendant's ``fullname``, relative to the env
  the glue gives to ``set_root`` (``agent.fullname = "agent";``), so a class
  instantiated twice gets two handles. The root's own stays empty (that env is
  the root of the lookup and has no relative name), so its ``component_h`` is
  null, which the glue takes as that env. Sub-components are fields named by
  member.
- The lookup happens when the model is created, and a name that finds nothing
  is fatal. A component the env creates under a condition gets its name through
  ``psslift_optional_s``, "" when it is not there: only an action that needs it
  then fails.
- A chain of lifted actions (a base and the actions extending it) is placed
  in the component holding the sequencer its concrete actions are bound
  to, and its root action locks that sequencer's resource. A chain whose
  actions are unbound, bound outside the tree, or bound to sequencers of
  more than one component type or member goes into the root component,
  which then gets ``seqr_r`` too; the last case gets a ``sequencer`` row
  (unbound ones already have theirs from ``seqr.bind``).
- A chain of compound actions only (no leaf, so no lock) goes into the
  root component. Each ``do`` in its activity names the started action
  with its component type (``bus_agent_c::write_seq_a``) and, when the
  start's sequencers are all in one instance of that type, steers it
  there: ``comp == this.comp.agent``.

``Components.placed`` says, per lifted class, the component type and the
UVM name of the sequencer under that component (``None`` in the root
fallback), which the glue needs to find the sequencer.

This module is pure: it reads the model and builds ``ir``.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Dict, Iterator, List, Mapping, Optional, Set, Tuple

from psslift.lift import ir
from psslift.lift.actions import (COMPONENT, PSS_UVM, SEQR_RESOURCE,
                                  ActionsLift, short_name, to_activity)
from psslift.model import Inst, SeqClass, Start
from psslift.model.uvm.seqr import Binding
from psslift.model.uvm.tree import Tree
from psslift.report import Row

#: The path given if a component is there, else "" (the glue implements it).
OPTIONAL = ir.Import("psslift_optional_s", (ir.Param("path", ir.Str()),),
                     ret=ir.Str(), platform="solve")


@dataclass(frozen=True)
class Placed:
    """Lifted class *cls* is in component *comp*; *seqr* is the UVM name of
    its sequencer under that component (``None``: root fallback)."""
    cls: str
    comp: str
    seqr: Optional[str]


@dataclass(frozen=True)
class Components:
    components: Tuple[ir.Component, ...] = ()
    root: str = ""
    placed: Tuple[Placed, ...] = ()
    rows: Tuple[Row, ...] = ()
    imports: Tuple[ir.Import, ...] = ()


@dataclass
class _Type:
    cls: str
    subs: Dict[str, str]                         # member -> child class
    seqrs: Dict[str, str]                        # member -> UVM name
    conds: Dict[str, str]                        # member -> creation condition


def comp_name(cls: str) -> str:
    return f"{short_name(cls)}_c"


def components(t: Tree, lift: ActionsLift, seqs: Tuple[SeqClass, ...],
               bindings: Mapping[str, Binding]) -> Components:
    """The PSS components for tree *t* holding *lift*'s actions."""
    seqr_paths = {m.path for a in t.agents for m in a.sequencers}
    agent_cls = {a.cls for a in t.agents}
    relevant: Dict[str, bool] = {}

    def keep(i: Inst) -> bool:
        if i.path not in relevant:
            relevant[i.path] = i.cls in agent_cls or any(
                c.path in seqr_paths or keep(c) for c in i.children)
        return relevant[i.path]

    # Component types, and where each sequencer instance lives.
    types: Dict[str, _Type] = {}
    where: Dict[str, Tuple[str, str]] = {}       # seqr path -> (cls, member)
    owner: Dict[str, Tuple[str, str]] = {}       # seqr path -> (inst, cls)

    def visit(cls: str, path: str, children: Tuple[Inst, ...]) -> None:
        ty = types.setdefault(cls, _Type(cls, {}, {}, {}))
        for c in children:
            member = c.member or c.name
            if c.path in seqr_paths:
                ty.seqrs.setdefault(member, c.name)
                where[c.path] = (cls, member)
                owner[c.path] = (path, cls)
            elif keep(c):
                ty.subs.setdefault(member, c.cls)
                if c.cond:
                    ty.conds.setdefault(member, c.cond)
                visit(c.cls, c.path, c.children)

    visit(t.env.cls, t.env.inst_path, t.env.children)
    root = t.env.cls

    def resource(cls: str, member: str) -> str:
        return SEQR_RESOURCE if len(types[cls].seqrs) == 1 \
            else f"{member}_r"

    # Place each chain of lifted actions.
    by_name = {s.cls: s for s in seqs}
    lifted = dict(lift.classes)
    by_action = {a.name: a for a in lift.actions}

    def chain_root(cls: str) -> str:
        s = by_name.get(cls)
        while s is not None and s.base in lifted:
            s = by_name.get(s.base)
        return s.cls if s is not None else cls

    chains: Dict[str, List[str]] = {}
    for cls in sorted(lifted):
        chains.setdefault(chain_root(cls), []).append(cls)
    homes: Dict[str, List[ir.Action]] = {}
    placed: List[Placed] = []
    rows: List[Row] = []
    root_seqr = False
    for head, members in sorted(chains.items()):
        if not by_action[lifted[head]].claims:
            for cls in members:
                homes.setdefault(root, []).append(by_action[lifted[cls]])
                placed.append(Placed(cls, comp_name(root), None))
            continue
        targets: Set[Optional[Tuple[str, str]]] = set()
        paths: Set[Optional[str]] = set()
        for cls in members:
            if by_action[lifted[cls]].abstract:
                continue
            b = bindings.get(cls)
            if b is None or not b.paths:
                targets.add(None)
                paths.add(None)
            for p in b.paths if b is not None else ():
                targets.add(where.get(p))
                paths.add(p)
        target = next(iter(targets)) if len(targets) == 1 else None
        if target is None:
            root_seqr = True
            if None not in targets and targets:
                rows.append(Row(
                    "sequencer",
                    f"{short_name(head)}: its sequences run on sequencers "
                    f"of more than one component; placed in "
                    f"{comp_name(root)}", severity="warning",
                    loc=by_name[head].loc if head in by_name else None))
        comp_cls, member = target if target is not None else (root, None)
        res = SEQR_RESOURCE if member is None else resource(comp_cls, member)
        # A chain bound to one sequencer outside the agents (a virtual
        # sequencer) runs on it, named under the root.
        under = t.env.inst_path + "."
        seqr = types[comp_cls].seqrs[member] if member is not None else next(
            (p[len(under):] for p in paths if p and p.startswith(under)),
            None) if len(paths) == 1 else None
        for cls in members:
            a = by_action[lifted[cls]]
            if cls == head and res != SEQR_RESOURCE:
                a = dataclasses.replace(a, claims=tuple(
                    dataclasses.replace(k, resource=res)
                    if k.resource == SEQR_RESOURCE else k for k in a.claims))
            homes.setdefault(comp_cls, []).append(a)
            placed.append(Placed(cls, comp_name(comp_cls), seqr))

    # Steer each start of a compound action to its component instance.
    inst_paths = list(_paths(t.env.inst_path, t.env.children, relevant,
                             seqr_paths))
    names_of = {path: names for names, path, _ in inst_paths}
    home_of = {p.cls: p.comp for p in placed}

    def traverse(here: str, st: Start) -> ir.Traverse:
        action = lifted.get(st.cls, short_name(st.cls) + "_a")
        home = home_of.get(st.cls)
        name = action if home in (None, here) else f"{home}::{action}"
        owners = {owner.get(p) for p in st.seqr}
        with_ = st.with_
        if len(owners) == 1 and None not in owners:
            inst, cls = next(iter(owners))
            names = names_of.get(inst, ())
            if names and comp_name(cls) == home:
                with_ = (ir.ExprC(ir.Binary(
                    "==", ir.Ref("comp"),
                    _ref(("this", "comp") + names))),) + with_
        return ir.Traverse(name, with_)

    cls_of = {a: c for c, a in lifted.items()}
    for cls, acts in homes.items():
        here = comp_name(cls)
        homes[cls] = [dataclasses.replace(a, activity=to_activity(
            by_name[cls_of[a.name]].activity,
            lambda st, h=here: traverse(h, st)))
            if a.activity else a for a in acts]

    out: List[ir.Component] = []
    for cls, ty in types.items():
        res = [(SEQR_RESOURCE, "seqr_p")] if len(ty.seqrs) == 1 else \
            [(f"{m}_r", f"{m}_p") for m in ty.seqrs]
        if cls == root and root_seqr and SEQR_RESOURCE not in dict(res):
            res.append((SEQR_RESOURCE, "seqr_p"))
        fields = [ir.Field(m, ir.CompRef(comp_name(c)),
                           comment=f"created if {ty.conds[m]}"
                           if m in ty.conds else None)
                  for m, c in ty.subs.items()]
        execs: Tuple[ir.Exec, ...] = ()
        if cls == root and len(inst_paths) > 1:
            execs = (ir.Exec("init_down", tuple(
                ir.Assign(_ref(names + ("fullname",)),
                          _fullname(path[len(t.env.inst_path) + 1:], maybe))
                for names, path, maybe in inst_paths if names)),)
        out.append(ir.Component(
            comp_name(cls),
            resources=tuple(ir.Resource(r) for r, _ in res),
            pools=tuple(ir.Pool(r, p, size=1) for r, p in res),
            fields=tuple(fields),
            actions=tuple(homes.get(cls, ())),
            execs=execs,
            extends=COMPONENT))
    return Components(
        tuple(out), comp_name(root), tuple(placed), tuple(rows),
        (OPTIONAL,) if any(maybe for _, _, maybe in inst_paths) else ())


def pss_file(c: Components, lift: ActionsLift,
             header: Tuple[str, ...] = ()) -> ir.PssFile:
    """*c* as one file: *lift*'s types and imports at file scope."""
    return ir.PssFile(header=header, enums=lift.enums, structs=lift.structs,
                      imports=lift.imports + c.imports,
                      components=c.components, uses=(PSS_UVM,))


def _paths(top: str, children: Tuple[Inst, ...], relevant: Mapping[str, bool],
           seqr_paths: Set[str], names: Tuple[str, ...] = (),
           maybe: bool = False) -> Iterator[Tuple[Tuple[str, ...], str, bool]]:
    """(member names, instance path, created under a condition) of the root
    and each kept descendant, top-down."""
    yield names, top, maybe
    for c in children:
        if c.path not in seqr_paths and relevant.get(c.path):
            yield from _paths(c.path, c.children, relevant, seqr_paths,
                              names + (c.member or c.name,),
                              maybe or c.cond is not None)


def _fullname(path: str, maybe: bool) -> ir.Expr:
    lit = ir.StrLit(path)
    return ir.Call(OPTIONAL.name, (lit,)) if maybe else lit


def _ref(names: Tuple[str, ...]) -> ir.Expr:
    e: ir.Expr = ir.Ref(names[0])
    for n in names[1:]:
        e = ir.Member(e, n)
    return e

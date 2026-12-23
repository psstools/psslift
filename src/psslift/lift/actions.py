"""Sequences -> PSS actions (design §6.4, plan P1b.4).

``lift_actions`` takes the model's ``SeqClass`` list and returns the
actions, imports and type declarations for them:

- One action per concrete leaf sequence (``BodyClass.LEAF``), named
  ``<cls>_a`` unless *renames* says otherwise. Reactive sequences get none.
- Every user base of a lifted sequence gets an action too, and the derived
  action ``extends`` it, so PSS inheritance mirrors SV inheritance. A base
  whose body is not a leaf is ``abstract``. An action declares only the
  fields and constraint blocks its lifted base does not already have; a
  derived block of the same name overrides the base's, as in SV.
- Rand fields whose type did not lift, or that ``rand_mode(0)`` turns off,
  are left out; the constraints that use them are already residual.
- The root of each chain locks the sequencer resource, unless no leaf
  sequence is in the chain.
- A compositional sequence (``BodyClass.COMPOSITIONAL``) is a compound
  action: its rand fields and constraints, and its activity with each
  ``model.Start`` as ``do <action> [with {...}]`` (``to_activity``); no
  import, exec or lock. Its started classes lift with it.
- A concrete action calls ``psslift_<cls>(component_h, <lifted rand fields in
  declaration order>)``, then ``psslift_<cls>_get_<f>()`` for each output of
  a scalar type (sv-api returns one 64-bit word per call). ``component_h`` is
  the handle pss-uvm-pkg's ``uvm_component_c`` holds of the UVM component.
- Import parameters are scalars of at most 64 bits, as sv-api passes them
  (and PSS function parameters cannot be arrays): a fixed array passes one
  parameter per element (``t_fixed_0``...), a struct one per member
  (``t_struct_lo``). A wider field is not passed; it is listed in
  ``ActionsLift.unpassed`` and the glue leaves it to SV ``randomize``.
- Imports are at file scope (pssc does not take an import inside a
  component), and one call passes at most 16 arguments (pssc's bytecode
  limit): when ``component_h`` and the parameters do not fit, the leading ones go
  first through ``psslift_<cls>_args<k>(...)`` calls of 16 each, and the
  last call starts the sequence.
- Residual locations print relative to *root* when given.

This module is pure: it reads the model and builds ``ir``; it never sees
pyslang.
"""
from __future__ import annotations

import dataclasses
import os
from dataclasses import dataclass
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from psslift.lift import ir
from psslift.model import BodyClass, ConstraintBlock, SeqClass, Start

#: The sequencer resource every lifted action locks (design §6.4).
SEQR_RESOURCE = "seqr_r"
SEQR_LOCK = "seqr"

#: pss-uvm-pkg's PSS package, the base of every lifted component in it, and
#: that base's handle of the UVM component.
PSS_UVM = "pss_uvm_pkg"
COMPONENT = "uvm_component_c"
HANDLE = "component_h"

#: Most arguments pssc passes to one platform call.
MAX_ARGS = 16

#: Output types one sv-api import can return.
_SCALAR = (ir.Bit, ir.Int, ir.Bool, ir.EnumRef)


@dataclass(frozen=True)
class ActionsLift:
    """What ``lift_actions`` produced; ``classes`` maps each lifted SV class
    to its action name."""
    actions: Tuple[ir.Action, ...] = ()
    imports: Tuple[ir.Import, ...] = ()
    enums: Tuple[ir.EnumDecl, ...] = ()
    structs: Tuple[ir.StructDecl, ...] = ()
    classes: Tuple[Tuple[str, str], ...] = ()
    unpassed: Tuple[Tuple[str, str, str], ...] = ()   # (cls, field, why)


def short_name(cls: str) -> str:
    """``pkg::wr_seq`` -> ``wr_seq``: the model names classes with their
    package; PSS names use the class name alone."""
    return cls.rsplit("::", 1)[-1]


def action_name(cls: str, renames: Optional[Mapping[str, str]] = None) -> str:
    """``wr_seq`` -> ``wr_seq_a`` (design §6.4), or the rename; *renames*
    is keyed by the class name with or without its package."""
    renames = renames or {}
    return renames.get(cls) or renames.get(short_name(cls)) \
        or f"{short_name(cls)}_a"


def import_name(cls: str) -> str:
    return f"psslift_{short_name(cls)}"


def getter_name(cls: str, field: str) -> str:
    return f"psslift_{short_name(cls)}_get_{field}"


_WIDE = "§6.4: wider than the 64 bits sv-api passes"

#: One import parameter: its name, PSS type and the field part it passes
#: (``t_fixed_0``, ``bit[8]``, ``t_fixed[0]``).
Arg = Tuple[str, ir.Type, ir.Expr]


@dataclass(frozen=True)
class ImportArgs:
    """How a concrete sequence's rand fields reach SV: ``chunks`` go first
    through ``psslift_<cls>_args<k>`` calls, ``last`` with the handle in the
    ``psslift_<cls>`` call; ``unpassed`` names the fields too wide to pass."""
    chunks: Tuple[Tuple[Arg, ...], ...]
    last: Tuple[Arg, ...]
    unpassed: Tuple[str, ...] = ()


def import_args(s: SeqClass, decls: Mapping[str, object]) -> ImportArgs:
    """The import parameters of *s*; *decls* maps struct names to their
    ``StructDecl``. The SV glue (``sv_writer``) reads the same plan."""
    flat: List[Arg] = []
    wide: List[str] = []
    for f in s.rand_fields:
        if f.pss_type is None or f.disabled:
            continue
        parts = _flatten(f.name, f.pss_type, ir.Ref(f.name), decls)
        if parts is None:
            wide.append(f.name)
        else:
            flat += parts
    n_pre = max(0, len(flat) - (MAX_ARGS - 1))
    n_pre = -(-n_pre // MAX_ARGS) * MAX_ARGS
    return ImportArgs(
        chunks=tuple(tuple(flat[k:k + MAX_ARGS])
                     for k in range(0, n_pre, MAX_ARGS)),
        last=tuple(flat[n_pre:]),
        unpassed=tuple(wide))


def lift_actions(seqs: Sequence[SeqClass], *,
                 root: Optional[str] = None,
                 renames: Optional[Mapping[str, str]] = None,
                 sequencers: Optional[Mapping[str, str]] = None) -> ActionsLift:
    """The PSS actions for *seqs*. *sequencers* (``psslift.toml``
    ``[sequencer]``) maps a sequence class, or ``"*"`` for any, to the UVM
    path of its sequencer: such an action passes the handle of the
    component there instead of ``comp.component_h``; a derived sequence
    takes its base's entry."""
    by_name = {s.cls: s for s in seqs}
    sequencers = sequencers or {}
    lifted: Dict[str, SeqClass] = {}
    locked: set = set()
    for s in seqs:
        if s.body not in (BodyClass.LEAF, BodyClass.COMPOSITIONAL):
            continue
        cur: Optional[SeqClass] = s
        while cur is not None and cur.cls not in lifted:
            lifted[cur.cls] = cur
            cur = by_name.get(cur.base) if cur.base else None
        cur = s if s.body is BodyClass.LEAF else None
        while cur is not None and cur.cls not in locked:
            locked.add(cur.cls)
            cur = by_name.get(cur.base) if cur.base else None
    handle = ir.Member(ir.Ref("comp"), HANDLE)
    actions: List[ir.Action] = []
    imports: List[ir.Import] = []
    decls: Dict[str, object] = {}
    unpassed: List[Tuple[str, str, str]] = []
    for s in sorted(lifted.values(), key=lambda s: s.cls):
        base = lifted.get(s.base) if s.base else None
        compound = s.body is BodyClass.COMPOSITIONAL
        concrete = s.body is BodyClass.LEAF or compound
        rand = [f for f in s.rand_fields
                if f.pss_type is not None and not f.disabled]
        outs = [f for f in s.outputs if isinstance(f.pss_type, _SCALAR)]
        for f in rand + outs:
            for d in f.pss_decls:
                decls.setdefault(d.name, d)
        have = set()
        if base is not None:
            have = {f.name for f in base.rand_fields} | \
                   {f.name for f in base.outputs}
        fields = [ir.Field(f.name, f.pss_type, rand=True)
                  for f in rand if f.name not in have]
        fields += [ir.Field(f.name, f.pss_type)
                   for f in outs if f.name not in have]
        base_blocks = set() if base is None else \
            {(b.name, b.declared_in) for b in base.constraints}
        blocks = tuple(_block(b, root) for b in s.constraints
                       if (b.name, b.declared_in) not in base_blocks)
        execs: Tuple[ir.Exec, ...] = ()
        if s.body is BodyClass.LEAF:
            plan = import_args(s, decls)
            unpassed += [(s.cls, f, _WIDE) for f in plan.unpassed]
            stmts: List[ir.Stmt] = []
            for k, chunk in enumerate(plan.chunks):
                name = f"{import_name(s.cls)}_args{k}"
                imports.append(ir.Import(name, tuple(
                    ir.Param(n, t) for n, t, _ in chunk)))
                stmts.append(ir.CallStmt(ir.Call(
                    name, tuple(e for _, _, e in chunk))))
            last = plan.last
            params = (ir.Param(HANDLE, ir.Chandle()),) + tuple(
                ir.Param(n, t) for n, t, _ in last)
            imports.append(ir.Import(import_name(s.cls), params))
            path = seqr_path(s, by_name, sequencers)
            stmts.append(ir.CallStmt(ir.Call(
                import_name(s.cls),
                (handle if path is None else
                 ir.Call("pss_uvm_find", (ir.StrLit(path),)),)
                + tuple(e for _, _, e in last))))
            for f in outs:
                g = getter_name(s.cls, f.name)
                imports.append(ir.Import(g, ret=f.pss_type))
                stmts.append(ir.Assign(ir.Ref(f.name), ir.Call(g)))
            execs = (ir.Exec("body", tuple(stmts)),)
        actions.append(ir.Action(
            action_name(s.cls, renames),
            extends=action_name(base.cls, renames) if base else None,
            abstract=not concrete,
            fields=tuple(fields),
            claims=() if base or s.cls not in locked
            else (ir.Lock(SEQR_RESOURCE, SEQR_LOCK),),
            constraints=blocks,
            execs=execs,
            comment=None if concrete else
            f"from {short_name(s.cls)}: never started itself",
            activity=to_activity(
                s.activity, lambda st: ir.Traverse(
                    action_name(st.cls, renames), st.with_))
            if compound else (),
        ))
    return ActionsLift(
        actions=tuple(actions),
        imports=tuple(imports),
        enums=tuple(d for d in decls.values() if isinstance(d, ir.EnumDecl)),
        structs=tuple(d for d in decls.values() if isinstance(d, ir.StructDecl)),
        classes=tuple((c, action_name(c, renames)) for c in sorted(lifted)),
        unpassed=tuple(unpassed),
    )


def to_activity(a: object, traverse: Callable[[Start], ir.Traverse]
                ) -> object:
    """Model activity *a* with each ``Start`` replaced by
    ``traverse(start)``."""
    if isinstance(a, Start):
        return traverse(a)
    if isinstance(a, tuple):
        return tuple(to_activity(x, traverse) for x in a)
    if dataclasses.is_dataclass(a) and not isinstance(a, type):
        return dataclasses.replace(a, **{
            f.name: to_activity(getattr(a, f.name), traverse)
            for f in dataclasses.fields(a)
            if f.name in ("body", "then", "else_", "branches", "arms")})
    return a


def _flatten(name: str, t: ir.Type, e: ir.Expr, decls: Mapping[str, object]
             ) -> Optional[List[Tuple[str, ir.Type, ir.Expr]]]:
    """*t* as scalar import parameters, or None when a part is too wide."""
    if isinstance(t, ir.Array):
        out: List[Tuple[str, ir.Type, ir.Expr]] = []
        for i in range(t.size):
            part = _flatten(f"{name}_{i}", t.elem, ir.Index(e, ir.Lit(i)), decls)
            if part is None:
                return None
            out += part
        return out
    if isinstance(t, ir.StructRef):
        out = []
        for f in decls[t.name].fields:
            part = _flatten(f"{name}_{f.name}", f.type, ir.Member(e, f.name),
                            decls)
            if part is None:
                return None
            out += part
        return out
    if isinstance(t, (ir.Bit, ir.Int)) and (t.width or 0) > 64:
        return None
    return [(name, t, e)]


def seqr_path(s: SeqClass, by_name: Mapping[str, SeqClass],
              sequencers: Mapping[str, str]) -> Optional[str]:
    """*s*'s entry in *sequencers*: its own, its nearest base's, or ``"*"``."""
    cur: Optional[SeqClass] = s
    while cur is not None:
        if cur.cls in sequencers:
            return sequencers[cur.cls]
        cur = by_name.get(cur.base) if cur.base else None
    return sequencers.get("*")


def component(name: str, lift: ActionsLift) -> ir.Component:
    """A component holding *lift*'s actions (not its imports, which are at
    file scope) and its sequencer resource (the shape of design §6.4; §6.5
    places them). Its parent sets ``fullname``, here to the sequencer itself."""
    return ir.Component(
        name,
        resources=(ir.Resource(SEQR_RESOURCE),),
        pools=(ir.Pool(SEQR_RESOURCE, "seqr_p", size=1),),
        actions=lift.actions,
        extends=COMPONENT,
    )


def pss_file(lift: ActionsLift, comp: str,
             header: Tuple[str, ...] = ()) -> ir.PssFile:
    """*lift* as one file: types and imports at file scope, the actions in
    component *comp*."""
    return ir.PssFile(header=header, enums=lift.enums, structs=lift.structs,
                      imports=lift.imports,
                      components=(component(comp, lift),), uses=(PSS_UVM,))


def _block(b: ConstraintBlock, root: Optional[str]) -> ir.ConstraintBlock:
    items = tuple(_rel(c, root) for c in b.items)
    return ir.ConstraintBlock(b.name, items)


def _rel(c: object, root: Optional[str]) -> object:
    if root is None or not isinstance(c, ir.Residual) or c.loc is None \
            or not os.path.isabs(c.loc.file):
        return c
    rel = os.path.relpath(c.loc.file, root).replace(os.sep, "/")
    return dataclasses.replace(c, loc=dataclasses.replace(c.loc, file=rel))

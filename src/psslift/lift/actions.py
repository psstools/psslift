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
  are left out; the constraints that use them are already residual. So is
  one that has only residual constraints (``RandField.sv_only``): it is in
  ``ActionsLift.unpassed`` and SV ``randomize`` chooses it.
- An object that the sequence holds in a plain handle and only reads
  (``Field.obj``) is a ``rand`` field of the action, of a struct
  ``<cls>_s`` with the object's rand fields, settings and constraints.
- No action claims its sequencer: two actions on one sequencer may run in
  parallel, and UVM arbitration orders their items.
- A compositional sequence (``BodyClass.COMPOSITIONAL``; ``config.apply``
  keeps it only with ``activities`` on) is a compound action: its rand
  fields and constraints, and its activity with each ``model.Start`` as
  ``do <action> [with {...}]`` (``to_activity``); no import or exec. Its
  started classes lift with it.
- A concrete action calls ``psslift_<cls>(component_h, <lifted rand fields in
  declaration order>)``. When the sequence has outputs of a scalar type, that
  call returns an id of this run (``psslift_seq``), and
  ``psslift_<cls>_get_<f>(psslift_seq)`` reads each one (sv-api returns one
  64-bit word per call); the id keeps parallel runs apart. ``component_h`` is
  the handle pss-uvm-pkg's ``uvm_component_c`` holds of the UVM component.
- Import parameters are scalars of at most 64 bits, as sv-api passes them
  (and PSS function parameters cannot be arrays): a fixed array passes one
  parameter per element (``t_fixed_0``...), a struct one per member
  (``t_struct_lo``). A wider field is not passed; it is listed in
  ``ActionsLift.unpassed`` and the glue leaves it to SV ``randomize``.
- Imports are at file scope (pssc does not take an import inside a
  component), and one call passes at most 16 arguments (pssc's bytecode
  limit): when ``component_h`` and the parameters do not fit, the leading ones go
  first through ``psslift_<cls>_args<k>(...)`` calls. The first returns an id
  of this set of values (``psslift_args``), which the later ones and the
  call that starts the sequence take.
- Residual locations print relative to *root* when given.

This module is pure: it reads the model and builds ``ir``; it never sees
pyslang.
"""
from __future__ import annotations

import dataclasses
import os
from dataclasses import dataclass
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from psslift.lift import ir
from psslift.model import (
    BodyClass, ConstraintBlock, Field, ObjClass, RandField, SeqClass, Start)

#: pss-uvm-pkg's PSS package, the base of every lifted component in it, and
#: that base's handle of the UVM component.
PSS_UVM = "pss_uvm_pkg"
COMPONENT = "uvm_component_c"
HANDLE = "component_h"

#: Most arguments pssc passes to one platform call.
MAX_ARGS = 16

#: The exec-body variables, and import parameters, with the id of a set of
#: values sent ahead and of a run whose outputs are read back.
ARGS_ID = "psslift_args"
SEQ_ID = "psslift_seq"
#: The type of both: a number the glue counts up. Not a chandle, which SV
#: cannot make from a number.
ID = ir.Bit(64)

#: Names the generated task has itself (``status`` is sv-api's name for a
#: result); a parameter for a field of that name gets a ``_`` after it.
_TAKEN = {HANDLE, ARGS_ID, SEQ_ID, "status", "seq", "seqr", "seq_base"}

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
_HIDDEN = "§6.4: protected or local in its class"
_UNSEEN = "§6.4: PSS sees none of its constraints"
_COMPOUND = "§6.4: the action is an activity"

#: One import parameter: its name, PSS type and the field part it passes
#: (``t_fixed_0``, ``bit[8]``, ``t_fixed[0]``).
Arg = Tuple[str, ir.Type, ir.Expr]


@dataclass(frozen=True)
class ImportArgs:
    """How a concrete sequence's rand fields and settings reach SV: ``chunks`` go first
    through ``psslift_<cls>_args<k>`` calls (from the second on with the id the
    first returned), ``last`` with the handle, and that id if there are
    chunks, in the ``psslift_<cls>`` call; ``unpassed`` names the fields that
    are too wide, that the glue cannot name (``RandField.hidden``) or whose
    constraints PSS does not see (``sv_only``)."""
    chunks: Tuple[Tuple[Arg, ...], ...]
    last: Tuple[Arg, ...]
    unpassed: Tuple[str, ...] = ()


def import_args(s: SeqClass, decls: Mapping[str, object]) -> ImportArgs:
    """The import parameters of *s*; *decls* maps struct names to their
    ``StructDecl``. The SV glue (``sv_writer``) reads the same plan."""
    flat, wide = _rand_args(s.rand_fields, decls)
    flat += [(f.name, f.pss_type, ir.Ref(f.name)) for f in settings(s)]
    for h in objects(s):
        flat += [(f"{h.name}_{n}", t, _within(h.name, e)) for n, t, e in
                 _rand_args(h.obj.rand_fields, decls)[0]
                 + [(f.name, f.pss_type, ir.Ref(f.name))
                    for f in settings(h.obj)]]
    flat = [(f"{n}_" if n in _TAKEN else n, t, e) for n, t, e in flat]
    chunks: List[Tuple[Arg, ...]] = []
    while len(flat) > MAX_ARGS - (2 if chunks else 1):  # the handle, the id
        n = MAX_ARGS - (1 if chunks else 0)
        chunks.append(tuple(flat[:n]))
        flat = flat[n:]
    return ImportArgs(chunks=tuple(chunks), last=tuple(flat),
                      unpassed=tuple(wide))


def _rand_args(fields: Sequence[RandField], decls: Mapping[str, object]
               ) -> Tuple[List[Arg], List[str]]:
    """The parameters for *fields*, and the names of those not passed."""
    flat: List[Arg] = []
    wide: List[str] = []
    for f in fields:
        if f.pss_type is None or f.disabled:
            continue
        parts = None if f.hidden or f.sv_only else \
            _flatten(f.name, f.pss_type, ir.Ref(f.name), decls)
        if parts is None:
            wide.append(f.name)
        else:
            flat += parts
    return flat, wide


def _within(handle: str, e: ir.Expr) -> ir.Expr:
    """Field part *e* of an object as a part of the field *handle*."""
    if isinstance(e, ir.Ref):
        return ir.Member(ir.Ref(handle), e.name)
    return dataclasses.replace(e, base=_within(handle, e.base))


def objects(s: SeqClass) -> List[Field]:
    """The handles of *s* whose object the glue creates (``Field.obj``). An
    activity does not run the SV body that reads them."""
    if s.body is BodyClass.COMPOSITIONAL:
        return []
    return [f for f in s.settings if f.obj is not None]


def _object_struct(o: ObjClass, root: Optional[str],
                   decls: Dict[str, object]) -> str:
    """The name in *decls* of the struct for *o*, added when it is new."""
    rand = [f for f in o.rand_fields if f.pss_type is not None
            and not f.disabled and not f.sv_only]
    sets = settings(o)
    for f in rand + sets:
        for d in f.pss_decls:
            decls.setdefault(d.name, d)
    name = f"{short_name(o.cls)}_s"
    d = ir.StructDecl(
        name, tuple(ir.Field(f.name, f.pss_type, rand=True)
                    for f in rand + sets),
        constraints=tuple(_block(b, root) for b in o.constraints),
        defaults=tuple((f.name, f.default) for f in sets),
        comment=f"The contents of a {o.cls}")
    if decls.get(name, d) != d:           # the same class name in two packages
        name = o.cls.replace("::", "_") + "_s"
        d = dataclasses.replace(d, name=name)
    decls[name] = d
    return name


def settings(s: Union[SeqClass, ObjClass]) -> List[Field]:
    """The settings of *s* that are fields of its action: ``rand`` with a
    ``default``, so that the SV value holds unless the user says otherwise.
    An activity does not run the SV body that reads them, and has only those
    that its constraints read."""
    out = [f for f in s.settings if f.default is not None]
    if isinstance(s, SeqClass) and s.body is BodyClass.COMPOSITIONAL:
        read = ir.names(tuple(c for b in s.constraints for c in b.items
                              if not isinstance(c, ir.Residual)))
        out = [f for f in out if f.name in read]
    return out


def scalar_outputs(s: SeqClass) -> List[Field]:
    """The outputs of *s* that a getter can return."""
    return [f for f in s.outputs if isinstance(f.pss_type, _SCALAR)]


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
    for s in seqs:
        if s.body not in (BodyClass.LEAF, BodyClass.COMPOSITIONAL):
            continue
        cur: Optional[SeqClass] = s
        while cur is not None and cur.cls not in lifted:
            lifted[cur.cls] = cur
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
                if f.pss_type is not None and not f.disabled
                and not f.sv_only]
        outs = scalar_outputs(s)
        sets = settings(s)
        objs = objects(s)
        if compound:
            unpassed += [(s.cls, f.name, _COMPOUND) for f in s.settings
                         if f.refusal is None and f not in sets]
        for f in rand + outs + sets:
            for d in f.pss_decls:
                decls.setdefault(d.name, d)
        have, base_sets = set(), {}
        if base is not None:
            have = {f.name for f in base.outputs}
            b: Optional[SeqClass] = base
            while b is not None:
                have |= {f.name for f in b.rand_fields if not f.sv_only}
                b = lifted.get(b.base) if b.base else None
            base_sets = {f.name: f.default for f in settings(base)}
            have |= set(base_sets) | {f.name for f in objects(base)}
        fields = [ir.Field(f.name, f.pss_type, rand=True)
                  for f in rand if f.name not in have]
        fields += [ir.Field(f.name, f.pss_type, rand=True)
                   for f in sets if f.name not in have]
        for h in objs:
            t = ir.StructRef(_object_struct(h.obj, root, decls))
            if h.name not in have:
                fields.append(ir.Field(h.name, t, rand=True))
        fields += [ir.Field(f.name, f.pss_type)
                   for f in outs if f.name not in have]
        base_blocks = set() if base is None else \
            {(b.name, b.declared_in) for b in base.constraints}
        blocks = tuple(_block(b, root) for b in s.constraints
                       if (b.name, b.declared_in) not in base_blocks)
        execs: Tuple[ir.Exec, ...] = ()
        if s.body is BodyClass.LEAF:
            plan = import_args(s, decls)
            unpassed += _why(s, plan.unpassed)
            for h in objs:
                unpassed += _why(h.obj, _rand_args(h.obj.rand_fields, decls)[1])
            stmts: List[ir.Stmt] = []
            args_id = (ir.Param(ARGS_ID, ID),)
            for k, chunk in enumerate(plan.chunks):
                name = f"{import_name(s.cls)}_args{k}"
                params = tuple(ir.Param(n, t) for n, t, _ in chunk)
                values = tuple(e for _, _, e in chunk)
                if k == 0:
                    imports.append(ir.Import(name, params, ret=ID))
                    stmts.append(ir.Local(ARGS_ID, ID,
                                          ir.Call(name, values)))
                else:
                    imports.append(ir.Import(name, args_id + params))
                    stmts.append(ir.CallStmt(ir.Call(
                        name, (ir.Ref(ARGS_ID),) + values)))
            path = seqr_path(s, by_name, sequencers)
            params = (ir.Param(HANDLE, ir.Chandle()),)
            values = (handle if path is None else
                      ir.Call("pss_uvm_find", (ir.StrLit(path),)),)
            if plan.chunks:
                params += args_id
                values += (ir.Ref(ARGS_ID),)
            params += tuple(ir.Param(n, t) for n, t, _ in plan.last)
            start = ir.Call(import_name(s.cls),
                            values + tuple(e for _, _, e in plan.last))
            imports.append(ir.Import(import_name(s.cls), params,
                                     ret=ID if outs else None))
            stmts.append(ir.Local(SEQ_ID, ID, start) if outs
                         else ir.CallStmt(start))
            for f in outs:
                g = getter_name(s.cls, f.name)
                imports.append(ir.Import(g, (ir.Param(SEQ_ID, ID),),
                                         ret=f.pss_type))
                stmts.append(ir.Assign(ir.Ref(f.name),
                                       ir.Call(g, (ir.Ref(SEQ_ID),))))
            execs = (ir.Exec("body", tuple(stmts)),)
        actions.append(ir.Action(
            action_name(s.cls, renames),
            extends=action_name(base.cls, renames) if base else None,
            abstract=not concrete,
            fields=tuple(fields),
            constraints=blocks,
            execs=execs,
            defaults=tuple((f.name, f.default) for f in sets
                           if base_sets.get(f.name) != f.default),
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
        unpassed=tuple(dict.fromkeys(unpassed)),
    )


def _why(s: Union[SeqClass, ObjClass], names: Sequence[str]
         ) -> List[Tuple[str, str, str]]:
    """``ActionsLift.unpassed`` for the rand fields *names* of *s*."""
    why = {f.name: _HIDDEN if f.hidden else _UNSEEN
           for f in s.rand_fields if f.hidden or f.sv_only}
    return [(s.cls, n, why.get(n, _WIDE)) for n in names]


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
    file scope; the shape of design §6.4, §6.5 places them). Its parent sets
    ``fullname``, here to the sequencer itself."""
    return ir.Component(
        name,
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

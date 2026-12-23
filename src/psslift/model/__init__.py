"""psslift.model: pyslang Compilation -> LiftModel (design §5).

With psslift.frontend, the only code that imports pyslang
(tests/unit/test_layering.py).

The dataclasses here are what the lifter sees: frozen, pyslang-free, and
each with the ``Loc`` of the SV it came from. Classes are named by their
lexical path (``pkg::name``); collections are tuples so the items hash.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional, Tuple

from psslift.lift import ir
from psslift.loc import Loc
from psslift.report import Row


class BodyClass(str, Enum):
    """What a sequence's ``body`` does, which decides how it lifts (§6.4, §6.6)."""
    LEAF = "leaf"                    # randomizes and sends items: a leaf action
    COMPOSITIONAL = "compositional"  # starts other sequences: an activity (P3a)
    REACTIVE = "reactive"            # forever / response loop: left in the bench
    ABSTRACT = "abstract"            # virtual class: never started itself


@dataclass(frozen=True)
class Field:
    """A non-rand class property; in ``SeqClass.outputs`` a candidate result.

    ``pss_type``, ``pss_decls``, ``notes`` and ``refusal`` are as in
    ``RandField``. In ``SeqClass.settings`` it is an input: ``default`` is the
    value it has when nobody sets it, ``obj`` the contents of the object to
    create for a handle, or ``refusal`` says why PSS cannot set it.
    """
    name: str
    sv_type: str
    declared_in: str
    loc: Optional[Loc]
    pss_type: Optional[ir.Type] = None
    pss_decls: Tuple[object, ...] = ()
    notes: Tuple[Row, ...] = ()
    refusal: Optional[Row] = None
    default: Optional[ir.Expr] = None
    obj: Optional["ObjClass"] = None


@dataclass(frozen=True)
class RandField:
    """A ``rand``/``randc`` property, inherited ones included.

    ``declared_in`` is the class that declares it, for the report.
    ``disabled`` is set when the class body calls ``<name>.rand_mode(0)``.
    ``pss_type`` is the PSS type (``model/types.py``, design §6.2), with
    the enum/struct declarations it uses in ``pss_decls``; or ``refusal``
    (a ``type`` report row) says why there is none. ``notes`` are warning
    rows: 4-state, ``randc``, wide, string. ``hidden``: ``protected`` or
    ``local``, so the glue cannot name it. ``sv_only``: PSS sees none of
    its constraints, so SV chooses it (set by ``config.apply``).
    """
    name: str
    sv_type: str
    declared_in: str
    rand_mode: str                   # "rand" | "randc"
    loc: Optional[Loc]
    disabled: bool = False
    pss_type: Optional[ir.Type] = None
    pss_decls: Tuple[object, ...] = ()
    notes: Tuple[Row, ...] = ()
    refusal: Optional[Row] = None
    hidden: bool = False
    sv_only: bool = False


@dataclass(frozen=True)
class ConstraintBlock:
    """A named constraint block. ``items`` holds one PSS IR constraint per SV
    item, lifted or ``ir.Residual`` (``model/constraints.py``, design §6.3);
    ``notes`` are warning rows, such as a dropped ``solve before``."""
    name: str
    declared_in: str
    loc: Optional[Loc]
    kind: str = "hard"               # "hard" | "soft-mixed"
    items: Tuple[object, ...] = ()
    notes: Tuple[Row, ...] = ()
    pure: bool = False
    static: bool = False


@dataclass(frozen=True)
class ObjClass:
    """The class of an object that a sequence holds in a plain handle and
    only reads: PSS chooses its contents. The members are as in
    ``SeqClass``; ``settings`` has no ``obj`` of its own."""
    cls: str
    loc: Optional[Loc]
    rand_fields: Tuple[RandField, ...] = ()
    constraints: Tuple[ConstraintBlock, ...] = ()
    settings: Tuple[Field, ...] = ()


@dataclass(frozen=True)
class Start:
    """A sequence start in a compound body's activity (design §6.6): the
    class started, the walker's sequencer member path (``None``: the own
    sequencer), the inline ``with`` constraints over its fields, and the
    sequencer instance paths it runs on (filled by ``seqr.resolve``)."""
    cls: str
    target: Optional[str]
    with_: Tuple[ir.Constraint, ...] = ()
    loc: Optional[Loc] = None
    seqr: Tuple[str, ...] = ()


@dataclass(frozen=True)
class SeqClass:
    """A class deriving from ``uvm_sequence_base`` (design §5).

    ``compound`` is set when the body is compositional (§6.6,
    ``model/bodies.py``); ``body_refusal`` is the ``body`` row for one
    that starts sequences but has a node outside the activities table,
    at that node. ``activity`` is a compound body (``body`` is
    ``COMPOSITIONAL``) as ``ir`` activity nodes with ``Start`` in place
    of ``ir.Traverse``. ``settings`` are the public non-rand fields that the
    class only reads: whoever starts the sequence sets them. ``endless`` is
    the ``body`` row for a body that loops until another thread stops it.
    """
    cls: str
    base: Optional[str]
    loc: Optional[Loc]
    item_type: Optional[str]
    p_sequencer: Optional[str]
    rand_fields: Tuple[RandField, ...] = ()
    constraints: Tuple[ConstraintBlock, ...] = ()
    outputs: Tuple[Field, ...] = ()
    body: BodyClass = BodyClass.LEAF
    response: bool = False
    compound: bool = False
    body_refusal: Optional[Row] = None
    activity: Tuple[object, ...] = ()
    settings: Tuple[Field, ...] = ()
    endless: Optional[Row] = None


@dataclass(frozen=True)
class SeqrMember:
    """A sequencer an agent (or other component) holds."""
    name: str
    item_type: Optional[str]
    path: str
    loc: Optional[Loc]


@dataclass(frozen=True)
class Agent:
    cls: str
    loc: Optional[Loc]
    sequencers: Tuple[SeqrMember, ...] = ()


@dataclass(frozen=True)
class Inst:
    """A component instance created in ``build_phase``.

    ``member`` is the class member the creation assigns; ``cond`` the text
    of the ``if`` conditions around it (``"is_active == UVM_ACTIVE"``),
    ``None`` when it is always created.
    """
    name: str
    cls: str
    path: str
    loc: Optional[Loc]
    children: Tuple["Inst", ...] = ()
    member: Optional[str] = None
    cond: Optional[str] = None


@dataclass(frozen=True)
class Env:
    cls: str
    inst_path: str
    loc: Optional[Loc]
    children: Tuple[Inst, ...] = ()


@dataclass(frozen=True)
class RegField:
    name: str
    lsb: int
    width: int
    access: str
    loc: Optional[Loc]


@dataclass(frozen=True)
class Reg:
    name: str
    offset: int
    width: int
    loc: Optional[Loc]
    fields: Tuple[RegField, ...] = ()
    access: Optional[str] = None
    array: Optional[Tuple[int, int]] = None   # (count, stride)


@dataclass(frozen=True)
class RegBlock:
    cls: str
    inst: str
    loc: Optional[Loc]
    maps: Tuple[str, ...] = ()
    regs: Tuple[Reg, ...] = ()
    subblocks: Tuple["RegBlock", ...] = ()


@dataclass(frozen=True)
class LiftModel:
    """Everything psslift lifts from one bench."""
    sequences: Tuple[SeqClass, ...] = ()
    agents: Tuple[Agent, ...] = ()
    envs: Tuple[Env, ...] = ()
    reg_blocks: Tuple[RegBlock, ...] = ()

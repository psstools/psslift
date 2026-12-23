"""psslift.toml: the user's answers where inference falls short (design §4, §8).

Every key answers one kind of report row, so a user fixes a report by
copying the row's suggested line (``lift-report`` ``fix``) into
``psslift.toml``:

==============  ===========================================  ==============
key             value                                        answers rows
==============  ===========================================  ==============
``skip``        classes not to lift                          ``body``
``force-lift``  classes to lift as leaf sequences anyway     ``body``
``residual``    ``{class = [constraint block, ...]}`` kept   ``constraint``
                whole in SV, not lifted
``pass``        ``{class = [rand field, ...]}`` PSS chooses  ``type``
                although it sees none of their constraints
``rename``      ``{class = action name}``                    (names)
``sequencer``   ``{class = sequencer UVM path}``             ``sequencer``
``activities``  ``true``: a sequence that only starts        (a choice)
                others becomes an activity (§6.6)
==============  ===========================================  ==============

Classes are named as the report names them (``pkg::name``). ``apply``
makes the model reflect the file before lifting; ``lift/report.py`` drops
the rows the file has answered.
"""
from __future__ import annotations

import dataclasses
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, Iterator, Mapping, Set, Tuple, TypeVar, Union

from psslift.lift import ir
from psslift.model import BodyClass, ObjClass, SeqClass, Start

_C = TypeVar("_C", SeqClass, ObjClass)

#: The reason a ``residual`` block's stand-in item carries.
RESIDUAL_REASON = "psslift.toml: residual"


class ConfigError(ValueError):
    """A ``psslift.toml`` key or value psslift does not take."""


@dataclass(frozen=True)
class Config:
    skip: frozenset = frozenset()
    force_lift: frozenset = frozenset()
    residual: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)
    passed: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)
    rename: Mapping[str, str] = field(default_factory=dict)
    sequencer: Mapping[str, str] = field(default_factory=dict)
    activities: bool = False

    def as_activity(self, s: SeqClass) -> bool:
        """Whether *s*, as read, lifts to an activity and not one leaf."""
        return self.activities and s.body is BodyClass.COMPOSITIONAL \
            and s.cls not in self.force_lift

    def is_residual(self, cls: str, block: str) -> bool:
        return block in self.residual.get(cls, ())


def _strs(where: str, v: object) -> Tuple[str, ...]:
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise ConfigError(f"{where}: expected a list of strings")
    return tuple(v)


def _table(where: str, v: object, list_values: bool = False) -> dict:
    if not isinstance(v, dict):
        raise ConfigError(f"{where}: expected a table")
    out: Dict[str, object] = {}
    for k, x in v.items():
        if list_values:
            out[k] = _strs(f"{where}.{k}", x)
        elif isinstance(x, str):
            out[k] = x
        else:
            raise ConfigError(f"{where}.{k}: expected a string")
    return out


def parse(text: str, where: str = "psslift.toml") -> Config:
    try:
        d = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{where}: {e}") from None
    known = {"skip", "force-lift", "residual", "pass", "rename", "sequencer",
             "activities"}
    extra = sorted(set(d) - known)
    if extra:
        raise ConfigError(f"{where}: unknown key {extra[0]!r} "
                          f"(known: {', '.join(sorted(known))})")
    activities = d.get("activities", False)
    if not isinstance(activities, bool):
        raise ConfigError(f"{where}: activities: expected true or false")
    return Config(
        skip=frozenset(_strs(f"{where}: skip", d.get("skip", []))),
        force_lift=frozenset(_strs(f"{where}: force-lift",
                                   d.get("force-lift", []))),
        residual=_table(f"{where}: residual", d.get("residual", {}), True),
        passed=_table(f"{where}: pass", d.get("pass", {}), True),
        rename=_table(f"{where}: rename", d.get("rename", {})),
        sequencer=_table(f"{where}: sequencer", d.get("sequencer", {})),
        activities=activities,
    )


def load(path: Union[str, Path]) -> Config:
    """The ``Config`` in *path*; an empty one when it does not exist."""
    p = Path(path)
    if not p.is_file():
        return Config()
    return parse(p.read_text(), str(p))


def apply(cfg: Config, seqs: Iterable[SeqClass]) -> Tuple[SeqClass, ...]:
    """*seqs* as *cfg* says: ``skip`` classes gone, ``force-lift`` classes
    leaf, compositional ones too unless ``activities`` is on, ``residual``
    blocks one residual item each, and ``sv_only`` set on the rand fields
    whose limits PSS cannot see (``_sv_only``). ``rename`` goes to
    ``lift_actions``; ``sequencer`` to the binding (§6.5)."""
    out = []
    for s in seqs:
        if s.cls in cfg.skip:
            continue
        if (s.body is BodyClass.REACTIVE and s.cls in cfg.force_lift) or \
                (s.body is BodyClass.COMPOSITIONAL and not cfg.as_activity(s)):
            s = dataclasses.replace(s, body=BodyClass.LEAF, activity=())
        s = _residual(cfg, s)
        out.append(dataclasses.replace(s, settings=tuple(
            f if f.obj is None else dataclasses.replace(f, obj=_sv_only(
                _residual(cfg, f.obj), set(cfg.passed.get(f.obj.cls, ()))))
            for f in s.settings)))
    given: Dict[str, Set[str]] = {}      # by the `with` of an activity
    for s in out:
        if s.body is BodyClass.COMPOSITIONAL:
            for st in _starts(s.activity):
                given.setdefault(st.cls, set()).update(ir.names(st.with_))
    return tuple(_sv_only(s, given.get(s.cls, set())
                          | set(cfg.passed.get(s.cls, ()))) for s in out)


def _residual(cfg: Config, s: _C) -> _C:
    """*s* with the blocks that *cfg* names as one residual item each."""
    return dataclasses.replace(s, constraints=tuple(
        dataclasses.replace(b, items=(ir.Residual(
            f"constraint {b.name}", b.loc, RESIDUAL_REASON,
            tuple(sorted(ir.names(b.items)))),))
        if cfg.is_residual(b.declared_in, b.name) else b
        for b in s.constraints))


def _starts(x: object) -> Iterator[Start]:
    if isinstance(x, Start):
        yield x
    elif isinstance(x, tuple):
        for y in x:
            yield from _starts(y)
    elif dataclasses.is_dataclass(x) and not isinstance(x, type):
        for f in dataclasses.fields(x):
            yield from _starts(getattr(x, f.name))


def _sv_only(s: _C, keep: Set[str]) -> _C:
    """*s* with the rand fields marked that have constraints, all of them
    residual: PSS would choose any value of the type, and SV refuse most of
    them. Not for an activity, which no SV ``randomize`` serves."""
    if isinstance(s, SeqClass) and s.body is BodyClass.COMPOSITIONAL:
        return s
    items = [c for b in s.constraints for c in b.items
             if not isinstance(c, ir.Comment)]
    unseen = ir.names(tuple(c for c in items if isinstance(c, ir.Residual))) \
        - ir.names(tuple(c for c in items if not isinstance(c, ir.Residual))) \
        - keep
    return dataclasses.replace(s, rand_fields=tuple(
        dataclasses.replace(f, sv_only=True) if f.name in unseen else f
        for f in s.rand_fields))

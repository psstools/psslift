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
from typing import Dict, Iterable, Mapping, Tuple, Union

from psslift.lift import ir
from psslift.model import BodyClass, SeqClass

#: The reason a ``residual`` block's stand-in item carries.
RESIDUAL_REASON = "psslift.toml: residual"


class ConfigError(ValueError):
    """A ``psslift.toml`` key or value psslift does not take."""


@dataclass(frozen=True)
class Config:
    skip: frozenset = frozenset()
    force_lift: frozenset = frozenset()
    residual: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)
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
    known = {"skip", "force-lift", "residual", "rename", "sequencer",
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
    blocks one residual item each. ``rename`` goes to
    ``lift_actions``; ``sequencer`` to the binding (§6.5)."""
    out = []
    for s in seqs:
        if s.cls in cfg.skip:
            continue
        if (s.body is BodyClass.REACTIVE and s.cls in cfg.force_lift) or \
                (s.body is BodyClass.COMPOSITIONAL and not cfg.as_activity(s)):
            s = dataclasses.replace(s, body=BodyClass.LEAF, activity=())
        if any(cfg.is_residual(b.declared_in, b.name) for b in s.constraints):
            s = dataclasses.replace(s, constraints=tuple(
                dataclasses.replace(b, items=(ir.Residual(
                    f"constraint {b.name}", b.loc, RESIDUAL_REASON),))
                if cfg.is_residual(b.declared_in, b.name) else b
                for b in s.constraints))
        out.append(s)
    return tuple(out)

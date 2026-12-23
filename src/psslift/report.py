"""Report rows (design §8).

Each thing psslift could not read or lift becomes a ``Row``. This module
only holds the row shape the reader and the lifter produce;
``psslift.lift.report`` gathers the rows and writes ``lift-report.json``/
``.md``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .loc import Loc

#: Row categories. ``elaboration``: the bench did not read or compile;
#: the rest are design §8's.
CATEGORIES = ("elaboration", "type", "constraint", "body", "sequencer",
              "reg", "override")


@dataclass(frozen=True)
class Row:
    category: str
    reason: str
    loc: Optional[Loc] = None
    severity: str = "error"          # "error" | "warning" | "info"
    fix: Optional[str] = None        # the psslift.toml line that resolves it

    def __post_init__(self):
        if self.category not in CATEGORIES:
            raise ValueError(f"unknown report category {self.category!r}")
        if self.severity not in ("error", "warning", "info"):
            raise ValueError(f"unknown severity {self.severity!r}")

    def __str__(self) -> str:
        where = f"{self.loc}: " if self.loc else ""
        return f"{where}{self.severity}: [{self.category}] {self.reason}"

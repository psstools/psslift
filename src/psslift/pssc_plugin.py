"""The ``pssc.sources`` contributor (design §7.3).

pssc asks each contributor about every source path it is given; returning
None declines the path. Inert until pssc has the ``pssc.sources`` group
(plan step P0), and it declines everything until the lift lands (P1c).
psslift never imports pssc; pssc imports this.
"""
from __future__ import annotations

from typing import Any, Optional


def lift(path: str, opts: Any) -> Optional[list[tuple[str, str]]]:
    """Return ``[(unit_name, pss_text), ...]`` for a bench psslift claims,
    or None to leave *path* to pssc."""
    return None

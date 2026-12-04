"""SV source locations (design §5, §8).

``Loc`` is what every model item and report row carries. ``loc_of`` builds one
from a slang ``SourceLocation``; it only calls methods on the source manager
it is given, so this module does not import pyslang.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

#: Bound on macro-expansion nesting walked by ``loc_of`` (a guard, not a limit
#: any real bench reaches).
MAX_DEPTH = 64


@dataclass(frozen=True)
class Loc:
    """A place in the user's SV source.

    For code that came from a macro, ``file``/``line``/``col`` are where the
    user invoked it and ``macro`` is the name they wrote (the outermost
    macro, e.g. ``uvm_do_with`` rather than a macro it expands into).
    """
    file: str
    line: int
    col: int
    macro: Optional[str] = None

    def __str__(self) -> str:
        s = f"{self.file}:{self.line}:{self.col}"
        return f"{s} (in `{self.macro})" if self.macro else s


def loc_of(source_manager: Any, location: Any) -> Optional[Loc]:
    """The ``Loc`` of slang *location*, or ``None`` when it has none.

    A macro location is walked out through ``getExpansionLoc`` to the
    invocation site, not resolved with ``getFullyOriginalLoc``: that gives
    where the token was written, which for a macro body is the macro's own
    header, so every expansion would report the same line.
    """
    if location is None or source_manager is None:
        return None
    try:
        if location.buffer.id == 0:
            return None
    except AttributeError:
        return None
    macro = None
    for _ in range(MAX_DEPTH):
        if not source_manager.isMacroLoc(location):
            break
        name = source_manager.getMacroName(location)
        if name:
            macro = str(name)
        location = source_manager.getExpansionLoc(location)
    return Loc(file=str(source_manager.getFullPath(location.buffer)),
               line=int(source_manager.getLineNumber(location)),
               col=int(source_manager.getColumnNumber(location)),
               macro=macro)

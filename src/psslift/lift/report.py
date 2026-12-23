"""lift-report.json, lift-report.md, psslift.toml.suggested (design §8).

``build`` gathers, for one lift, a status for every sequence class and
every constraint block, and a ``Row`` for every thing psslift could not
read, lift or pass: frontend diagnostics, refused and noted fields,
residual constraint items, fields too wide to pass, ``rand_mode(0)``
fields a derived action still inherits as rand, and sequences left in the
bench. Rows that ``psslift.toml`` answers are left out; each row that a
``psslift.toml`` key could answer carries that line as ``fix``.

``to_json`` follows ``docs/schemas/lift-report.schema.json`` (``FORMAT``,
``VERSION``); ``to_md`` is the same for people; ``suggested`` collects the
``fix`` lines into one TOML file that ``psslift.config`` reads.

Locations print relative to *root* when they lie under it. Pure: no
pyslang.
"""
from __future__ import annotations

import dataclasses
import json
import os
from collections import Counter
from dataclasses import dataclass
from typing import Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple

from psslift.__version__ import version
from psslift.config import Config
from psslift.lift import ir
from psslift.lift.actions import _COMPOUND, _UNSEEN, ActionsLift
from psslift.loc import Loc
from psslift.model import BodyClass, ObjClass, SeqClass
from psslift.report import CATEGORIES, Row

FORMAT = "psslift-lift-report"
VERSION = 1

#: Categories that make ``psslift uvm --strict`` fail (design §8).
STRICT = ("constraint", "body")

#: What psslift cannot see in the text (design §6.1); the report's header.
LIMITS = (
    "psslift reads the declared classes. It cannot see which factory "
    "override is in force at run time: the glue creates each sequence "
    "through type_id::create, so an override applies at run time and its "
    "extra constraints are enforced by SV randomize, not by the PSS model.",
    "Values a test sets in config_db are not seen. A sequence whose body "
    "reads config_db is lifted as a leaf; the value stays in the bench.",
)


@dataclass(frozen=True)
class Entry:
    """A report row and the class it belongs to, if any."""
    row: Row
    cls: Optional[str] = None


@dataclass(frozen=True)
class BlockStatus:
    name: str
    loc: Optional[Loc]
    status: str          # lifted | partial | residual | residual-config
    lifted: int
    residual: int


@dataclass(frozen=True)
class ClassStatus:
    cls: str
    loc: Optional[Loc]
    body: str
    status: str          # lifted | base | not-lifted | skipped
    action: Optional[str]
    constraints: Tuple[BlockStatus, ...] = ()


@dataclass(frozen=True)
class Report:
    classes: Tuple[ClassStatus, ...]
    rows: Tuple[Entry, ...]

    def count(self, severity: str) -> int:
        return sum(1 for e in self.rows if e.row.severity == severity)

    def strict_failures(self) -> int:
        """Rows that fail ``--strict``: those of category ``STRICT`` that
        are errors or that a ``psslift.toml`` line answers. A warning with
        no fix (a dropped ``solve before``) has nothing to act on."""
        return sum(1 for e in self.rows if e.row.category in STRICT
                   and (e.row.severity == "error" or e.row.fix))


def _rel(loc: Optional[Loc], root: Optional[str]) -> Optional[Loc]:
    if loc is None or root is None or not os.path.isabs(loc.file):
        return loc
    rel = os.path.relpath(loc.file, root)
    if rel.startswith(os.pardir):
        return loc
    return dataclasses.replace(loc, file=rel.replace(os.sep, "/"))


def _toml_key(s: str) -> str:
    return json.dumps(s)


def _skip_fix(cls: str) -> str:
    return f"skip = [{_toml_key(cls)}]"


def _residual_fix(cls: str, block: str) -> str:
    return f"residual.{_toml_key(cls)} = [{_toml_key(block)}]"


def _short(cls: str) -> str:
    return cls.rsplit("::", 1)[-1]


def _body_row(s: SeqClass) -> Optional[Row]:
    if s.body is BodyClass.REACTIVE:
        why = ("§6.4: reactive body (forever or response loop): left in the "
               "bench; skip it, or force-lift it if it is a leaf")
    else:
        return None
    return Row("body", why, s.loc, severity="warning", fix=_skip_fix(s.cls))


def _starts_row(s: SeqClass) -> Row:
    return Row("body", "§6.6: starts other sequences: lifted as one action. "
               "PSS does not know what else its body uses (such as DMA "
               "channels), so running it in parallel with other actions may "
               "conflict", s.loc, severity="info")


def _residuals(items: Iterable[object]) -> List[ir.Residual]:
    return [c for c in items if isinstance(c, ir.Residual)]


def _object_rows(o: ObjClass, cfg: Config) -> Iterator[Row]:
    """The rows about the contents of an object that a sequence holds."""
    for b in o.constraints:
        if cfg.is_residual(b.declared_in, b.name):
            continue
        for c in _residuals(b.items):
            yield Row("constraint", c.reason or "§6.3: not lifted", c.loc,
                      fix=_residual_fix(b.declared_in, b.name))
        yield from b.notes
    for f in o.rand_fields + o.settings:
        if f.refusal is not None:
            yield f.refusal
        yield from f.notes


def build(seqs: Sequence[SeqClass], lift: ActionsLift, *,
          diags: Sequence[Row] = (), cfg: Optional[Config] = None,
          root: Optional[str] = None, tree: Sequence[Row] = (),
          handles: Optional[Mapping[str, str]] = None) -> Report:
    """The report for lifting *seqs* (as read, before ``config.apply``)
    into *lift* under *cfg*; *diags* are the frontend's rows, *tree* those
    of the component tree, sequencer binding and placement. *handles* maps
    a virtual sequence to the member that the glue sets to its component."""
    handles = handles or {}
    cfg = cfg or Config()
    actions = dict(lift.classes)
    by_name = {s.cls: s for s in seqs}
    rows: List[Entry] = [Entry(r) for r in diags] + [Entry(r) for r in tree]
    classes: List[ClassStatus] = []

    def add(r: Optional[Row], cls: Optional[str]) -> None:
        if r is not None:
            rows.append(Entry(r, cls))

    for s in sorted(seqs, key=lambda s: s.cls):
        if s.cls in cfg.skip:
            classes.append(ClassStatus(s.cls, s.loc, s.body.value, "skipped",
                                       None))
            continue
        action = actions.get(s.cls)
        if action is None:
            status = "not-lifted"
            if s.cls not in cfg.force_lift:
                add(_body_row(s), s.cls)
        else:
            status = "base" if s.body not in (BodyClass.LEAF,
                                              BodyClass.COMPOSITIONAL) and \
                s.cls not in cfg.force_lift else "lifted"
        blocks = []
        own = [b for b in s.constraints
               if b.declared_in == s.cls or b.declared_in not in by_name]
        for b in own:
            if cfg.is_residual(b.declared_in, b.name):
                blocks.append(BlockStatus(b.name, b.loc, "residual-config",
                                          0, len(b.items)))
                continue
            res = _residuals(b.items)
            lifted = sum(1 for c in b.items
                         if not isinstance(c, (ir.Residual, ir.Comment)))
            st = "lifted" if not res else "residual" if not lifted \
                else "partial"
            blocks.append(BlockStatus(b.name, b.loc, st, lifted, len(res)))
            if action is not None:
                for c in res:
                    add(Row("constraint", c.reason or "§6.3: not lifted",
                            c.loc, fix=_residual_fix(b.declared_in, b.name)),
                        s.cls)
            for n in b.notes:
                add(n, s.cls)
        body = s.body
        if body is BodyClass.COMPOSITIONAL and not cfg.as_activity(s):
            body = BodyClass.LEAF
        classes.append(ClassStatus(s.cls, s.loc, body.value, status, action,
                                   tuple(blocks)))
        if action is None:
            continue
        if cfg.activities and s.cls not in cfg.force_lift:
            add(s.body_refusal, s.cls)       # asked for an activity, got none
        if (s.compound or s.body_refusal) and not cfg.as_activity(s):
            add(_starts_row(s), s.cls)
        if status == "lifted" and not cfg.as_activity(s):
            add(s.endless, s.cls)
        for f in list(s.rand_fields) + list(s.outputs):
            if f.declared_in == s.cls or f.declared_in not in by_name:
                add(f.refusal, s.cls)
                for n in f.notes:
                    add(n, s.cls)
        if body is not BodyClass.ABSTRACT and status == "lifted":
            for f in s.settings:
                if handles.get(s.cls) != f.name:
                    add(f.refusal, s.cls)
                if f.obj is not None and cfg.as_activity(s):
                    continue             # not filled: in lift.unpassed
                for n in f.notes:
                    add(n, f.declared_in if f.declared_in in actions
                        else s.cls)
                if f.obj is not None:
                    for r in _object_rows(f.obj, cfg):
                        add(r, f.obj.cls)
        base = by_name.get(s.base) if s.base else None
        for f in s.rand_fields:
            if f.disabled and f.pss_type is not None and base is not None \
                    and base.cls in actions and any(
                        g.name == f.name and not g.disabled
                        for g in base.rand_fields):
                add(Row("type",
                        f"§6.4: `{f.name}.rand_mode(0)` in {_short(s.cls)}, but "
                        f"{actions[s.cls]} inherits `{f.name}` as rand from "
                        f"{actions[base.cls]}: the PSS value is not passed and "
                        "SV keeps its own", f.loc, severity="warning"), s.cls)
    fields = {(s.cls, f.name): f for s in seqs
              for f in s.rand_fields + s.settings}
    fields.update({(h.obj.cls, f.name): f for s in seqs for h in s.settings
                   if h.obj is not None for f in h.obj.rand_fields})
    for cls, name, why in lift.unpassed:
        wide = fields.get((cls, name))
        then = "it cannot be set from PSS" if why == _COMPOUND else \
            "SV randomize chooses it"
        fix = f"pass.{_toml_key(cls)} = [{_toml_key(name)}]" \
            if why == _UNSEEN else None
        add(Row("type", f"{why}: `{name}` is not passed; {then}",
                wide.loc if wide else None, severity="warning", fix=fix), cls)

    seen = set()
    out = []
    for e in rows:
        e = Entry(dataclasses.replace(e.row, loc=_rel(e.row.loc, root)), e.cls)
        key = (e.row.category, e.row.reason, e.row.loc)
        if key not in seen:
            seen.add(key)
            out.append(e)
    classes = [dataclasses.replace(c, loc=_rel(c.loc, root), constraints=tuple(
        dataclasses.replace(b, loc=_rel(b.loc, root)) for b in c.constraints))
        for c in classes]
    return Report(tuple(classes), tuple(out))


def _loc(loc: Optional[Loc]) -> Optional[dict]:
    if loc is None:
        return None
    d = {"file": loc.file, "line": loc.line, "col": loc.col}
    if loc.macro:
        d["macro"] = loc.macro
    return d


def to_json(rep: Report) -> dict:
    cats = Counter(e.row.category for e in rep.rows)
    return {
        "format": FORMAT,
        "version": VERSION,
        "psslift": version,
        "limits": list(LIMITS),
        "summary": {
            "errors": rep.count("error"),
            "warnings": rep.count("warning"),
            "strict_failures": rep.strict_failures(),
            "categories": {c: cats[c] for c in CATEGORIES if cats[c]},
        },
        "classes": [{
            "cls": c.cls, "loc": _loc(c.loc), "body": c.body,
            "status": c.status, "action": c.action,
            "constraints": [{
                "name": b.name, "loc": _loc(b.loc), "status": b.status,
                "lifted": b.lifted, "residual": b.residual,
            } for b in c.constraints],
        } for c in rep.classes],
        "rows": [{
            "category": e.row.category, "severity": e.row.severity,
            "reason": e.row.reason, "cls": e.cls, "loc": _loc(e.row.loc),
            "fix": e.row.fix,
        } for e in rep.rows],
    }


def _md_cell(s: object) -> str:
    return "" if s is None else str(s).replace("|", "\\|")


def to_md(rep: Report) -> str:
    out = ["# psslift lift report", "",
           f"psslift {version}. {len(rep.classes)} sequence classes, "
           f"{rep.count('error')} errors, {rep.count('warning')} warnings, "
           f"{rep.strict_failures()} rows that fail `--strict`.", "",
           "## What psslift cannot see", ""]
    out += [f"- {t}" for t in LIMITS]
    out += ["", "## Classes", "",
            "| class | body | status | action | constraints |",
            "|---|---|---|---|---|"]
    for c in rep.classes:
        blocks = ", ".join(f"{b.name}: {b.status}" for b in c.constraints)
        out.append(f"| `{c.cls}` | {c.body} | {c.status} | "
                   f"{_md_cell(c.action)} | {_md_cell(blocks)} |")
    out += ["", "## Rows", ""]
    if not rep.rows:
        out.append("None.")
    for cat in CATEGORIES:
        es = [e for e in rep.rows if e.row.category == cat]
        if not es:
            continue
        out += [f"### {cat}", "",
                "| where | severity | class | reason | psslift.toml |",
                "|---|---|---|---|---|"]
        for e in es:
            fix = f"`{e.row.fix}`" if e.row.fix else ""
            cls = f"`{e.cls}`" if e.cls else ""
            out.append(f"| {_md_cell(e.row.loc)} | {e.row.severity} | {cls} | "
                       f"{_md_cell(e.row.reason)} | {_md_cell(fix)} |")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def suggested(rep: Report) -> str:
    """Every row's ``fix`` as one ``psslift.toml``, each value commented
    with the row it answers. Copy the lines you agree with."""
    skip: Dict[str, List[Entry]] = {}
    residual: Dict[str, Dict[str, List[Entry]]] = {}
    passed: Dict[str, Dict[str, List[Entry]]] = {}
    seqr: Dict[str, Tuple[str, Entry]] = {}
    for e in rep.rows:
        if e.row.fix and e.row.fix.startswith("sequencer."):
            key, _, val = e.row.fix[len("sequencer."):].partition(" = ")
            seqr.setdefault(json.loads(key), (json.loads(val), e))
        if not e.row.fix or e.cls is None:
            continue
        if e.row.fix.startswith("skip"):
            skip.setdefault(e.cls, []).append(e)
        elif e.row.fix.startswith("residual."):
            cls, block = _parse_fix(e.row.fix)
            residual.setdefault(cls, {}).setdefault(block, []).append(e)
        elif e.row.fix.startswith("pass."):
            cls, name = _parse_fix(e.row.fix)
            passed.setdefault(cls, {}).setdefault(name, []).append(e)
    out = ["# psslift.toml.suggested: one entry per lift-report row that a",
           "# psslift.toml line answers. Copy the ones you agree with into",
           "# psslift.toml; each row it answers leaves the report.", ""]
    if skip:
        out.append("skip = [")
        for cls, es in sorted(skip.items()):
            out.append(f"  {_toml_key(cls)},  # {_why(es[0])}")
        out.append("]")
    for title, table in ("residual", residual), ("pass", passed):
        if table:
            out += ["", f"[{title}]"]
        for cls, blocks in sorted(table.items()):
            out.append(f"{_toml_key(cls)} = [")
            for b, es in sorted(blocks.items()):
                out.append(f"  {_toml_key(b)},  # {len(es)} row(s): "
                           f"{_why(es[0])}")
            out.append("]")
    if seqr:
        out += ["", "[sequencer]"]
        for cls, (path, e) in sorted(seqr.items()):
            out.append(f"{_toml_key(cls)} = {json.dumps(path)}  # {_why(e)}")
    return "\n".join(out) + "\n"


def _why(e: Entry) -> str:
    where = f"{e.row.loc}: " if e.row.loc else ""
    return (where + e.row.reason).replace("\n", " ")


def _parse_fix(fix: str) -> Tuple[str, str]:
    """``<table>."<class>" = ["<name>"]`` -> the class and the name."""
    key, _, val = fix.partition(".")[2].partition(" = ")
    return json.loads(key), json.loads(val)[0]


def write(rep: Report, out_dir: str, name: str = "lift-report") -> None:
    """``<name>.json``, ``<name>.md`` and ``psslift.toml.suggested`` in
    *out_dir*."""
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, name + ".json"), "w") as f:
        json.dump(to_json(rep), f, indent=2)
        f.write("\n")
    with open(os.path.join(out_dir, name + ".md"), "w") as f:
        f.write(to_md(rep))
    with open(os.path.join(out_dir, "psslift.toml.suggested"), "w") as f:
        f.write(suggested(rep))

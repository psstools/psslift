"""psslift.lift.pss_writer: print a ``PssFile`` as PSS text, deterministically.

The same IR always gives the same bytes: declarations whose order PSS does
not care about (enums, structs, imports, components, resources, pools,
actions) are sorted by name; fields, parameters, constraint items and
statements keep the IR's order. Four-space indent, ``\\n`` line ends, one
trailing newline. Expressions get parentheses only where precedence needs
them.
"""
from __future__ import annotations

import re
from typing import List, Sequence

from psslift.lift import ir

INDENT = "    "

# Binding strength, loosest first; postfix and primaries bind tightest.
_BINARY_PREC = {
    "||": 2, "&&": 3, "|": 4, "^": 5, "&": 6,
    "==": 7, "!=": 7,
    "<": 8, "<=": 8, ">": 8, ">=": 8,
    "<<": 9, ">>": 9,
    "+": 10, "-": 10,
    "*": 11, "/": 11, "%": 11,
}
_COND_PREC = 1
# `in` is parenthesized inside any operator, its left side like a relational
# operand's.
_IN_PREC = 1
_IN_LHS_PREC = 9
_UNARY_PREC = 12
_POSTFIX_PREC = 13
_PRIMARY_PREC = 14


def write(f: ir.PssFile) -> str:
    """Return the text of *f*."""
    out: List[str] = [f"// {h}" if h else "//" for h in f.header]
    sections: List[List[str]] = []
    if f.uses:
        sections.append([f"import {p}::*;" for p in sorted(f.uses)])
    sections += [_enum(e) for e in _by_name(f.enums)]
    sections += [_struct(s) for s in _by_name(f.structs)]
    if f.imports:
        sections.append([_import(i) for i in _by_name(f.imports)])
    sections += [_component(c) for c in _by_name(f.components)]
    for sec in sections:
        if out:
            out.append("")
        out += sec
    return "\n".join(out) + "\n"


def _by_name(items):
    return sorted(items, key=lambda i: i.name)


def _indent(lines: Sequence[str], n: int = 1) -> List[str]:
    return [INDENT * n + ln if ln else ln for ln in lines]


# --- Types ---------------------------------------------------------------

def type_text(t: ir.Type) -> str:
    """The type as written before a field name (arrays: the element type)."""
    if isinstance(t, ir.Bit):
        return "bit" if t.width is None else f"bit[{t.width}]"
    if isinstance(t, ir.Int):
        return "int" if t.width is None else f"int[{t.width}]"
    if isinstance(t, ir.Bool):
        return "bool"
    if isinstance(t, ir.Str):
        return "string"
    if isinstance(t, ir.Chandle):
        return "chandle"
    if isinstance(t, (ir.EnumRef, ir.StructRef, ir.CompRef)):
        return t.name
    if isinstance(t, ir.Array):
        return type_text(t.elem)
    raise TypeError(f"not a PSS IR type: {t!r}")


def _dims(t: ir.Type) -> str:
    d = ""
    while isinstance(t, ir.Array):
        d += f"[{t.size}]"
        t = t.elem
    return d


# --- Declarations --------------------------------------------------------

def _enum(e: ir.EnumDecl) -> List[str]:
    items = ", ".join(n if v is None else f"{n} = {v}" for n, v in e.items)
    return [f"enum {e.name} {{ {items} }}"]


def _struct(s: ir.StructDecl) -> List[str]:
    return [f"struct {s.name} {{", *_indent(_fields(s.fields)), "}"]


def _fields(fields: Sequence[ir.Field]) -> List[str]:
    """Fields with names aligned, and trailing comments aligned."""
    heads = [("rand " if f.rand else "") + type_text(f.type) for f in fields]
    w = max((len(h) for h in heads), default=0)
    decls = [f"{h.ljust(w)} {f.name}{_dims(f.type)};"
             for h, f in zip(heads, fields)]
    cw = max((len(d) for d, f in zip(decls, fields) if f.comment), default=0)
    return [f"{d.ljust(cw)}  // {f.comment}" if f.comment else d
            for d, f in zip(decls, fields)]


def _import(i: ir.Import) -> str:
    ret = "void" if i.ret is None else type_text(i.ret)
    params = ", ".join(f"{type_text(p.type)} {p.name}{_dims(p.type)}"
                       for p in i.params)
    static = "static " if i.static else ""
    return f"import {i.platform} {static}function {ret} {i.name}({params});"


def _component(c: ir.Component) -> List[str]:
    body: List[str] = []
    head: List[str] = []
    for r in _by_name(c.resources):
        if r.fields:
            head += [f"resource {r.name} {{", *_indent(_fields(r.fields)), "}"]
        else:
            head.append(f"resource {r.name} {{}}")
    for p in _by_name(c.pools):
        size = "" if p.size is None else f"[{p.size}] "
        head.append(f"pool {size}{p.type} {p.name};")
        if p.bind_all:
            head.append(f"bind {p.name} *;")
    head += _fields(c.fields)
    groups = [head] if head else []
    for e in c.execs:
        groups.append([f"exec {e.kind} {{",
                       *_indent([_stmt(s) for s in e.stmts]), "}"])
    if c.imports:
        groups.append([_import(i) for i in _by_name(c.imports)])
    groups += [_action(a) for a in _by_name(c.actions)]
    for g in groups:
        if body:
            body.append("")
        body += g
    top = [f"// {c.comment}"] if c.comment else []
    ext = f" : {c.extends}" if c.extends else ""
    return [*top, f"component {c.name}{ext} {{", *_indent(body), "}"]


def _action(a: ir.Action) -> List[str]:
    abstract = "abstract " if a.abstract else ""
    ext = f" : {a.extends}" if a.extends else ""
    body = _fields(a.fields)
    for k in a.claims:
        body.append(f"{'share' if k.shared else 'lock'} {k.resource} {k.name};")
    for cb in _foreach_first(a.constraints):
        body += _constraint_block(cb)
    for e in a.execs:
        body += [f"exec {e.kind} {{", *_indent([_stmt(s) for s in e.stmts]), "}"]
    if a.activity:
        body += ["activity {", *_indent(_activities(a.activity)), "}"]
    top = [f"// {a.comment}"] if a.comment else []
    if not body:
        return [*top, f"{abstract}action {a.name}{ext} {{}}"]
    return [*top, f"{abstract}action {a.name}{ext} {{", *_indent(body), "}"]


def _foreach_first(blocks: Sequence[ir.ConstraintBlock]):
    """Blocks with a ``foreach`` before the others, otherwise in order.
    pssparser leaves a foreach index unbound in a block that follows a
    block with a cast (PSS042); block order means nothing in PSS."""
    def has_foreach(items) -> bool:
        return any(isinstance(c, ir.Foreach)
                   or (isinstance(c, ir.Implies) and has_foreach(c.body))
                   or (isinstance(c, ir.IfElse)
                       and has_foreach(c.then + c.else_))
                   for c in items)
    return sorted(blocks, key=lambda cb: not has_foreach(cb.items))


# --- Activities ----------------------------------------------------------

def _activities(items: Sequence[ir.Activity]) -> List[str]:
    out: List[str] = []
    for s in items:
        out += _activity(s)
    return out


def _block(head: str, body: Sequence[ir.Activity]) -> List[str]:
    return [f"{head} {{", *_indent(_activities(body)), "}"]


def _branch(head: str, body: Sequence[ir.Activity]) -> List[str]:
    """A branch of parallel/select/match: one statement, else a sequence."""
    lines = _activities(body) if len(body) == 1 else _block("sequence", body)
    if not head:
        return lines
    return [f"{head} {lines[0]}", *lines[1:]]


def _activity(s: ir.Activity) -> List[str]:
    if isinstance(s, ir.Traverse):
        top = [f"// {s.comment}"] if s.comment else []
        if not s.with_:
            return [*top, f"do {s.action};"]
        one = _one_line(s.with_)
        if one is not None:
            return [*top, f"do {s.action} with {{ {one} }};"]
        return [*top, f"do {s.action} with {{", *_indent(_constraints(s.with_)),
                "};"]
    if isinstance(s, ir.Parallel):
        out = ["parallel {"]
        for b in s.branches:
            out += _indent(_branch("", b))
        return out + ["}"]
    if isinstance(s, ir.Repeat):
        idx = f"{s.index} : " if s.index else ""
        return _block(f"repeat ({idx}{expr_text(s.count)})", s.body)
    if isinstance(s, ir.ForeachA):
        return _block(f"foreach ({expr_text(s.array)}[{s.index}])", s.body)
    if isinstance(s, ir.IfA):
        out = _block(f"if ({expr_text(s.cond)})", s.then)
        if s.else_:
            out[-1] = "} else {"
            out += [*_indent(_activities(s.else_)), "}"]
        return out
    if isinstance(s, ir.Match):
        out = [f"match ({expr_text(s.subject)}) {{"]
        for arm in s.arms:
            head = ("[" + ", ".join(_range_or_expr(v) for v in arm.values)
                    + "]:") if arm.values else "default:"
            out += _indent(_branch(head, arm.body))
        return out + ["}"]
    if isinstance(s, ir.Select):
        out = ["select {"]
        for b in s.branches:
            head = f"[{expr_text(b.weight)}]:" if b.weight is not None else ""
            out += _indent(_branch(head, b.body))
        return out + ["}"]
    if isinstance(s, ir.Comment):
        return [f"// {s.text}"]
    raise TypeError(f"not a PSS IR activity statement: {s!r}")


# --- Constraints ---------------------------------------------------------

def _constraint_block(cb: ir.ConstraintBlock) -> List[str]:
    name = f"constraint {cb.name}" if cb.name else "constraint"
    one = _one_line(cb.items)
    if one is not None:
        return [f"{name} {{ {one} }}"]
    return [f"{name} {{", *_indent(_constraints(cb.items)), "}"]


def _one_line(items: Sequence[ir.Constraint]):
    """The single item's text when a block of *items* fits on one line."""
    if len(items) == 1 and isinstance(items[0], (ir.ExprC, ir.Dist, ir.Unique)):
        return _constraints(items)[0]
    return None


def _constraints(items: Sequence[ir.Constraint]) -> List[str]:
    out: List[str] = []
    for c in items:
        if isinstance(c, ir.ExprC):
            out.append(("soft " if c.soft else "") + expr_text(c.expr) + ";")
        elif isinstance(c, ir.Dist):
            ds = ", ".join(_dist_item(d) for d in c.items)
            out.append(f"dist {expr_text(c.expr)} in [{ds}];")
        elif isinstance(c, ir.Unique):
            out.append("unique {" + ", ".join(expr_text(e) for e in c.exprs)
                       + "};")
        elif isinstance(c, ir.Implies):
            one = _one_line(c.body)
            head = expr_text(c.cond, _COND_PREC + 1)
            if one is not None:
                out.append(f"{head} -> {one}")
            else:
                out += [f"{head} -> {{", *_indent(_constraints(c.body)), "}"]
        elif isinstance(c, ir.IfElse):
            out.append(f"if ({expr_text(c.cond)}) {{")
            out += _indent(_constraints(c.then))
            if c.else_:
                out.append("} else {")
                out += _indent(_constraints(c.else_))
            out.append("}")
        elif isinstance(c, ir.Foreach):
            out.append(f"foreach ({expr_text(c.array)}[{c.index}]) {{")
            out += _indent(_constraints(c.body))
            out.append("}")
        elif isinstance(c, ir.Residual):
            where = f" ({c.loc.file}:{c.loc.line})" if c.loc else ""
            out.append(f"// residual{where}: {_one_spaced(c.sv_text)}")
        elif isinstance(c, ir.Comment):
            out.append(f"// {c.text}")
        else:
            raise TypeError(f"not a PSS IR constraint: {c!r}")
    return out


def _dist_item(d: ir.DistItem) -> str:
    s = _range_or_expr(d.value)
    if d.weight is not None:
        s += f" {':/' if d.per_range else ':='} {expr_text(d.weight)}"
    return s


def _range_or_expr(v) -> str:
    if isinstance(v, ir.Range):
        return f"{expr_text(v.lo, _POSTFIX_PREC)}..{expr_text(v.hi, _POSTFIX_PREC)}"
    return expr_text(v)


def _one_spaced(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


# --- Statements ----------------------------------------------------------

def _stmt(s: ir.Stmt) -> str:
    if isinstance(s, ir.CallStmt):
        return expr_text(s.call) + ";"
    if isinstance(s, ir.Assign):
        return f"{expr_text(s.lhs)} = {expr_text(s.rhs)};"
    if isinstance(s, ir.Comment):
        return f"// {s.text}"
    raise TypeError(f"not a PSS IR statement: {s!r}")


# --- Expressions ---------------------------------------------------------

def expr_text(e: ir.Expr, min_prec: int = 0) -> str:
    """*e* as PSS, parenthesized if it binds looser than *min_prec*."""
    text, prec = _expr(e)
    return f"({text})" if prec < min_prec else text


def _expr(e: ir.Expr):
    if isinstance(e, ir.Lit):
        return _lit(e), (_UNARY_PREC if e.value < 0 else _PRIMARY_PREC)
    if isinstance(e, ir.StrLit):
        esc = e.value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{esc}"', _PRIMARY_PREC
    if isinstance(e, ir.Ref):
        return e.name, _PRIMARY_PREC
    if isinstance(e, ir.EnumItem):
        return f"{e.enum}::{e.item}", _PRIMARY_PREC
    if isinstance(e, ir.Member):
        return f"{expr_text(e.base, _POSTFIX_PREC)}.{e.name}", _POSTFIX_PREC
    if isinstance(e, ir.Index):
        return (f"{expr_text(e.base, _POSTFIX_PREC)}[{expr_text(e.index)}]",
                _POSTFIX_PREC)
    if isinstance(e, ir.Slice):
        return (f"{expr_text(e.base, _POSTFIX_PREC)}"
                f"[{expr_text(e.hi)}:{expr_text(e.lo)}]", _POSTFIX_PREC)
    if isinstance(e, ir.Call):
        args = ", ".join(expr_text(a) for a in e.args)
        return f"{e.name}({args})", _POSTFIX_PREC
    if isinstance(e, ir.Unary):
        return f"{e.op}{expr_text(e.operand, _UNARY_PREC + 1)}", _UNARY_PREC
    if isinstance(e, ir.Cast):
        return (f"({type_text(e.type)}){expr_text(e.expr, _UNARY_PREC)}",
                _UNARY_PREC)
    if isinstance(e, ir.Binary):
        p = _BINARY_PREC.get(e.op)
        if p is None:
            raise ValueError(f"not a PSS binary operator: {e.op!r}")
        # Left-associative: the right operand must bind strictly tighter.
        return (f"{expr_text(e.lhs, p)} {e.op} {expr_text(e.rhs, p + 1)}", p)
    if isinstance(e, ir.Cond):
        return (f"{expr_text(e.cond, _COND_PREC + 1)} ? "
                f"{expr_text(e.then, _COND_PREC + 1)} : "
                f"{expr_text(e.else_, _COND_PREC)}", _COND_PREC)
    if isinstance(e, ir.In):
        items = ", ".join(_range_or_expr(i) for i in e.items)
        return f"{expr_text(e.expr, _IN_LHS_PREC)} in [{items}]", _IN_PREC
    raise TypeError(f"not a PSS IR expression: {e!r}")


def _lit(e: ir.Lit) -> str:
    if e.radix not in ("d", "h", "b"):
        raise ValueError(f"literal radix must be d, h or b: {e.radix!r}")
    if e.value < 0:
        return "-" + _lit(ir.Lit(-e.value, e.width, e.radix))
    digits = {"d": str, "h": lambda v: format(v, "x"),
              "b": lambda v: format(v, "b")}[e.radix](e.value)
    if e.width is not None:
        return f"{e.width}'{e.radix}{digits}"
    return {"d": digits, "h": "0x" + digits, "b": "0b" + digits}[e.radix]

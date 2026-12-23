"""The SV glue package (design §7.1, plan P1c.1).

``glue`` writes ``<comp>_lift_glue_pkg``: class ``<comp>_lift_imp`` extends
the ``<comp>_imp_base #(uvm_object)`` that ``pssc sv-api`` generates and
implements each import ``actions.lift_actions`` declared:

- ``psslift_<cls>(inst, ...)`` finds the sequencer at UVM path ``inst``,
  or ``inst.<name>`` for a class placed in a tree component (``psslift_find``, typed by the sequence's ``p_sequencer`` when it
  declares one), creates the sequence through the factory, randomizes it
  with every passed value pinned (``randomize() with { f == local::f; }``,
  so SV constraints, lifted or residual, stay in force), reports a refusal
  with ``uvm_error`` naming the class and the values, and starts it.
  Array elements and struct members pin one by one, enums compare as
  integers.
- ``psslift_<cls>_args<k>(...)`` stores its values in the imp until the
  ``psslift_<cls>`` call that starts the sequence.
- ``psslift_<cls>_get_<f>(status)`` gives field ``f`` of the last ``<cls>`` the
  glue started, as the output sv-api declares for an import with a result; the getter follows its import in the same exec block.
- The memory methods of ``pss_mem_if`` are ``uvm_fatal`` stubs (§7.1.1).

The same package holds ``<comp>_lift_host_seq`` (§7.2, after the WB DMA
``wb_dma_par_xfer_seq``): it loads the image (``pssvm::load``, from
``+pssvm.img=``), adds the UVM listener, creates the root over a
``<comp>_lift_imp`` and traverses the export named by ``+psslift.export=``.
``host_test`` writes ``<comp>_lift_test``, which starts it in ``run_phase``;
``wrap_test`` wraps that test in a package for a flow to compile.

Parameter types are written as sv-api writes them (``pssc/sv_api.py``
``_sv_type``) so each task overrides its pure virtual exactly.
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from psslift.lift import ir
from psslift.lift.actions import (ActionsLift, Arg, getter_name, import_args,
                                  import_name, short_name)
from psslift.model import BodyClass, SeqClass

#: The generic sequencer type when a sequence declares no ``p_sequencer``.
ANY_SEQR = "uvm_pkg::uvm_sequencer_base"

_MEM = [("read", w) for w in (8, 16, 32, 64)] + \
       [("write", w) for w in (8, 16, 32, 64)]


def sv_type(t: ir.Type) -> str:
    """The SV type sv-api gives a parameter of PSS type *t*."""
    if isinstance(t, ir.Bool):
        return "bit"
    if isinstance(t, ir.Bit):
        w = t.width or 1
        return "bit" if w == 1 else f"bit [{w - 1}:0]"
    if isinstance(t, ir.Int):
        w = t.width or 32
        if w == 32:
            return "int"
        return "bit signed" if w == 1 else f"bit signed [{w - 1}:0]"
    if isinstance(t, ir.EnumRef):
        return t.name
    if isinstance(t, ir.Str):
        return "string"
    raise TypeError(f"no sv-api parameter type for {t!r}")


def _ref(e: ir.Expr) -> str:
    """A field part (``t_fixed[0]``, ``t_struct.lo``) as SV."""
    if isinstance(e, ir.Ref):
        return e.name
    if isinstance(e, ir.Index):
        return f"{_ref(e.base)}[{e.index.value}]"
    if isinstance(e, ir.Member):
        return f"{_ref(e.base)}.{e.name}"
    raise TypeError(f"not a field part: {e!r}")


def _fmt(t: ir.Type) -> str:
    return "'h%0h" if isinstance(t, ir.Bit) and (t.width or 1) >= 16 \
        else "%0d"


def _stash(cls: str, name: str) -> str:
    return f"{import_name(cls)}__{name}"


def _proto(kind: str, name: str, params: Sequence[Tuple[str, str]]) -> str:
    ps = ", ".join(f"input {t} {n}" for t, n in params)
    return f"virtual {kind} {name}({ps});"


def _seqr(s: SeqClass, by_name: Dict[str, SeqClass]) -> str:
    cur = s
    while cur is not None:
        if cur.p_sequencer:
            return cur.p_sequencer
        cur = by_name.get(cur.base) if cur.base else None
    return ANY_SEQR


def _start_task(s: SeqClass, seqr: str, args, unpassed: Sequence[str],
                has_outs: bool, sub: Optional[str] = None,
                root_inst: str = "") -> List[str]:
    cls, short = s.cls, short_name(s.cls)
    pinned: List[Tuple[Arg, str]] = \
        [(a, _stash(cls, a[0])) for chunk in args.chunks for a in chunk] + \
        [(a, a[0]) for a in args.last]
    params = [("string", "inst")] + [(sv_type(t), n) for n, t, _ in args.last]
    out = [_proto("task", import_name(cls), params),
           f"  {seqr} seqr;",
           f"  {cls} seq;",
           "  uvm_sequence_base seq_base;  // a field named start hides seq.start",
           f"  seqr = psslift_find #({seqr})::at("
           + (f"psslift_root::map({{inst, \".{sub}\"}}, \"{root_inst}\")"
              if sub else "inst") + ");",
           f"  seq = {cls}::type_id::create({{\"psslift_\", inst, \"_{short}\"}});"]
    out += [f"  // {f}: not passed (wider than 64 bits); randomize picks it"
            for f in unpassed]
    if pinned:
        out.append("  if (!seq.randomize() with {")
        for (_, t, e), var in pinned:
            lhs, rhs = _ref(e), f"local::{var}"
            if isinstance(t, ir.EnumRef):
                lhs, rhs = f"int'({lhs})", f"int'({rhs})"
            out.append(f"        {lhs} == {rhs};")
        fmt = " ".join(f"{n}={_fmt(t)}" for (n, t, _), _v in pinned)
        vals = ", ".join(v for _a, v in pinned)
        out += ["      })",
                f"    `uvm_error(\"PSSLIFT\", $sformatf(\"a constraint of {short} "
                f"refused the PSS values ({fmt}); see lift-report.md\", {vals}))"]
    else:
        out.append("  if (!seq.randomize())")
        out.append(f"    `uvm_error(\"PSSLIFT\", \"{short} failed to randomize\")")
    out += ["  seq_base = seq;", "  seq_base.start(seqr);"]
    if has_outs:
        out.append(f"  {import_name(cls)}__last = seq;")
    out.append("endtask")
    return out


def glue(seqs: Sequence[SeqClass], lift: ActionsLift, comp: str,
         header: Tuple[str, ...] = (),
         seqrs: Optional[Mapping[str, str]] = None,
         root_inst: str = "uvm_test_top.env") -> str:
    """``<comp>_lift_glue_pkg`` for the concrete sequences of *lift*.
    *seqrs* maps a class placed in a tree component to the UVM name of its
    sequencer under the ``inst`` it is passed (``components.Placed``); that
    path is moved from *root_inst* to ``+psslift.root=`` when it is given."""
    seqrs = seqrs or {}
    by_name = {s.cls: s for s in seqs}
    decls = {d.name: d for d in lift.structs}
    unpassed: Dict[str, List[str]] = {}
    for c, f, _why in lift.unpassed:
        unpassed.setdefault(c, []).append(f)
    members: List[str] = []
    body: List[str] = []
    for cls, _act in lift.classes:
        s = by_name[cls]
        if s.body is not BodyClass.LEAF:
            continue
        args = import_args(s, decls)
        outs = [f for f in s.outputs
                if isinstance(f.pss_type, (ir.Bit, ir.Int, ir.Bool, ir.EnumRef))]
        for k, chunk in enumerate(args.chunks):
            members += [f"protected {sv_type(t)} {_stash(cls, n)};"
                        for n, t, _ in chunk]
            body.append("")
            body.append(_proto("task", f"{import_name(cls)}_args{k}",
                               [(sv_type(t), n) for n, t, _ in chunk]))
            body += [f"  {_stash(cls, n)} = {n};" for n, _t, _ in chunk]
            body.append("endtask")
        if outs:
            members.append(f"protected {cls} {import_name(cls)}__last;")
        body.append("")
        body += _start_task(s, _seqr(s, by_name), args,
                            unpassed.get(cls, ()), bool(outs), seqrs.get(cls),
                            root_inst)
        for f in outs:
            last = f"{import_name(cls)}__last"
            ret = sv_type(f.pss_type)
            val, zero = f"{last}.{f.name}", "0"
            if isinstance(f.pss_type, ir.EnumRef):
                val, zero = f"{ret}'(int'({val}))", f"{ret}'(0)"
            body += ["",
                     f"virtual task {getter_name(cls, f.name)}(output {ret} status);",
                     f"  if ({last} == null) begin",
                     f"    `uvm_error(\"PSSLIFT\", \"{getter_name(cls, f.name)} "
                     f"before any {short_name(cls)} ran\")",
                     f"    status = {zero};",
                     "    return;",
                     "  end",
                     f"  status = {val};",
                     "endtask"]
    for op, w in _MEM:
        data = f"output bit [{w - 1}:0] data" if op == "read" \
            else f"bit [{w - 1}:0] data"
        body += ["",
                 f"virtual task {op}{w}(addr_handle_t addr, {data});",
                 f"  `uvm_fatal(\"PSSLIFT\", $sformatf(\"{op}{w} of 'h%0h: "
                 f"the lifted model has no memory accesses yet (psslift design 7.1.1)\", addr))",
                 "endtask"]

    pkg, imp = f"{comp}_lift_glue_pkg", f"{comp}_lift_imp"
    out = [f"// {h}" for h in header]
    out += [f"package {pkg};",
            "  import uvm_pkg::*;",
            "  `include \"uvm_macros.svh\"",
            "  import pssc_reg_pkg::*;",
            "  import pssvm_pkg::*;",
            "  import pssvm_uvm_pkg::*;",
            "  import psslift_pkg::*;",
            f"  import {comp}_rt_pkg::*;",
            "",
            f"  class {imp} extends {comp}_imp_base #(uvm_object);"]
    out += [f"    {m}" for m in members]
    if members:
        out.append("")
    out += ["    function new(string name = \"\");",
            "      super.new(name);",
            "    endfunction"]
    out += [f"    {line}" if line else "" for line in body]
    out += ["  endclass", ""]
    out += [f"  {line}" if line else "" for line in _host_seq(comp)]
    out += ["endpackage", ""]
    return "\n".join(out)


def _host_seq(comp: str) -> List[str]:
    seq, imp = f"{comp}_lift_host_seq", f"{comp}_lift_imp"
    return [
        "// Runs one export of the lifted model (+psslift.export=<action>) on",
        "// the image +pssvm.img=<image.zbc>, count times (+psslift.count=,",
        "// default 1); start it with a null sequencer.",
        f"class {seq} extends uvm_sequence #(uvm_sequence_item);",
        f"  `uvm_object_utils({seq})",
        "  string export_name;  // set, or taken from +psslift.export=",
        "  int unsigned count;  // set, or taken from +psslift.count= (default 1)",
        "  bit    ok;           // the VM's status after the last run",
        "",
        f"  function new(string name = \"{seq}\");",
        "    super.new(name);",
        "  endfunction",
        "",
        "  // The import object; override to add to it.",
        f"  virtual function {imp} new_imp();",
        f"    {imp} imp = new(\"psslift_imp\");",
        "    return imp;",
        "  endfunction",
        "",
        "  task body();",
        "    pssvm_if vm;",
        f"    {comp}_exp_if root;",
        "    if (export_name == \"\")",
        "      void'($value$plusargs(\"psslift.export=%s\", export_name));",
        "    if (export_name == \"\")",
        "      `uvm_fatal(\"PSSLIFT\", \"no export to run: +psslift.export=<action> "
        "(an action of the lifted model)\")",
        "    if (count == 0 && !$value$plusargs(\"psslift.count=%d\", count))",
        "      count = 1;",
        "    vm = pssvm::load();",
        "    if (vm == null)",
        "      `uvm_fatal(\"PSSLIFT\", \"cannot load the PSS image: "
        "+pssvm.img=<image.zbc> (see the PSSVM-ERROR above)\")",
        "    // A failed call is a uvm_error (a fatal a uvm_fatal), id PSSVM.",
        "    vm.add_listener(pssvm_uvm_listener::get());",
        f"    root = {comp}_rt::create(vm, new_imp());",
        "    if (root == null)",
        f"      `uvm_fatal(\"PSSLIFT\", {{\"{comp}_rt::create: \", vm.error()}})",
        "    if (vm.find_action(export_name) == null)",
        "      `uvm_fatal(\"PSSLIFT\", {\"+psslift.export=\", export_name, \": \", "
        "vm.error()})",
        "    repeat (count) begin",
        "      vm.traverse(export_name);",
        "      ok = vm.status() != 0;",
        "      if (!ok) break;",
        "    end",
        "  endtask",
        "endclass"]


def host_test(comp: str, base: str = "uvm_test",
              header: Tuple[str, ...] = ()) -> str:
    """``<comp>_lift_test.svh``: a test extending *base* that runs
    ``<comp>_lift_host_seq`` with an objection held (design §7.2). Include
    it where ``uvm_pkg``, the glue package and *base* are visible."""
    test, seq = f"{comp}_lift_test", f"{comp}_lift_host_seq"
    out = [f"// {h}" for h in header]
    out += [f"class {test} extends {base};",
            f"  `uvm_component_utils({test})",
            "",
            "  function new(string name, uvm_component parent);",
            "    super.new(name, parent);",
            "  endfunction",
            "",
            "  task run_phase(uvm_phase phase);",
            f"    {seq} seq;",
            "    phase.raise_objection(this);",
            f"    seq = {seq}::type_id::create(\"psslift_host_seq\");",
            "    seq.start(null);",
            "    if (!seq.ok)",
            "      `uvm_error(\"PSSLIFT\", {seq.export_name, \" failed; the PSSVM "
            "errors above say where\"})",
            "    phase.drop_objection(this);",
            "  endtask",
            "endclass", ""]
    return "\n".join(out)


def wrap_test(comp: str, imports: Sequence[str] = (),
             header: Tuple[str, ...] = ()) -> str:
    """``<comp>_lift_test_pkg``: ``<comp>_lift_test.svh`` in a package that
    imports UVM, the glue and each package of *imports* (the one declaring
    the test base)."""
    out = [f"// {h}" for h in header]
    out += [f"package {comp}_lift_test_pkg;",
            "  import uvm_pkg::*;",
            "  `include \"uvm_macros.svh\""]
    out += [f"  import {p}::*;" for p in imports]
    out += [f"  import {comp}_lift_glue_pkg::*;",
            f"  `include \"{comp}_lift_test.svh\"",
            "endpackage", ""]
    return "\n".join(out)

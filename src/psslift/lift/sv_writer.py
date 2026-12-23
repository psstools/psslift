"""The SV glue package (design §7.1, plan P1c.1).

``glue`` writes ``<comp>_lift_glue_pkg``: class ``<comp>_lift_imp`` is
pss-uvm-pkg's ``pss_uvm_imp`` over the ``<comp>_imp_base #(uvm_object)`` that
``pssc sv-api`` generates, and implements each import
``actions.lift_actions`` declared:

- ``psslift_<cls>(component_h, ...)`` takes the sequencer with that handle,
  or the one named ``<name>`` below that component for a class placed in a
  tree component (``psslift_seqr``, typed by the sequence's ``p_sequencer``
  when it declares one; a null handle in the root component is the env given
  to ``set_root``), creates the sequence through the factory, randomizes it
  with every passed value pinned (``randomize() with { f == local::f; }``,
  so SV constraints, lifted or residual, stay in force), reports a refusal
  with ``uvm_error`` naming the class and the values, and starts it.
  Array elements and struct members pin one by one, enums compare as
  integers.
  An object that the sequence only reads through a handle is created first,
  and randomized the same way with its own values pinned.
- ``psslift_<cls>_args<k>(...)`` stores its values in the imp under an id, which
  ``_args0`` returns, until the ``psslift_<cls>`` call that takes that id.
- ``psslift_<cls>`` of a sequence with outputs returns an id of the run, and
  ``psslift_<cls>_get_<f>(status, psslift_seq)`` gives field ``f`` of the
  sequence that run started. The getter of the last output, which the model
  calls last, forgets the sequence. Results are the output ``status``, first,
  as sv-api declares an import with a result.
  No value is kept per class alone: runs of one class may overlap.

``psslift_optional_s(path)`` tells the model whether the env created a
component it creates under a condition.

The rest of the import object (memory accesses, component lookup, output) is
pss-uvm-pkg's.

The same package holds ``<comp>_lift_host_seq`` (§7.2), a
``pss_uvm_host_seq``: it loads the image (``pss_uvm_load``, from
``+pssvm.img=``), creates the root over a ``<comp>_lift_imp`` and traverses
the export named by ``+psslift.export=``.
``host_test`` writes ``<comp>_lift_test``, which starts it in ``run_phase``;
``wrap_test`` wraps that test in a package for a flow to compile.

Parameter types are written as sv-api writes them (``pssc/sv_api.py``
``_sv_type``) so each task overrides its pure virtual exactly.
"""
from __future__ import annotations

import dataclasses
from typing import Collection, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from psslift.lift import ir
from psslift.lift.actions import (_COMPOUND, _HIDDEN, _UNSEEN, _WIDE,
                                  ARGS_ID, HANDLE, ID,
                                  SEQ_ID, ActionsLift, Arg, getter_name, import_args,
                                  import_name, objects, scalar_outputs, settings,
                                  short_name)
from psslift.model import BodyClass, ObjClass, SeqClass

#: The generic sequencer type when a sequence declares no ``p_sequencer``.
ANY_SEQR = "uvm_pkg::uvm_sequencer_base"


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
    if isinstance(t, ir.Chandle):
        return "chandle"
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


def _root(e: ir.Expr) -> str:
    """The field a field part belongs to."""
    while not isinstance(e, ir.Ref):
        e = e.base
    return e.name


def _pins(s: Union[SeqClass, ObjClass], pinned: Sequence[Tuple[Arg, str]],
          sv: str = "seq") -> List[str]:
    """The ``with`` items of the ``randomize`` of *sv*, an *s*: each field part equals its
    variable. Verilator does not find a field by its bare name when a class
    of another package declares it; there alone the name of the object goes
    in front (``seq.f`` pins the field in Verilator, but the LRM does not say
    so, hence the bare name for the other simulators)."""
    pkg = s.cls.rpartition("::")[0]
    far = {f.name for f in s.rand_fields
           if f.declared_in.rpartition("::")[0] != pkg}

    def item(a: Arg, var: str, obj: str = "") -> str:
        _n, t, e = a
        lhs, rhs = f"{obj}{_ref(e)}", f"local::{var}"
        if isinstance(t, ir.EnumRef):
            lhs, rhs = f"int'({lhs})", f"int'({rhs})"
        return f"  {lhs} == {rhs};"

    inherited = [(a, v) for a, v in pinned if _root(a[2]) in far]
    out: List[str] = []
    if inherited:
        out += [f"`ifdef VERILATOR  // needs `{sv}.` for a field of another package"]
        out += [item(a, v, f"{sv}.") for a, v in inherited]
        out += ["`else"] + [item(a, v) for a, v in inherited] + ["`endif"]
    return out + [item(a, v) for a, v in pinned if _root(a[2]) not in far]


def _fmt(t: ir.Type) -> str:
    return "'h%0h" if isinstance(t, ir.Bit) and (t.width or 1) >= 16 \
        else "%0d"


#: The SV types of a component handle and of an id, and the task variable with
#: the values sent ahead.
_HANDLE = sv_type(ir.Chandle())
_ID = sv_type(ID)
_SENT = "psslift_sent"

#: Why a field is not passed, in a comment of the glue.
_UNPASSED = {_WIDE: "wider than 64 bits", _HIDDEN: "protected or local",
             _UNSEEN: "PSS sees none of its constraints",
             _COMPOUND: "the action is an activity"}

#: The task variable with the component a virtual sequence's handle is set to.
_OWNER = "psslift_comp"

#: The task variable of an object the sequence holds is this and the handle's
#: name. Verilator 5.055 stops with an internal error ("Extended class is
#: unresolved") on ``seq.h.randomize() with`` when the class of ``seq`` extends
#: a class of another package.
_OBJ = "psslift_obj_"


def _stash(cls: str) -> str:
    """The member with the values sent ahead of *cls*, by id."""
    return f"{import_name(cls)}__args"


def _runs(cls: str) -> str:
    """The member with the *cls* sequences whose outputs are to be read."""
    return f"{import_name(cls)}__runs"


def _proto(kind: str, name: str, params: Sequence[Tuple[str, str]],
           ret: Optional[str] = None) -> str:
    ps = ", ".join(([f"output {ret} status"] if ret else [])
                   + [f"input {t} {n}" for t, n in params])
    return f"virtual {kind} {name}({ps});"


def _seqr(s: SeqClass, by_name: Dict[str, SeqClass]) -> str:
    cur = s
    while cur is not None:
        if cur.p_sequencer:
            return cur.p_sequencer
        cur = by_name.get(cur.base) if cur.base else None
    return ANY_SEQR


def _inside(e: ir.Expr) -> ir.Expr:
    """Part *e* of a field that holds an object, as the object names it."""
    if isinstance(e.base, ir.Ref) and isinstance(e, ir.Member):
        return ir.Ref(e.name)
    return dataclasses.replace(e, base=_inside(e.base))


def _randomize(s: Union[SeqClass, ObjClass], sv: str,
               pinned: Sequence[Tuple[Arg, str]], unpassed: Sequence[str]
               ) -> List[str]:
    """Assign the settings of *sv*, an *s*, and randomize it with the rest of
    *pinned* held. When that fails, *sv* has values nobody chose (simulators
    differ), so the task ends there and the sequence does not start."""
    short = short_name(s.cls)
    out: List[str] = []
    names = {f.name for f in settings(s)}
    for (_n, t, e), v in pinned:                  # set, not randomized
        if _root(e) in names:
            f = _ref(e)
            out.append(f"  void'($cast({sv}.{f}, int'({v})));"
                       if isinstance(t, ir.EnumRef) else f"  {sv}.{f} = {v};")
    pinned = [p for p in pinned if _root(p[0][2]) not in names]
    out += [f"  // {f}; randomize picks it"
            for f in unpassed]
    if pinned:
        out.append(f"  if (!{sv}.randomize() with {{")
        out += [f"      {line}" for line in _pins(s, pinned, sv)]
        fmt = " ".join(f"{n}={_fmt(t)}" for (n, t, _), _v in pinned)
        vals = ", ".join(v for _a, v in pinned)
        out += ["      }) begin",
                f"    `uvm_error(\"PSSLIFT\", $sformatf(\"a constraint of {short} "
                f"refused the PSS values ({fmt}); see lift-report.md\", {vals}))"]
    else:
        out.append(f"  if (!{sv}.randomize()) begin")
        out.append(f"    `uvm_error(\"PSSLIFT\", \"{short} failed to randomize\")")
    return out + ["    return;  // not started: its values are not PSS's", "  end"]


def _start_task(s: SeqClass, seqr: str, args,
                unpassed: Mapping[str, Sequence[str]],
                has_outs: bool, sub: Optional[str] = None,
                at_root: bool = False, env: str = "") -> List[str]:
    cls, short = s.cls, short_name(s.cls)
    pinned: List[Tuple[Arg, str]] = \
        [(a, f"{_SENT}.{a[0]}") for chunk in args.chunks for a in chunk] + \
        [(a, a[0]) for a in args.last]
    params = [(_HANDLE, HANDLE)] + ([(_ID, ARGS_ID)] if args.chunks else []) + \
        [(sv_type(t), n) for n, t, _ in args.last]
    out = [_proto("task", import_name(cls), params, _ID if has_outs else None),
           f"  uvm_component {_OWNER};" if env else f"  {seqr} seqr;",
           f"  {cls} seq;",
           "  uvm_sequence_base seq_base;  // a field named start hides seq.start"]
    out += [f"  {h.obj.cls} {_OBJ}{h.name};" for h in objects(s)]
    if args.chunks:
        out.append(f"  {_stash(cls)}_t {_SENT};")
    if has_outs:
        out.append("  status = 0;")
    if args.chunks:
        out += [f"  if (!{_stash(cls)}.exists({ARGS_ID})) begin",
                f"    `uvm_error(\"PSSLIFT\", \"{import_name(cls)}: no values "
                f"were sent with this {ARGS_ID}\")",
                "    return;",
                "  end",
                f"  {_SENT} = {_stash(cls)}[{ARGS_ID}];",
                f"  {_stash(cls)}.delete({ARGS_ID});"]
    if (sub or env) and at_root:
        out += [f"  if ({HANDLE} == null)  // the root component is the env itself",
                f"    {HANDLE} = pss_uvm_handle_table::to_handle(get_root());"]
    run = _OWNER if env else "seqr"
    out += [f"  {run} = pss_uvm_handle #({'uvm_component' if env else seqr})::get("
            f"psslift_seqr({HANDLE}, \"{sub or ''}\", \"{short}\"));",
            f"  if ({run} == null) return;  // the fatal is out; $finish may return",
            f"  seq = {cls}::type_id::create("
            f"{{\"psslift_\", {run}.get_full_name(), \"_{short}\"}});"]
    if env:
        out += [f"  if (!$cast(seq.{env}, {_OWNER})) begin",
                f"    `uvm_fatal(\"PSSLIFT\", {{\"{short}: '\", "
                f"{_OWNER}.get_full_name(), \"' is not of the class of its "
                f"handle `{env}`\"}})",
                "    return;",
                "  end"]
    held = objects(s)
    for h in held:
        mine = [((n, t, _inside(e)), v) for (n, t, e), v in pinned
                if _root(e) == h.name]
        out += [f"  {_OBJ}{h.name} = {h.obj.cls}::type_id::create(\"{h.name}\");",
                f"  seq.{h.name} = {_OBJ}{h.name};"]
        out += _randomize(h.obj, f"{_OBJ}{h.name}", mine,
                          unpassed.get(h.obj.cls, ()))
    names = {h.name for h in held}
    out += _randomize(s, "seq", [p for p in pinned
                                 if _root(p[0][2]) not in names],
                      unpassed.get(cls, ()))
    out += ["  seq_base = seq;", "  seq_base.start(null);" if env
            else "  seq_base.start(seqr);"]
    if has_outs:
        out += ["  status = ++psslift_id;", f"  {_runs(cls)}[status] = seq;"]
    out.append("endtask")
    return out


_SEQR = [
    "",
    "// The handle of the sequencer to run `seq` on: `name` below the component",
    "// with the handle given, or that component itself when `name` is \"\".",
    f"protected function chandle psslift_seqr(chandle {HANDLE}, "
    "string name, string seq);",
    f"  uvm_component top = pss_uvm_handle #(uvm_component)::get({HANDLE});",
    "  uvm_component c = top;",
    "  if (top == null)",
    "    `uvm_fatal(\"PSSLIFT\", {seq, \" has no UVM component to run in: its PSS \",",
    "      \"component has no `fullname`, or the bench did not create that component; \",",
    "      \"see lift-report.md\"})",
    "  else if (name != \"\") begin",
    "    c = psslift_below(top, name);",
    "    if (c == null)",
    "      `uvm_fatal(\"PSSLIFT\", {seq, \" has no sequencer to run on: no '\", name,",
    "        \"' in '\", top.get_full_name(), \"'\"})",
    "  end",
    "  return pss_uvm_handle_table::to_handle(c);",
    "endfunction"]

_OPTIONAL = [
    "",
    "// `path`, relative to the env given to set_root(), or \"\" when the env did not",
    "// create that component.",
    "virtual function string psslift_optional_s(input string path);",
    "  return psslift_below(get_root(), path) == null ? \"\" : path;",
    "endfunction"]

_BELOW = [
    "",
    "// The component at `path` below `top`, or null.",
    "protected function uvm_component psslift_below(uvm_component top, string path);",
    "  string names[$];",
    "  uvm_split_string(path, \".\", names);",
    "  foreach (names[i]) begin",
    "    if (!top.has_child(names[i])) return null;",
    "    top = top.get_child(names[i]);",
    "  end",
    "  return top;",
    "endfunction"]


def glue(seqs: Sequence[SeqClass], lift: ActionsLift, comp: str,
         header: Tuple[str, ...] = (),
         seqrs: Optional[Mapping[str, str]] = None,
         root_inst: str = "", at_root: Collection[str] = (),
         optional: bool = False,
         handles: Optional[Mapping[str, str]] = None) -> str:
    """``<comp>_lift_glue_pkg`` for the concrete sequences of *lift*.
    *seqrs* maps a class placed in a tree component to the UVM name of its
    sequencer under the component it is passed (``components.Placed``);
    *at_root* has the classes placed in the root component. *optional*: the
    model asks which components the env created (``components.OPTIONAL``).
    *handles* maps a virtual sequence that runs on no sequencer to its member
    for the component it is passed.
    *root_inst* is the UVM path of the lifted env, "" when no tree was lifted:
    the import object looks below it, or below ``+psslift.root=``."""
    seqrs = seqrs or {}
    handles = handles or {}
    by_name = {s.cls: s for s in seqs}
    decls = {d.name: d for d in lift.structs}
    unpassed: Dict[str, List[str]] = {}
    for c, f, why in lift.unpassed:
        unpassed.setdefault(c, []).append(
            f"{f}: not passed ({_UNPASSED[why]})")
    members: List[str] = []
    body: List[str] = []
    for cls, _act in lift.classes:
        s = by_name[cls]
        if s.body is not BodyClass.LEAF:
            continue
        args = import_args(s, decls)
        outs = scalar_outputs(s)
        if args.chunks:
            members += ["typedef struct {"]
            members += [f"  {sv_type(t)} {n};"
                        for chunk in args.chunks for n, t, _ in chunk]
            members += [f"}} {_stash(cls)}_t;",
                        f"protected {_stash(cls)}_t {_stash(cls)}[{_ID}];"]
        for k, chunk in enumerate(args.chunks):
            params = [(sv_type(t), n) for n, t, _ in chunk]
            name, key = f"{import_name(cls)}_args{k}", ARGS_ID
            body.append("")
            if k == 0:
                key = "status"
                body += [_proto("task", name, params, _ID),
                         "  status = ++psslift_id;"]
            else:
                body.append(_proto("task", name, [(_ID, ARGS_ID)] + params))
            body += [f"  {_stash(cls)}[{key}].{n} = {n};" for _t, n in params]
            body.append("endtask")
        if outs:
            members.append(f"protected {cls} {_runs(cls)}[{_ID}];")
        body.append("")
        body += _start_task(s, _seqr(s, by_name), args,
                            unpassed, bool(outs), seqrs.get(cls),
                            cls in at_root, handles.get(cls, ""))
        for f in outs:
            run = f"{_runs(cls)}[{SEQ_ID}]"
            ret = sv_type(f.pss_type)
            val, zero = f"{run}.{f.name}", "0"
            if isinstance(f.pss_type, ir.EnumRef):
                val, zero = f"{ret}'(int'({val}))", f"{ret}'(0)"
            body += ["",
                     _proto("task", getter_name(cls, f.name), [(_ID, SEQ_ID)],
                            ret),
                     f"  status = {zero};",
                     f"  if ({SEQ_ID} == 0) return;  // not started; the error is out",
                     f"  if (!{_runs(cls)}.exists({SEQ_ID})) begin",
                     f"    `uvm_error(\"PSSLIFT\", \"{getter_name(cls, f.name)}: "
                     f"no {short_name(cls)} to read with this {SEQ_ID}\")",
                     "    return;",
                     "  end",
                     f"  status = {val};"]
            if f is outs[-1]:
                body.append(f"  {_runs(cls)}.delete({SEQ_ID});"
                            "  // the last output")
            body.append("endtask")
    if members:
        members = [f"protected {_ID} psslift_id;  // the last id given out",
                   ] + members
    leaf = any(by_name[c].body is BodyClass.LEAF for c, _act in lift.classes)
    if leaf:
        body += _SEQR
    if optional:
        body += _OPTIONAL
    if leaf or optional:
        body += _BELOW

    pkg, imp = f"{comp}_lift_glue_pkg", f"{comp}_lift_imp"
    out = [f"// {h}" for h in header]
    out += [f"package {pkg};",
            "  import uvm_pkg::*;",
            "  `include \"uvm_macros.svh\"",
            "  import pssvm_pkg::*;",
            "  import pss_uvm_pkg::*;",
            "  import pss_uvm_pssvm_pkg::*;",
            f"  import {comp}_rt_pkg::*;",
            "",
            f"  class {imp} extends pss_uvm_imp #({comp}_imp_base #(uvm_object));"]
    out += [f"    {m}" for m in members]
    if members:
        out.append("")
    out += ["    function new(string name = \"\");",
            "      super.new(name);",
            "    endfunction"]
    out += [f"    {line}" if line else "" for line in body]
    out += ["  endclass", ""]
    out += [f"  {line}" if line else "" for line in _host_seq(comp, root_inst)]
    out += ["endpackage", ""]
    return "\n".join(out)


def _host_seq(comp: str, root_inst: str) -> List[str]:
    seq, imp = f"{comp}_lift_host_seq", f"{comp}_lift_imp"
    out = [
        "// Runs one export of the lifted model (+psslift.export=<action>) on",
        "// the image +pssvm.img=<image.zbc>, count times (+psslift.count=,",
        "// default 1); start it with a null sequencer. passed() is the verdict.",
        f"class {seq} extends pss_uvm_host_seq #({comp}_exp_if);",
        f"  `uvm_object_utils({seq})",
        "  // `action`, the export to run: set, or taken from +psslift.export=",
        "  int unsigned count;  // set, or taken from +psslift.count= (default 1)"]
    if root_inst:
        out.append("  string root_inst;    // the env to run in: set, or taken "
                   "from +psslift.root=")
    out += [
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
        "  // Loads the image and creates the model; not called when `pss` is set.",
        "  virtual function void new_model();",
        f"    {imp} imp = new_imp();",
        "    pssvm_if vm;"]
    if root_inst:
        out += [
            "    uvm_component env;",
            "    if (root_inst == \"\")",
            "      void'($value$plusargs(\"psslift.root=%s\", root_inst));",
            "    if (root_inst == \"\")",
            f"      root_inst = \"{root_inst}\";",
            "    env = uvm_root::get().find(root_inst);",
            "    if (env == null)",
            "      `uvm_fatal(\"PSSLIFT\", {\"no component at '\", root_inst, "
            "\"', the env to run the lifted model in (+psslift.root=<path>)\"})",
            "    imp.set_root(env);"]
    return out + [
        "    vm = pss_uvm_load();  // +pssvm.img=",
        "    if (vm == null) return;",
        f"    pss = {comp}_rt::create(vm, imp);",
        "    if (pss == null)",
        f"      `uvm_fatal(\"PSSLIFT\", {{\"{comp}_rt::create: \", vm.error()}})",
        "  endfunction",
        "",
        "  virtual task body();",
        "    if (action == \"\")",
        "      void'($value$plusargs(\"psslift.export=%s\", action));",
        "    if (action == \"\")",
        "      `uvm_fatal(\"PSSLIFT\", \"no export to run: +psslift.export=<action> "
        "(an action of the lifted model)\")",
        "    if (count == 0 && !$value$plusargs(\"psslift.count=%d\", count))",
        "      count = 1;",
        "    if (pss == null)",
        "      new_model();",
        "    super.body();",
        "  endtask",
        "",
        "  virtual task run_actions();",
        "    pssvm_if vm = get_vm();",
        "    if (vm.find_action(action) == null)",
        "      `uvm_fatal(\"PSSLIFT\", {\"+psslift.export=\", action, \": \", "
        "vm.error()})",
        "    repeat (count) begin",
        "      super.run_actions();",
        "      if (failures.size() != 0) break;",
        "    end",
        "  endtask",
        "endclass"]


def host_test(comp: str, base: str = "uvm_test",
              header: Tuple[str, ...] = (), before: Sequence[str] = (),
              after: Sequence[str] = ()) -> str:
    """``<comp>_lift_test.svh``: a test extending *base* that runs
    ``<comp>_lift_host_seq`` with an objection held (design §7.2), between
    the SV statements *before* and *after*, which see the members of *base*.
    Include it where ``uvm_pkg``, the glue package and *base* are visible."""
    def stmts(given: Sequence[str]) -> List[str]:
        return [f"    {s.strip().rstrip(';').rstrip()};" for s in given]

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
            *stmts(before),
            f"    seq = {seq}::type_id::create(\"psslift_host_seq\");",
            "    seq.start(null);",
            "    if (!seq.passed())",
            "      `uvm_error(\"PSSLIFT\", {seq.action, \" failed; the PSSVM "
            "errors above say where\"})",
            *stmts(after),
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

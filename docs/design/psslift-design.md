# psslift: lifting a UVM bench into PSS

Status: design, 2026-12-02. Copied into the psslift repo from pssc-debug
(S0); this copy is the one to update. The plan, the step status and the build
log are in [../plan/psslift-impl-plan.md](../plan/psslift-impl-plan.md).

## 0. Plan and status

The step table that stood here is kept in one place only: §1 of
[../plan/psslift-impl-plan.md](../plan/psslift-impl-plan.md). Step P6 (an
`svmodel` split of sphinx-systemverilog) is dropped: psslift is built on
pyslang directly (§3.1).

Log (newest first):

- 2026-12-02: copied into psstools/psslift (S0). Amended for the owner's
  direction that psslift is built on pyslang directly, not on
  sphinx-systemverilog: §0 (table moved to the plan), §3, §3.1, §3.2, §10,
  §12. sphinx-systemverilog's `model/uvm.py` is reference material only.

- 2026-12-02: owner direction, three exchanges: (a) the ideal is to observe a
  test suite and extract a better PSS suite; (b) "better" must include
  better debug and coverage; (c) the test material. Added §14 (observe,
  induce, observed-versus-allowed, the three-tier suite, the coverage loop,
  and the debug and coverage acceptance criteria), rows O1-O3, and the
  §9 ladder of benches with the simulator split and the metrics harness.

- 2026-12-02: owner direction: internal benches inline stimulus in tests
  and component phases; lift those too, and the goal is lift-and-shift with
  a wow inside the first hour. Added §6.9 (segments shift verbatim into
  imports, the skeleton lifts), §13 (the first hour), P3b, rulings 6-7,
  test level 5b.
- 2026-12-02: design written. Fact base: pssc `preludes.py`/`driver.py`
  seams; `pssc sv-api` type mapping; sphinx-systemverilog `model/uvm.py`
  (`UvmProvider`, `UvmActivity`, macro provenance); pyslang 12.1 API;
  `examples/fw_wb_dma_uvm` glue. Finding that shaped §9: the WB DMA UVM bench
  has no rand sequences, no `p_sequencer`, no `uvm_do`, so psslift needs its
  own fixture bench.

## 1. Purpose

A team with a UVM bench has hundreds of sequences and no PSS. Today they adopt
PSS by writing, for each sequence, a PSS action with mirrored rand fields, a
copy of its constraints, an `import target function`, and an SV body that
creates the sequence, assigns the fields and starts it. psslift derives all
four from the bench. The user gets a PSS action library, a component tree,
optional activities for the virtual sequences that are compositional, and
(deferred) PSS register groups from the `uvm_reg` model, in an afternoon rather than a quarter. Where a bench keeps its stimulus in tests
and component phases rather than sequences, which internal benches often
do, the test's skeleton lifts to an activity and its inline code shifts
verbatim into imports (§6.9), so nothing has to be rewritten before PSS
runs the bench. The acceptance test for all of this is §13: a team is
running PSS on its own bench, with a result the bench could not give,
inside an hour.

The verb is deliberate: the tool lifts bench code into PSS. PSS is the
destination; the bench is the source. It never goes the other way.

### 1.1 Non-goals

- Translating driver, monitor, scoreboard or reactive (slave) sequence code.
  That is bench-side behaviour, not stimulus; §6.6 classifies it out.
- Recovering intent that is not in the text: factory overrides in force,
  config_db values set elsewhere, phasing. §6.1 says what is and is not
  visible.
- Replacing `pssc`. psslift writes PSS source and SV glue; `pssc` compiles
  them as it compiles anything else.
- Being a general SV-to-PSS translator. Every rule in §6 is about UVM idioms.

## 2. Vocabulary

- **Lift**: derive PSS source and glue from bench code.
- **Leaf sequence**: a `uvm_sequence` whose body the lifter does not translate.
  It becomes an opaque action: rand fields and constraints in PSS, the body
  still in SV.
- **Compositional sequence**: a sequence whose body only starts other
  sequences and composes them with `fork`, loops, `if`, `randcase`. It becomes
  a compound action with an activity.
- **Residual constraint**: an SV constraint the lifter could not express in
  PSS. It stays in the sequence and is enforced by the glue (§6.4).
- **Shift**: move a run of inline SV procedural code, unchanged, into a
  generated import implementation. The code keeps working because it is the
  user's own code; PSS gains the structure around it (§6.9).
- **Segment**: a maximal run of consecutive statements in a body that the
  activity rules do not translate. A segment becomes one shifted import.
- **Glue**: the generated SV package that implements the PSS imports by
  running the sequences and by hosting the shifted segments.
- **Report**: `lift-report.json` and `.md`, one row per class and per
  constraint, saying what was lifted and what was not, with both locations.

## 3. Architecture

```
  bench .sv/.svh, filelist, UVM library
            |
            v   pyslang (Compilation, bound AST)
  psslift.model.uvm           --> component tree, config_db, sequencer
            |                     resolution, activity tree (psslift's own
            |                     UVM reading; pyslang only)
            v
  psslift.model                --> LiftModel (§5): agents, sequencers,
            |                     sequence classes with typed rand fields and
            |                     bound constraints, reg blocks
            v
  psslift.lift                 --> PSS source (§6), SV glue (§7), report (§8)
            |
            v
  pssc compile / pssc sv-api   (unchanged; or through the pssc.sources plugin)
```

### 3.1 Packages and dependencies

- **psslift** is a new package in the psstools toolbox, console script
  `psslift`, Python, same venv conventions as pssc. It depends on `pyslang`
  (>= 12.1, < 13) and `pssparser` to check its own output. It does not
  import `pssc`; it registers one entry point that pssc discovers (§7.3).
- **psslift does not depend on sphinx-systemverilog** (owner, 2026-12-02).
  It reads UVM itself, through pyslang: class classification, the component
  tree, the sequence body walker (with `randcase`), sequencer resolution and
  config_db sites live in `psslift.model.uvm`. sphinx-systemverilog's
  `model/uvm.py` is Apache-2.0 reference material; a ported algorithm keeps
  a header comment naming its source file and an entry in `NOTICE`.
  Filelists go through `pyslang.driver.Driver`.
- **pssc** gains one small seam, the `pssc.sources` entry-point group (§7.3),
  and nothing else. pyslang never becomes a pssc dependency.

### 3.2 Layering rules, each to be tested

- psslift never imports `pssc`. (`tests/test_layering.py`, like pssc's.)
- `psslift.lift` never imports `pyslang`. It reads `LiftModel` only, so the
  PSS and SV writers can be tested from hand-built models and the pyslang
  side can change alone. (`psslift.model` and `psslift.frontend` are the only
  code that imports pyslang.)
- psslift never imports `sphinx_systemverilog`.
- Every refusal is located in the SV source (§8). A `ValueError` is a tool
  bug, as in pssc.
- The PSS writer emits source text that `pssparser` accepts with no warnings
  on the fixture benches. A test runs it.

## 4. Inputs

```
psslift uvm -f bench.f [+incdir+DIR] [+define+NAME=V] --uvm PATH
            --env CLASS [--test CLASS ...] [--root-inst NAME]
            [--shift tests|sequences|all] [--config psslift.toml]
            -o OUTDIR [--strict] [--report lift-report.json]
```

- `--test CLASS` names the `uvm_test` classes to lift under §6.9; default is
  every concrete test class in the compilation. `--shift` defaults to
  `tests` (ruling 6 in §11).

- `-f` is a plain filelist with `+incdir+`/`+define+` lines, which is what
  every bench already has. The frontend builder takes include dirs and
  defines through pyslang `PreprocessorOptions` (`model/builder.py`
  `_parse_options`).
- `--uvm PATH` names a UVM library source tree, compiled with the bench.
  Required. Elaborating against the real library is what tells
  `uvm_sequence #(T)` from a user base class and resolves `type_id`. The
  bundled Accellera library under `packages/uvm/src` is the default when
  present. (An `.svdb` declaration-database path, as sphinx-systemverilog
  offers, is out of scope while psslift does not depend on it.)
- `--env CLASS` is the `uvm_env` (or test) class whose tree becomes the PSS
  component tree. `--root-inst` is its instance name in `uvm_root`, default
  `uvm_test_top.env`, needed for the instance paths of §6.5.
- `psslift.toml` overrides what inference gets wrong: a sequence's
  sequencer, a class to skip or force-lift, a PSS name, a constraint to
  leave residual. Every key corresponds to a report row, so a user fixes a
  report by adding the row's suggested line.

## 5. The lift model

`psslift/model/build.py` builds a `LiftModel` from the pyslang `Compilation`
that `psslift.frontend` keeps live (from `pyslang.driver.Driver`). Dataclasses, all with an SV
`Loc(file, line, col)`:

- `Env(cls, inst_path, children: list[Inst])`, `Inst(name, cls, path,
  children)`: from `UvmProvider.uvm_tree()` (elaborated creation sites in
  `build_phase`).
- `Agent(cls, sequencers: list[SeqrMember])`, `SeqrMember(name, item_type,
  path)`: a class deriving from `uvm_agent`, or any component holding a
  `uvm_sequencer #(T)` member.
- `SeqClass(cls, base, item_type, p_sequencer: Optional[ClassType],
  rand_fields: list[RandField], constraints: list[ConstraintBlock],
  outputs: list[Field], body: BodyClass, response: bool)`.
  - `RandField(name, sv_type, pss_type: Optional[PssType], rand_mode,
    refusal)`: `ClassPropertySymbol.randMode`, type through
    `ClassPropertySymbol.type` (`isSimpleBitVector`, `bitWidth`, `isSigned`,
    `isEnum`, `isString`, `isFixedSize`, `isUnpackedArray`, `isQueue`,
    `isClass`, `isFourState`). Inherited fields are included, since
    `ClassType.baseClass` is resolved; a field's declaring class is kept for
    the report.
  - `ConstraintBlock(name, kind: hard|soft-mixed, items: list[LiftedConstraint
    | Residual])`: from `ConstraintBlockSymbol.constraints`, a bound
    `ConstraintList` of `ExpressionConstraint`, `ImplicationConstraint`,
    `ConditionalConstraint`, `ForeachConstraint`, `UniquenessConstraint`,
    `SolveBeforeConstraint`, `DisableSoftConstraint`. `pure`/`static`
    constraint flags from `ConstraintBlockFlags`.
  - `outputs`: non-rand fields the body assigns and never reads before
    assigning (write-only scan over the body, same idea as pssc's
    `scan_write_only`). These are candidate return values (§6.4).
  - `BodyClass`: `leaf | compositional(ActivityTree) | reactive | abstract`.
    From `UvmProvider.activity()`'s `UvmActivity` tree with the §6.6 rules.
    `reactive`: body contains `forever`, or `get_response`/`peek` in a loop
    with no `start`; left in the bench.
- `RegBlock(cls, inst, maps, regs: list[Reg], subblocks)`,
  `Reg(name, offset, width, fields: list[RegField], access, array: Optional
  [(count, stride)])`: §6.7.

The model carries `provenance` on every lifted item: the SV location and,
for a macro expansion, the macro name from `SourceManager.getMacroName` on
`isMacroLoc` locations, as `model/uvm.py` `_macro_key` already does. The
report shows the user's spelling (`` `uvm_do_with ``), the lifter decides on
the expansion.

## 6. Lifting rules

### 6.1 What the text shows and what it does not

The lifter reads declared classes. It cannot see which factory override is in
force at run time, nor config_db values set by a test. Consequences, each
stated in the report header:

- The glue creates sequences through `type_id::create`, so overrides apply
  at run time. A lifted action therefore describes the declared class, and a
  derived override with extra constraints makes those residual (§6.4), which
  the glue enforces. This is correct, if less constrained than the user might
  expect.
- Overrides the elaborated tree can see (`UvmOverrides`) are reported, and a
  `set_type_override` to a class with different rand fields is a warning.
- A sequence whose body reads config_db for a value that steers stimulus is
  lifted as a leaf; the value stays bench-side.

### 6.2 Types

| SV rand field type | PSS | Note |
|---|---|---|
| `bit [N-1:0]`, `bit`, `byte`/`shortint`/`int`/`longint` unsigned | `bit[N]` | |
| signed integral | `int[N]` | |
| `logic`/`reg` [N] | `bit[N]` | 4-state: reported; the glue passes 2-state |
| `int` | `int` | PSS `int` is 32-bit signed |
| enum (package or class scope) | PSS `enum` with the same items and values | emitted once per SV enum; the glue casts both ways |
| `string` | `string` | input only: `sv-api` has no string return |
| packed struct | `struct` with `bit[N]` fields | passed flattened through the glue (`sv-api` has no struct arguments) |
| fixed unpacked array of the above | PSS array | the glue assigns element by element |
| dynamic array, queue, associative array | refused | the field is left to the residual randomize and reported |
| `rand` class handle (`rand sub_item_t item`) | refused | reported; a common idiom with no PSS form in v1 |
| `real`, `chandle`, event, virtual interface | refused | |

`randc` lifts as `rand` with a report note. A field with `rand_mode(0)` set
in the class body is not lifted. Width above 64 bits is lifted (PSS has no
limit) and refused only by pssc's C targets, as today.

### 6.3 Constraints

A constraint block lifts item by item. Every item is either lifted to PSS or
residual. The glue enforces the whole SV block regardless (§6.4), so lifting
a constraint changes what PSS can reason about, never what is legal.

| slang constraint | PSS | Residual when |
|---|---|---|
| `ExpressionConstraint`: relational, equality, `&&`, `\|\|`, `!`, `?:`, arithmetic, bitwise, shifts, bit and part selects, array element with constant or rand index | same | an operand is a function call, a non-rand class member read, a hierarchical reference outside the class, `$`, a 4-state operator (`===`, `!==`), `inside` with a non-constant range bound, a string operand |
| `inside {a, [lo:hi], ...}` | `in [a, lo..hi, ...]` | an element is not a constant or rand field |
| `dist` | `dist` | weights not constant |
| `ImplicationConstraint` `a -> b` | `a -> b` | antecedent or consequent residual |
| `ConditionalConstraint` `if/else` | `if/else` | a branch residual |
| `ForeachConstraint` over a fixed array | `foreach` | the array is dynamic, or the body is residual |
| `UniquenessConstraint` | `unique { }` | over a slice (pssc CS.25 is unenforced) |
| `SolveBeforeConstraint` | dropped with a note | PSS has solve order constraints but pssc's solver ignores ordering for correctness; a note is enough |
| `soft` item | `soft` | never |
| `DisableSoftConstraint` | refused | always; the whole block is residual |
| `constraint_mode` toggled in the body | refused | the block is residual, since PSS has no run-time toggling |

Types flow from the bound expressions: an operand's `bitWidth`/`isSigned`
decides the PSS integer type of literals and selects, so `len inside {[1:16]}`
over `rand bit[7:0] len` lifts to `len in [1..16]` with no cast, and a
comparison across widths gets an explicit cast the way LRM 8.7 wants. Enum
items lift by name.

The option `--strict` turns any residual into an error. Without it, residuals
are reported and the glue carries them.

### 6.4 Leaf sequences become actions

For `class wr_seq extends uvm_sequence #(wb_item)` with `rand bit[7:0] len`,
`rand addr_t addr`, constraint `c_len { len inside {[1:16]}; }`, declared
`p_sequencer` of type `wb_sequencer`, in agent class `wb_agent` member
`m_seqr`:

```pss
import target function void psslift_wr_seq(chandle component_h, bit[8] len, bit[32] addr);

component wb_agent_c : uvm_component_c {   // pss-uvm-pkg; the env sets fullname (§6.5)
    action wr_seq_a {
        rand bit[8]  len;
        rand bit[32] addr;
        constraint c_len { len in [1..16]; }
        exec body {
            psslift_wr_seq(comp.component_h, len, addr);
        }
    }
}
```

Rules:

- **Every sequence lifts at its boundary to one leaf action**, virtual or not:
  PSS sees its rand variables and constraints, and its body runs in SV. A body
  with register accesses, clock waits or event waits is the normal result, not
  a refusal or a warning. A sequence that starts others gets an `info` row:
  PSS does not know what else its body uses, so running it in parallel with
  other actions may conflict. (Owner, 2026-12-23.)
- **UVM schedules the sequencer** (owner, 2026-12-23): no resource, pool or
  lock for it, in activities either, and no option to add them. Parallel
  actions on one agent are legal PSS; arbitration, lock/grab and priorities
  decide the order. Pools a user writes by hand are not affected.
- One action per concrete, non-abstract, non-reactive sequence class, in the
  component of the agent whose sequencer type matches its `p_sequencer`
  (§6.5 for binding). Name: the class name with `_a` appended (`wr_seq`
  gives `wr_seq_a`), predictable over pretty. `psslift.toml` renames.
- Every lifted rand field is an action `rand` field. A derived sequence's
  action `extends` its base's action when the base is lifted, so PSS
  inheritance mirrors SV inheritance and the base's constraints are
  inherited, not copied. A base that is abstract or has no `p_sequencer`
  still gets an abstract action for this purpose.
- Constraints per §6.3. Residual items are written as a comment inside the
  block, verbatim SV with its location, so the PSS reader sees what else
  holds.
- The import, at file scope (pssc takes no import inside a component), takes
  the lifted rand fields in declaration order, after the handle of the UVM component.
  Parameters are scalars of at most 64 bits (arrays and structs pass
  element-wise; wider fields are not passed) and a call takes at most 16
  arguments (leading ones go first through `psslift_<cls>_args<k>` calls; the first
  returns an id that the later calls take). The glue (§7) creates the sequence, randomizes with the PSS
  values pinned, and starts it.
- **Outputs**: a write-only non-rand field (`SeqClass.outputs`) of a
  liftable scalar type becomes a non-rand action field and a second import,
  `psslift_wr_seq_get_<field>(psslift_seq)`, called in `exec body` after the
  run with the id the `psslift_wr_seq` call returned, so that parallel runs
  of one sequence keep their own results. One
  import per output, because `sv-api` returns one 64-bit word. `response`
  handling (`get_response`) is reported and not lifted in v1.
- `pre_body`/`post_body`, objections and `uvm_info` in a leaf body are the
  sequence's own business and stay in SV.

### 6.5 The env becomes the component tree

From `Env`/`Inst` (the elaborated creation sites), psslift writes one PSS
component type per UVM component class that is an agent, holds a sequencer,
or has children that do; other components (scoreboards, monitors,
comparators) are skipped. The root is `--env`'s class:

```pss
component wb_env_c : uvm_component_c {
    wb_agent_c m_init;
    wb_agent_c m_tgt;
    exec init_down {
        m_init.fullname = "m_init";
        m_tgt.fullname  = "m_tgt";
    }
}
```

- Two agents of one class are two instances of one component type, which is
  exactly PSS's model: the action library is written once and the solver
  picks the instance (LRM 9.1.5.1). `comp.component_h`, the handle
  `uvm_component_c` looks up from `fullname` when the model is created, is how
  the glue finds the right sequencer at run time (the child of that component
  named by the model's `SeqrMember.name`).
- The root's own `fullname` is empty and its `component_h` null; the glue takes
  that as the env given to `set_root()`. A child created under a condition gets
  its `fullname` through `psslift_optional_s`, `""` when it is not there, so
  the model is created without it.
- In a component with several sequencers, a sequence binds to the one whose
  item type matches its own.
- **Sequencer binding** of a sequence, in order: declared `p_sequencer` type;
  else the `start(seqr)` sites of the sequence across the bench (if all name
  members of one agent class); else `psslift.toml`; else the sequence is
  placed in the root component with a report row `unbound-sequencer`, and
  its import takes a sequencer path that the user's `psslift.toml` must
  supply. The elaborated tree is the source of all of this; psslift adds no
  second walk over `build_phase`.
- A `fullname` is relative to the env at `--root-inst`. A test that
  builds the env under another name sets `+psslift.root=` at run time, which
  the glue reads once (one plusarg, following pssc's `+pssvm.*` shape).

The pssvm executor mechanism (a request carries its executor id, mapped with
`exec_path`) is another way to route an import to its instance. The handle is
used because pss-uvm-pkg provides it and it works today with `sv-api`.

### 6.6 Compositional sequences become activities (opt-in)

Off by default (owner, 2026-12-23): `--activities` or `activities = true` in
`psslift.toml` turns it on. Without it a compositional sequence is one leaf
action (§6.4). It is kept working and tested, but not extended; run-time forks
are not recognized.

Input: the sequence's `UvmActivity` tree (`model/uvm.py`, node kinds
`ACT_*`). For a sequence, translation is whole-body or none by default: the
first node outside the subset below is reported with its location and macro
name, and the sequence is lifted as a leaf (§6.4) instead. A sequence's body
is usually either compositional or not, and a leaf with its constraints is
a recognizable result. `--shift sequences` applies the §6.9 rule to
sequences too, for a bench whose virtual sequences mix the two.

| UvmActivity node | PSS activity | Condition |
|---|---|---|
| `ACT_SEQUENCE` (a `.start()` or `` `uvm_do* `` of a lifted sequence) | traversal `h;` of that sequence's action | the started class is lifted; the sequencer argument resolves to a member path (`p_sequencer.m_init.m_seqr`) which becomes `with { comp == this.comp.m_init; }`, or to the own sequencer (no `with`) |
| inline `randomize() with { ... }` or `` `uvm_do_with `` | `with { ... }` on the traversal, through §6.3 | every item lifted, else the item is residual and the traversal is still emitted (the glue enforces it) |
| sequential statements | `sequence { }` (implicit) | |
| `ACT_FORK` `join` | `parallel { }` | `join_any`/`join_none` refused in v1 |
| `ACT_LOOP` `repeat (c)` | `repeat (c)` | `c` a constant or a rand field of the sequence |
| `for (i = 0; i < N; i++)` with `i` only used as an index or `with` value | `repeat (i : N)` | N constant |
| `foreach (arr[i])` | `foreach` | `arr` a lifted fixed array |
| `ACT_DECISION` `if (cond)` | `if (cond)` | `cond` liftable under §6.3 over rand fields and constants |
| `case (x)` over a rand field or enum | `match (x) { [v]: ... }` | all arms constant |
| `randcase` | `select { [w]: ... }` | weights constant. Not yet recognized by `model/uvm.py` (survey); psslift adds a node kind or extends the provider (P3 decides; prefer extending the provider so the diagram gains it too) |
| `ACT_ITEM` (`start_item`/`finish_item` of an item) | refused | an item is a leaf's business; if the compositional body also drives items, it is a leaf |
| `ACT_DELAY`, `ACT_WAIT`, events, `ACT_OBJECTION`, `ACT_CALL` to an own task that is not itself compositional, config_db, `get_response` | refused | reported with location |
| `forever` | class `reactive` | never an action |

The compound action is placed in the component of its `p_sequencer`'s agent
or, for a virtual sequencer with no items (the usual case), in the env
component. Its rand fields and constraints lift as in §6.4. It has no
import; the body is the activity.

### 6.7 The register model

Deferred by the owner (2026-12-23), as is §6.8: register sequences lift as
leaf actions (§6.4).

`uvm_reg_block` subclasses are built procedurally in `build()`:
`create`, `configure(parent, size, lsb, access, volatile, reset, ...)`,
`add_hdl_path_slice`, `default_map = create_map(...)`, `add_reg(reg, offset)`,
`add_submap`. slang elaborates no procedural code, so psslift runs a small
interpreter over the bound statements of `build()` (and the reg classes'
`build()`), accepting:

- constant arguments (slang `ConstantValue` after folding: literals,
  parameters, enum items, `'h` constants, simple arithmetic);
- `for` loops with constant bounds for register arrays, giving `count` and
  `stride` from the `add_reg` offset expression (affine in the loop index);
- `uvm_reg_field::configure` for field position, width, access and reset.

Anything else is refused, located, for that block only. This covers the
output of every register generator the author has seen (ralgen, ralf,
PeakRDL-uvm, SystemRDL-derived) because they all emit the constant form.

Output: one PSS `reg_group_c` per block, `reg_c<struct>` per register with a
value struct of its fields, arrays with the stride, sub-blocks as nested
groups with their offsets, exactly the shape pssc's `reg_layout.py` reads.
`hdl_path` slices are emitted as `@hdl_path` annotations, which value-doc V3
already wants. The block's instance under the env gives the group's place
in the component tree, bound with `set_handle` from a base address the glue
supplies (`+psslift.base.<block>=`), since the UVM map's base address is
usually set in the env.

### 6.8 Register sequences become exec blocks (P5)

Deferred by the owner (2026-12-23), with §6.7.

A `uvm_reg_sequence` body (or any body) consisting of `reg.write(status,
value)`, `reg.read(status, value)`, `field.set`/`get`/`update`, `mirror`,
assignments, `if`/`for` with constant bounds, and `` `uvm_info `` lifts to
`exec body` over the §6.7 groups: `regs.ctrl.write_val(v)`, `write_field`,
`read`. A status check (`if (status != UVM_IS_OK)`) is dropped with a note,
since PSS has no status on a register access. `uvm_info` becomes
`message()`. Anything else refuses the body to a leaf. The payoff is that
such a sequence then compiles through op-model-c to firmware, so P5's test
runs the lifted exec body on the C target against the same register trace
as the SV original.

### 6.9 Tests and component phases: lift-and-shift

On internal benches the stimulus is often not in sequences at all. A
`uvm_test`'s `run_phase` starts a few sequences, writes registers through the
reg model, waits, forks, checks a status, and drops its objection. Agents
and envs do the same in their own `run_phase`. This is the code that should
be the activity level, and it is also where a whole-body rule fails: nearly
every such body mixes compositional nodes with procedural runs.

The rule for a test or a component phase is therefore different from §6.6:

1. **Classify each statement** of the phase body (`UvmSequence.method` is
   already `run_phase`/`main_phase` for a component, survey) with the §6.6
   table. A node in the table lifts; a node outside it opens a segment.
2. **Segments shift.** Each maximal run of untranslated statements becomes
   one generated leaf action `<test>_s<N>_a` in the component (`N` from 1,
   in body order, with the source line range in a comment) whose `exec body`
   calls one import, `psslift_<test>_s<N>(...)`. The glue implements it with
   the segment's statements **verbatim**, inside a generated class that
   holds a handle to the test or component instance (`pss_uvm_handle`), so
   `env.m_agent`, `regmodel.ctrl` and `m_sequencer` resolve as they did.
   Nothing is rewritten; a `` `uvm_info `` keeps its id and the reg model
   call keeps its status handling.
3. **Locals cross segments as action data.** A local the body declares and
   a later segment reads becomes a field of the compound action, written by
   the segment that assigns it (an output, §6.4) and passed into the one
   that reads it (an import argument). A local of a type §6.2 refuses merges
   its two segments and everything between them into one segment, which is
   the honest answer: that stretch of the test is one block of SV. The
   report says which local caused the merge.
4. **Objections are the bracket.** `raise_objection`/`drop_objection` around
   the whole body are dropped: the PSS host sequence holds the objection.
   Any other objection use is a segment.
5. **Delays and waits** (`#`, `@`, `wait`) become a shared leaf action
   `psslift_wait_a` with one import taking the time or the event name, not a
   segment, because a wait between two sequence starts is the activity's
   business and a one-statement segment would hide it.
6. **Config knobs.** A `uvm_config_db::set` in `build_phase` stays in the
   test's SV, which the generated test (§7.2) `extends`, so the knob values
   are in force; a knob the body reads with `get` and uses in an `if` or a
   `repeat` count becomes a `rand` field of the compound action with a
   `default` constraint to the read value when it is constant, otherwise a
   segment boundary. That is the first place PSS adds variation the test did
   not have.
7. **Register accesses** in the body are a segment until P4; after P4 and
   P5 they lift to `exec body` statements (§6.8) and no longer open one.

Output for `class dma_smoke_test extends base_test` whose `run_phase`
configures a channel through the reg model, starts `wr_seq` twice on
`m_init` inside a `repeat`, forks a `rd_seq` on `m_tgt`, and polls a status
register:

```pss
component wb_env_c : uvm_component_c {
    // ...
    action dma_smoke_test_a {
        rand bit[8] n_wr;                 // from repeat (cfg.n_wr): a config knob
        constraint c_n_wr { default n_wr == 2; }
        activity {
            do dma_smoke_test_s1_a;       // run_phase lines 31-38: channel setup via regmodel
            parallel {
                repeat (n_wr) { do wb_agent_c::wr_seq_a with { comp == this.comp.m_init; }; }
                do wb_agent_c::rd_seq_a with { comp == this.comp.m_tgt; };
            }
            do dma_smoke_test_s2_a;       // run_phase lines 47-55: poll status, check
        }
    }
}
```

The test still does exactly what it did. What is new is that PSS now owns
the skeleton: the `parallel`, the `repeat` count as a `rand` with a
`default`, the choice of agent instance as a solver variable, and each
started sequence as a constrained action. Every one of those is a point
where `pssc` can vary the test, and §13 is about showing that in the first
hour.

A component's `run_phase` lifts the same way into that component. A phase
with a `forever` loop is reactive (a monitor-like component) and is reported,
not lifted. A test class with no `run_phase` body of its own inherits its
base's lifted action.

## 7. Generated outputs

For `--env wb_env`, `OUTDIR` holds:

```
wb_env_lift.pss           components, resources, actions, enums, reg groups
wb_env_lift_glue_pkg.sv   the import object and host sequence (§7.1)
wb_env_lift_test.svh      a base test that runs a PSS export (§7.2)
lift-report.json / .md    §8
psslift.toml.suggested    one line per report row the user may want to fix
```

### 7.1 The glue package

`pssc sv-api IMAGE` generates `<root>_rt_pkg` with `<root>_imp_if` (one pure
virtual per import) and `<root>_imp_base #(BaseT)` (survey: `sv_api.py`
`_import_proto`, `_sv_type`). psslift's glue extends it, as the WB DMA bench
does with `wb_dma_c_imp_base #(uvm_object)`:

```systemverilog
package wb_env_lift_glue_pkg;
  import uvm_pkg::*; `include "uvm_macros.svh"
  import pss_uvm_pkg::*;
  import wb_env_c_rt_pkg::*;

  class wb_env_lift_imp extends pss_uvm_imp #(wb_env_c_imp_base #(uvm_object));
    // memory primitives: pss_uvm_imp's router (§7.1.1)

    virtual task psslift_wr_seq(input bit [63:0] component_h, input bit [7:0] len, input bit [31:0] addr);
      wb_sequencer seqr; wr_seq seq;
      seqr = pss_uvm_handle #(wb_sequencer)::get(psslift_seqr(component_h, "m_seqr", "wr_seq"));  // child by name, $cast
      if (seqr == null) return;
      seq = wr_seq::type_id::create({"psslift_", seqr.get_full_name(), "_wr_seq"});
      if (!seq.randomize() with { len == local::len; addr == local::addr; })
        `uvm_error("PSSLIFT", $sformatf("residual constraint refused PSS values for wr_seq (len=%0d addr=%0h); see lift-report.md", len, addr))
      seq.start(seqr);
    endtask
  endclass
endpackage
```

- **Pinned randomize, not assignment.** `randomize() with` keeps every SV
  constraint in force, lifted and residual alike. A PSS value that violates
  a residual constraint fails here, named, which is the only honest contract
  for a partial translation. `rand_mode(0)` plus assignment would silently
  run an illegal sequence.
- Array fields pin with `foreach`; enum fields cast from the PSS integer;
  packed structs reassemble from their flattened arguments.
- Output getters read the field of the instance whose id they are given; the
  getter of the last output drops it.
- `stim_id`: the vm platform already calls `pssvm::set_stim_id` before each
  import (`<root>_vm_plat`), so a sequence started from the glue runs under
  the action's id; the debugger attributes its items with no bench change.
  A `psslift_item_ext` sequence-item extension that stamps items is a later
  addition.

#### 7.1.1 Memory primitives

The lifted model has no register accesses of its own until P4, so the
glue generates nothing for them. The imp is a `pss_uvm_imp`, whose router
serves the `pss_mem_if` methods from the register block, bus or backend the
user names on it, and is a `uvm_fatal` when nothing takes an access.

### 7.2 Host sequence and test

As in `wb_dma_par_xfer_seq`, a generated `wb_env_lift_host_seq` holds the VM.
It is a `pss_uvm_host_seq`: `pss_uvm_load()`, `set_root()` on the imp,
`wb_env_c_rt::create(vm, imp)`, then the export named by `+psslift.export=`. A `wb_env_lift_test extends
<user test base>` starts it on the first sequencer in `run_phase` with an
objection held. The user's own test can do the same in three lines; the
generated one is for the differential test and the first run.

### 7.3 The pssc side: `pssc.sources`

One new entry-point group in pssc, next to `pssc.preludes` (`preludes.py`
L45) and modelled on it:

```python
# group "pssc.sources"; a contributor is
def lift(path: str, opts) -> Optional[list[tuple[str, str]]]:
    """Return PSS units for a source this plugin claims, or None to decline."""
```

- `driver.compile` (L274, where `opts.sources` is set) asks each contributor
  in entry-point name order about each source; the first to return a list
  wins and its units replace the path in what reaches `frontend.Parser.parse`
  (L245). Nothing today classifies by extension, so a `.sv` file is parsed as
  PSS and fails with a syntax error; after P0 it is lifted or declined.
- `PSSC_NO_PLUGINS=1` disables it with everything else. A failing contributor
  is reported, not fatal, exactly like `prelude_errors`.
- psslift registers `psslift.pssc_plugin:lift`, which claims `.sv`, `.svh`
  and `.f`, runs the §4 lift with options from a `psslift.toml` next to the
  file, writes the glue beside the pssc output directory, and returns the PSS
  text. This is what makes `pssc compile bench.f model.pss` work. It is a
  convenience over the CLI, not the primary path, because the glue and report
  are outputs the user needs to see.
- Tests: pssc's `test_plugin_integration.py` pattern (`install_plugin`,
  `discovering`) with a fixture contributor that claims `.txt`.

## 8. Diagnostics and the report

Every item psslift could not lift carries:

- the SV location (file, line, col from slang; the macro name and the
  expansion site when `isMacroLoc`), in the user's spelling;
- a category: `type`, `constraint`, `body`, `sequencer`, `reg`, `override`;
- a one-line reason naming the construct and the rule (`§6.3: function call
  in constraint`);
- when applicable, the `psslift.toml` line that would resolve it.

The same text is written into the generated PSS as a comment on the affected
action, constraint block or component, so the reader of either file sees the
gap. `lift-report.json` is stable, versioned like pssc's manifest, and is
what the differential test and any downstream tool read; the `.md` is for
people. `psslift uvm --strict` exits non-zero on any row of category
`constraint` or `body` and is meant for CI once a bench is clean.

## 9. Testing

The WB DMA UVM bench is not a fixture for this: it has no rand sequences, no
`p_sequencer` and no `uvm_do`; its sequences call the op-model facade
(survey). psslift ships its own.

**Fixture bench A** (`tests/fixtures/bench_a/`, synthetic, small, in-repo):
two agents of class `wb_agent` (`m_init`, `m_tgt`) and one `irq_agent`;
leaf sequences with rand fields of every §6.2 row including the refused
ones; constraint blocks exercising every §6.3 row, including one residual
(a function call) and one `soft`; a derived sequence adding a constraint; a
virtual sequence over a virtual sequencer with `fork/join`, `repeat`, a
`randcase`, an `if` on a rand field, `` `uvm_do_with `` on both agents by
member path; a reactive slave sequence with `forever`; a `uvm_reg_block` in
generator style with a register array; a `uvm_reg_sequence`; and two tests
for §6.9: one that only starts sequences, and one `dma_smoke_test`-shaped
test whose `run_phase` mixes reg-model setup, a `repeat` over a config knob,
a `fork` across both agents, a wait, and a status poll, with a local that
crosses two segments. A trivial DUT or a TLM-only env, so Verilator builds
it in seconds.

**The ladder.** Each rung tests a different claim, from a bench we control
completely to one we do not control at all.

| Rung | Bench | Proves | Simulator |
|---|---|---|---|
| 1 | Fixture bench A (above) | every rule row; the differential, mutation and lift-and-shift levels in CI on every commit | Verilator, xezim |
| 2 | The featherweight VIP library (`/repos/featherweight-vip`: `fwvip-wb`, `-gpio`, `-spi`, `-uart`, `-riscv`) and `fwvip-example-uart16550`, a complete UVM bench on an open-source DUT | Tier 1 as it occurs in practice: VIP sequences with rand fields and constraints, a reg model, an env, tests. Ours, so covergroups and the observer go in without asking. The first honest timing of §13's hour | Verilator |
| 3 | `examples/fw_wb_dma_uvm` | not a lift target (no rand sequences). The glue oracle: adapter, import object, host sequence and `stim_id` path are the pattern psslift generates; its flow is the one the generated `flow.yaml` copies; P4 checks the lifted register groups against a PSS register model we trust | Verilator |
| 4 | Accellera `ubus` (external, Apache 2.0, fetched when `PSSLIFT_UBUS=path` is set, not vendored) | the canonical idioms as their authors wrote them: rand sequences, a virtual sequence, config knobs, a scoreboard. Small enough to lift in minutes; the public demo | Verilator |
| 5 | OpenTitan DV (external, Apache 2.0; Ibex or core-v-verif as fallback) | the industrial stress test: hundreds of `cip_base_vseq` virtual sequences, hjson-generated RAL, heavy macros, a coverage model per block. Breaks pyslang elaboration, macro provenance, the reg interpreter and the segment rules before anything else does. Static lift and the observe report only, until xezim carries it | xezim |

Build the material in the order 1, 2, 4: rung 2 is the first honest timing
of the hour, rung 4 the first time someone outside the team recognizes the
bench.

**Simulators.** Rungs 1 to 4 run under Verilator as the WB DMA flow does.
xezim is the second simulator and the one the "no bench edits" claim depends
on, since UVM under Verilator already needs concessions a customer bench will
not have made. Bench A runs on both in CI.

**The metrics harness** (`psslift/bench/`) is the same at every rung and is
what makes "better" (§14) a number: run the original suite observed, the
lifted suite pinned, the lifted suite released; compare item traces for
subsumption, covergroup bins for generalization, test count and simulation
cycles for factorization, and the observed-versus-allowed list for insight.
covsight reads the simulator's UCIS and pssunit's `.cdb`, so one report
serves. Bench A and the rung 2 benches get covergroups before anything is
lifted, for this reason.

Levels:

1. **Model**: `LiftModel` from bench A, asserted field by field: types,
   constraint kinds, `p_sequencer`, body classification, reg offsets. Pure
   pyslang, no simulator.
2. **Writers**: PSS and SV text from hand-built `LiftModel`s (no pyslang),
   compared to goldens, with the pssc rule: regenerate only with an intended
   change. `pssparser` accepts the PSS with no warnings; `pssc compile
   --target op-model-sv-vm` and `pssc sv-api` accept it.
3. **Differential run** (Verilator; `sim` marker, as pssc's): the generated
   test runs an export that traverses each lifted action N times. Each
   sequence's randomize-with must succeed every time (no residual
   refusals), and the item trace recorded by a monitor must satisfy the SV
   constraints evaluated on the item (a `check()` the fixture provides).
   Then the same sequences run natively N times and both value sets are
   compared for the same support on each rand field, so a constraint the
   lifter silently dropped shows as a narrower or wider PSS distribution.
4. **Mutation**: the same run with one lifted constraint deleted from the
   PSS must produce at least one residual refusal. This is what proves the
   pinned-randomize contract is doing work, in the spirit of pssc's HAL
   fixture that is also run on mutated output.
5. **Activities** (P3): the virtual sequence's lifted activity, driven from
   PSS, produces the same sequence-start order and multiplicities on each
   sequencer as the native body over the same seeds' choices, modulo the
   randomness of each. Checked on counts and ordering constraints, not on
   values.
5b. **Lift-and-shift** (P3b): the lifted test action, run from PSS with every
   `rand` pinned to its `default`, produces the same item trace on each
   sequencer and the same register trace as the native test, item for item.
   Then with the pins released, every run's trace still passes the fixture's
   checker, and at least one run differs from the native trace, which is
   the variation claim of §13 made checkable.
6. **Registers** (P4, P5): offsets from the lifted groups equal those the
   UVM model reports at run time (`get_address()`), asserted for every
   register of bench A; the P5 exec body through op-model-c yields the same
   bus trace as the SV sequence.
7. **Layering and docs**: §3.2 rules; the README's shell examples name real
   options (pssc's `test_doc_examples` pattern).

## 10. Build order, with the reason for the order

- **P0 first and alone**, in pssc. It is thirty lines, has value for any
  future front end, and the plugin test harness already exists.
- **P1 is the product.** Leaf actions plus glue is the whole of the
  immediate value and exercises every layer: pyslang model, type and
  constraint lifting, PSS writer, SV writer, pssc round trip, Verilator.
  Fixture bench A is built in P1 with only what P1 needs; later steps add
  to it.
- **P2 next** because P3 depends on `comp` steering and instance paths.
- **P3** gives the M9 inference machinery real compositional actions to
  work on and is where psslift starts to produce scenarios, not wrappers.
- **P4 before P5**, and both after P3, because the register model is the
  thing most likely to be wanted independently (value-doc V3) and P5 is the
  strategic payoff, portability to firmware, which should rest on a proven
  register import.
- **P6 dropped.** psslift reads UVM through pyslang itself (§3.1), so
  there is no sphinx-systemverilog API to split out.

## 11. Rulings needed from the owner

1. **Naming**: `<class>_a` for actions, `<member>_r` for resources,
   `<class>_c` for components, `psslift_<class>` for imports. Keep SV names
   or apply pssc's conventions (`_c`, `_a`, `_s`, `_e`)? Design assumes
   pssc's conventions, overridable in `psslift.toml`.
2. **Residual constraints by default**: carry them (default here) or refuse
   (`--strict`)? The design keeps carry as default because a first run on a
   real bench will have residuals, and a run that works and reports beats
   one that refuses.
3. **`solve before`**: drop with a note (design) or emit and let pssc
   handle it? pssc's constraint rows do not list solve-order constraints.
4. **Instance path field**: settled. Lifted components extend pss-uvm-pkg's
   `uvm_component_c` and pass its `component_h`; there is no `inst` string.
5. **Where psslift lives**: its own repo in psstools (design) or a
   directory in pssc's tree for the first steps? Design says its own repo
   from day one, because the §3.2 layering rule is easier to keep across a
   package boundary than a directory one.
6. **Shift by default**: tests and component phases always shift (§6.9);
   sequences shift only under `--shift sequences`. Should sequences shift by
   default too? The design says no, because a leaf action with its
   constraints is a cleaner result for a sequence, and a user who wants more
   asks for it.
7. **Segment naming**: `<test>_s<N>_a` with the line range in a comment.
   Alternatives are a name from the first `uvm_info` id in the segment, or
   from a `// psslift: <name>` comment the user adds. The design does the
   numbered form and honours the comment when present.

## 12. Risks

- **pyslang API drift**: the venv has 12.1. psslift pins `>=12.1,<13` and a
  dependency-floor test lists every pyslang API it calls.
- **Owning the UVM reading.** sphinx-systemverilog's `model/uvm.py` (the
  reference) was built to draw diagrams and drops things a translator needs
  (it counts `randcase` under `other`). psslift writes its own, scoped to
  what the lift rules read; the risk is scope creep toward a general UVM
  model. Each piece lands with the rule that reads it.
- **`sv-api` type limits**: no struct arguments, no string returns. The glue
  flattens and uses getters. If lifted benches commonly return strings, the
  fix is in `sv-api`, not psslift.
- **Reg model interpreter scope**: a hand-written `build()` with helper
  functions defeats §6.7. The report says so per block, and SystemRDL or
  IP-XACT input is the natural second `psslift` subcommand.
- **Expectation gap**: users will expect the virtual sequence that drives
  items and composes sub-sequences to become an activity. §6.6 refuses it
  to a leaf, located. The report must make the fix (split the sequence)
  obvious, or the tool will look weaker than it is.

## 13. The first hour

The goal is lift-and-shift: a team with a bench and no PSS is running PSS
against their own DUT, with a result their bench could not have given them,
inside an hour. The hour is the product's acceptance test, and fixture bench
A plays the part of the bench in CI. What the hour looks like:

1. **Lift** (minutes 0-10). `psslift uvm -f bench.f --uvm $UVM --env
   my_env --test dma_smoke_test -o lift/`. The report says how many
   sequences lifted to leaves, how many to activities, how many tests
   shifted, and lists the residuals with the `psslift.toml` lines to fix
   them. Nothing has to be fixed to continue.
2. **Compile and run unchanged** (minutes 10-25). The flow template psslift
   writes (`lift/flow.yaml`: psslift, then `pssc compile` to
   `op-model-sv-vm`, `pssc sv-api`, the user's simulator) builds the bench
   with the glue and runs `dma_smoke_test_a` with every `rand` at its
   `default`. The test passes as it did. This is the shift: nothing the
   user wrote has changed behaviour, and it is a checkable claim (§9 level
   5b).
3. **The insight** (minutes 25-60). Three things the bench could not do
   before, each a one-line change or none:
   - `pssc test` with the defaults released: the `repeat` count, the
     agent choice and every lifted constraint vary, and the same checker
     passes or finds the first bug. The §6.9 example turns one test into a
     family.
   - **Scenarios no test runs**: `psslift explore lift/` reads the lifted
     model and writes `explore.pss`, a compound action per sequencer group
     that `select`s among every lifted action bound to that sequencer, and
     a `parallel` of those groups across agents, legal by construction
     because the resource pools say what can overlap. On most benches that
     is a combination no hand-written test has, and the report lists the
     lifted actions no lifted test traverses, which is coverage of the
     bench's own stimulus library the bench never had.
   - **The test as a picture**: the debugger and `pssc` already show an
     activity as actions with `stim_id` attribution, so the shifted test's
     items and register writes are grouped under the action that caused
     them in the first run, with no bench change (value doc §4).

What makes this an hour and not a quarter is that steps 1 and 2 require no
editing. Every shortfall is a report row with a suggested fix, and the run
goes ahead without it. The wow is step 3, and it rests on the resource model
of §6.5 and the `rand`-with-`default` knobs of §6.9, which is why P2 and P3b
are on the path to the first demo and P4-P5 are not.

## 14. From a lifted bench to a better suite

The lift gives a team their bench in PSS. The next claim is that the PSS
suite is better than the one they had, and that claim has to be defined so
it can be measured on their bench with their metrics.

### 14.1 What "better" means, each with its test

1. **Subsumes.** Every original test is a point in the PSS suite's space:
   pinned to the observed values, the PSS run reproduces the original item
   trace, item for item. This is what lets a team delete tests.
2. **Generalizes.** The legal space is larger than the set of points the
   suite visited, every new point is legal by the model, and the bench's own
   covergroups show new bins hit. Their covergroups are the fitness function.
3. **Factorizes.** Fewer scenario descriptions than tests, the variation in
   constraints. A count: "240 tests are 17 scenarios with 31 knobs".

### 14.2 Observe first (O1)

`psslift observe -f bench.f --uvm $UVM -o obs/` compiles one extra package
into the unmodified bench and runs the suite as it is. The observer is
bench-neutral: IEEE 1800.2 recording (a `uvm_tr_database` the user never
edits a line for; the value doc's `pss_tr_database`) gives sequence and item
begin and end with nesting; `uvm_reg_cbs` gives every register access;
`uvm_sequence_base` and phase callbacks give test and sequence boundaries,
config_db reads and the factory overrides actually in force. The trace is
trlog, with no PSS in it.

The report, also with no PSS in it: sequence families (tests whose traces
are isomorphic modulo values), the value support of every rand field, the
concurrency matrix (which sequencers were ever active together), redundant
tests (one trace a sub-trace of another), sequences the suite never starts,
and the knob values in force per test. This is the cheapest first contact,
needs no PSS knowledge, and every row of it is a reason to lift. It also
feeds the lift with facts the static pass would otherwise guess: dynamic wins
over static wherever they disagree, and the report says so, since that is an
override or a knob the text hid.

### 14.3 Induce the activity from traces (O2)

One trace of a test is a tree: nesting from begin and end, `parallel` from
overlapping intervals, `repeat` from identical consecutive subtrees. Several
seeds of one test merge: a count becomes a range, a choice a `select`, a
value a set. Pure trace induction is fragile, so the static skeleton from
§6.6 and §6.9 is the alignment and the traces fill in what was taken. Across
a suite, tests of one family collapse into one compound action whose knobs
take the family's observed values.

**Observed versus allowed is the insight.** The lifted constraints say what
the sequences allow; the traces say what the suite exercised. The
difference is a list: lengths never above 64 though 256 is legal, two agents
never concurrent though the resource model permits it, an enum item never
chosen, a relationship (alignment, ordering) that held in every trace though
nothing requires it (Daikon-style invariant inference over item values).
Each row is one of two things, and the tool cannot tell which: a constraint
missing from the model, or a coverage hole. The user decides per row, in
`psslift.toml`, and either answer improves the suite. An inferred invariant
is a hypothesis from samples and is never added to the model silently.

### 14.4 The suite psslift writes

A pssunit suite in three tiers, each test naming its provenance:

1. **Reproductions**: every original test pinned, the regression
   equivalence check (14.1 claim 1).
2. **Families released**: the same compound actions with knobs free, under
   the same checkers (claim 2 and 3).
3. **Gap scenarios**: one per observed-versus-allowed row the user marked as
   a hole, generated as a scenario that reaches it, or refused with the
   solver's reason when it is unreachable.

### 14.5 Closing the loop on coverage (O3)

Run the suite, read the covergroups, compare. Uncovered bins steer scenario
generation through the M9 inference and cut-point machinery; that is where
the suite stops being a translation and starts being generated. It is the
claim that justifies "better" against a mature constrained-random bench
(coverage closure in fewer cycles on the team's own covergroups), the claim
with the least evidence today, and the first thing the §9 harness measures
on rung 2.

### 14.6 Debug and coverage: what the lifted suite must deliver

These are acceptance criteria for P3b, O1 and O2. Each is something UVM
alone does not give, and each follows from PSS owning the skeleton and the
values rather than from new machinery.

Debug:

- **Attribution with no bench edit.** Every item, register access and UVM
  report is tagged with the action that caused it (`stim_id`, set by the vm
  platform before each import; the glue starts sequences under it). A
  failure in a shifted segment reads "in `dma_smoke_test_a`, segment 2,
  lines 47-55, iteration 3", not a line in a sequence. The recording
  database puts the bench's own transactions in the same trlog.
- **A failure is a test, not a seed.** The failing run's solve trace is a
  pinned PSS test: same actions, instances and values, replayable under any
  seed and after bench changes. A bug report is a readable scenario.
- **Why this scenario.** Which constraint bound the value, which pool gave
  the instance, what the lookahead ruled out (value doc V5; the M9 failure
  messages).
- **What-if without recompiling.** Change a constraint or pin a knob, re-solve,
  rerun, through the image reload path in `simulation.rst`.

Coverage:

- **Scenario coverage on day one.** pssunit samples a covergroup per
  operation and writes UCIS for covsight, so the lifted suite has coverage of
  the stimulus space (actions, combinations, orderings, parallelism,
  instances, knob ranges) without anyone writing a coverage model.
- **Reachability.** The observed-versus-allowed list is the uncovered part of
  the scenario space, and the solver says whether each gap is fillable and
  what fills it. An empty UVM bin says neither.
- **One view.** The simulator's UCIS and pssunit's `.cdb` merge in covsight,
  so a scenario bin and the DUT bins it hit are one report.

Conditions, or none of it lands:

- **Zero bench edits** for observe, lift, attribution and recording: one
  package in the compile, plusargs for the rest.
- **The checks come along.** Scoreboards do; inline test checks shift inside
  segments and are flagged when a released knob could move them. A check
  that passes vacuously does not fail the subsumption tier, so the report
  must name them.
- **Their metrics.** Every claim is measured on the bench's own covergroups
  and regression time, never on ours.

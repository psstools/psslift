# Lifting rules

What psslift lifts, and what it refuses with a located reason: types,
constraints, leaf sequences, the env tree and virtual sequences. The
reasons behind the rules, and rules that are designed but not built, are in the
[design document](https://github.com/psstools/psslift/blob/main/docs/design/psslift-design.md),
section 6.

Every example below is quoted from Bench A, the fixture bench in
`tests/fixtures/bench_a`, and from the PSS psslift writes for it; the test
suite checks that each quote is still exactly what the files hold.

## Types

Each `rand` field of a sequence lifts to a PSS field of the type below, or is
refused with the reason in the report (category `type`, reason starting
`§6.2`). A refused field is left out of the action, and its value stays with
SV `randomize`.

| SV type | PSS type | Note |
|---|---|---|
| `bit`, `bit [N-1:0]`, unsigned `byte`/`shortint`/`int`/`longint` | `bit`, `bit[N]` | |
| signed `bit [N-1:0]`, `byte`, `shortint`, `longint` | `int[N]` | |
| `int` | `int` | |
| `logic`, `reg`, `integer` | as the 2-state type | note: 4-state values are not modeled |
| enum (also one declared inside the class) | `enum` with every value written out | named by the SV type name |
| `string` (never `rand` in SV) | none | a public one is neither set from PSS nor read back; the report has a warning |
| `randc` of any of these | `rand` | warning: PSS has no cyclic randomization, so values may repeat |
| packed struct | `struct` of `rand` fields, each by these rules | |
| fixed-size array of the above, one dimension | `T name[N]` | PSS arrays have one dimension |
| width above 64 | lifts | note: pssc's C targets refuse it; not passed to SV (see Actions) |
| dynamic array, queue, associative array, class handle, `real`, `chandle`, `event`, virtual interface, union, unpacked struct | refused | |

The fields of `types_seq`, one per row:

```systemverilog
# tests/fixtures/bench_a/bench_a.sv
    rand bit            t_bit;
    rand bit [7:0]      t_bits;
    rand byte unsigned  t_ubyte;
    rand longint unsigned t_ulong;
    rand byte_t         t_alias;
    rand bit signed [11:0] t_sbits;
    rand byte           t_byte;
    rand shortint       t_short;
    rand longint        t_long;
    rand logic [3:0]    t_logic;
    rand reg            t_reg;
    rand integer        t_integer;
    rand int            t_int;
    rand op_e           t_enum;
    rand speed_e        t_cenum;
    rand pair_t         t_struct;
    rand bit [7:0]      t_fixed[4];
    rand op_e           t_enums[2];
    rand bit [99:0]     t_wide;
    rand bit [7:0]      t_dyn[];
    rand bit [7:0]      t_queue[$];
    rand bit [7:0]      t_assoc[int];
    rand bus_item       t_handle;
    rand bit [7:0]      t_dyn2[2][];
```

become these action fields; the last five are refused and absent:

```pss
# tests/golden/pss/bench_a_actions.pss
        rand bit      t_bit;
        rand bit[8]   t_bits;
        rand bit[8]   t_ubyte;
        rand bit[64]  t_ulong;
        rand bit[8]   t_alias;
        rand int[12]  t_sbits;
        rand int[8]   t_byte;
        rand int[16]  t_short;
        rand int[64]  t_long;
        rand bit[4]   t_logic;
        rand bit      t_reg;
        rand int      t_integer;
        rand int      t_int;
        rand op_e     t_enum;
        rand speed_e  t_cenum;
        rand pair_t   t_struct;
        rand bit[8]   t_fixed[4];
        rand op_e     t_enums[2];
        rand bit[100] t_wide;
```

Enums and structs are declared once, at file scope:

```pss
# tests/golden/pss/bench_a_actions.pss
enum op_e { READ = 0, WRITE = 1, IDLE = 2 }

enum speed_e { SLOW = 2, FAST = 5 }

struct pair_t {
    rand bit[4] lo;
    rand bit[4] hi;
}
```

## Constraints

Each item of an SV constraint block lifts to a PSS constraint in a block of
the same name, or stays **residual**: a comment with the SV text and its
location. The SV glue applies the whole SV block whatever happens, so a
residual item narrows what PSS can reason about, never what is legal.

| SV | PSS | Residual when |
|---|---|---|
| relational, equality, logical, `?:`, arithmetic, bitwise, shifts, bit and part selects, array elements, struct members, enum items | the same expression | an operand is a function call, a non-rand member that is neither a [setting](#actions) nor a constant, a field that did not lift or has `rand_mode(0)`, a hierarchical reference, `$`, a string; or the operator has no PSS form (`**`, `~^`, `>>>`, reductions, `->`/`<->` inside an expression) |
| an integral where PSS needs `bool` (`!x`, `x && y`, `x ? a : b`, a bare `x;`) | `x != 0` (`!x` as `x == 0`) | |
| operands of different width or sign | explicit cast to the common type | literals take no cast |
| `{a, b}` | the parts, cast to the full width, shifted and joined with `\|`: `{len, 2'b00}` with an 8-bit `len` is `(bit[10])len << 2` | wider than 64 bits; a replication `{2{a}}` |
| a `const` class member | its value | the constructor sets it, or its initial value is not a constant |
| `x inside {...}` | `x in [...]` | |
| `x dist {...}` | `dist x in [...]` | |
| `a -> b`, `if`/`else`, `foreach` over a fixed array | the same | any item inside is residual: then the whole item is |
| `unique {...}` | `unique {...}` | an item is a part select |
| `soft` | `soft` | `soft dist` |
| `solve a before b` | dropped, with a comment and a note | |
| a block with `disable soft`, or whose `constraint_mode` is called anywhere | | every item of the block |

Expressions, sets and distributions:

```systemverilog
# tests/fixtures/bench_a/bench_a.sv
    constraint c_cast { t_byte < t_int; }
    constraint c_in {
      t_bits inside {[1:16], 20, t_ubyte};
      t_enum inside {WRITE, READ};
      t_cenum == FAST;
    }
    constraint c_dist { t_long dist {0 := 1, [1:3] :/ 6, 4}; soft t_short == 5; }
```

```pss
# tests/golden/pss/bench_a_actions.pss
        constraint c_cast { (int)t_byte < t_int; }
        constraint c_in {
            t_bits in [1..16, 20, t_ubyte];
            t_enum in [op_e::WRITE, op_e::READ];
            t_cenum == speed_e::FAST;
        }
        constraint c_dist {
            dist t_long in [0 := 1, 1..3 :/ 6, 4];
            soft t_short == 5;
        }
```

Implication, `if`, `foreach`, `unique`, and a dropped `solve before`:

```systemverilog
# tests/fixtures/bench_a/bench_a.sv
    constraint c_impl {
      t_bit -> t_bits > 3;
      t_bits == 0 -> { t_ubyte < 2; t_long > 1; }
    }
    constraint c_if { if (t_enum == READ) t_int < 10; else { t_int > 20; } }
    constraint c_each {
      foreach (t_fixed[i]) t_fixed[i] < 100;
      unique {t_fixed[0], t_bits};
      solve t_bits before t_ubyte;
    }
```

```pss
# tests/golden/pss/bench_a_actions.pss
        constraint c_impl {
            t_bit != 0 -> t_bits > 3;
            t_bits == 0 -> {
                t_ubyte < 2;
                t_long > 1;
            }
        }
        constraint c_if {
            if (t_enum == op_e::READ) {
                t_int < 10;
            } else {
                t_int > 20;
            }
        }
```

A block with a `foreach` comes first in its action (pssc's parser loses
a `foreach` index in a block after one with a cast; block order means
nothing in PSS):

```pss
# tests/golden/pss/bench_a_actions.pss
        constraint c_each {
            foreach (t_fixed[i]) {
                t_fixed[i] < 100;
            }
            unique {t_fixed[0], t_bits};
            // dropped: solve t_bits before t_ubyte
        }
```

Residual items, one per reason:

```systemverilog
# tests/fixtures/bench_a/bench_a.sv
    constraint c_resid {
      t_short == lim();
      t_int == t_count;
      t_dyn.size() == 2;
      t_long inside {[t_count:5]};
      t_int dist {1 := t_count};
      foreach (t_dyn[i]) t_dyn[i] < 5;
      (t_bits ~^ t_ubyte) == 0;
      unique {t_bits[3:0], t_ubyte[3:0]};
      t_bit -> t_short == lim();
    }
    constraint c_soft { soft t_int > 0; }
    constraint c_nosoft { t_ubyte < 50; disable soft t_int; }
```

```pss
# tests/golden/pss/bench_a_actions.pss
        constraint c_resid {
            // residual (bench_a.sv:167): t_short == lim();
            // residual (bench_a.sv:168): t_int == t_count;
            // residual (bench_a.sv:169): t_dyn.size() == 2;
            // residual (bench_a.sv:170): t_long inside {[t_count:5]};
            // residual (bench_a.sv:171): t_int dist {1 := t_count};
            // residual (bench_a.sv:172): foreach (t_dyn[i]) t_dyn[i] < 5;
            // residual (bench_a.sv:173): (t_bits ~^ t_ubyte) == 0;
            // residual (bench_a.sv:174): unique {t_bits[3:0], t_ubyte[3:0]};
            // residual (bench_a.sv:175): t_bit -> t_short == lim();
        }
        constraint c_soft { soft t_int > 0; }
        constraint c_nosoft {
            // residual (bench_a.sv:178): t_ubyte < 50;
            // residual (bench_a.sv:178): disable soft t_int;
        }
```

## Actions

- **One action per sequence.** A sequence becomes an action named after the
  class with `_a` appended (`write_seq` gives `write_seq_a`). PSS chooses its
  rand fields, and its `body()` runs in SV, whatever it does: drive items,
  start other sequences, access registers, wait. Reactive sequences (ones
  that answer requests forever) get none and stay in the bench. A sequence
  that only starts others can become a PSS activity instead, as
  [an option](#virtual-sequences).
- **Inheritance mirrors SV.** Each user base class of a lifted sequence gets
  an action too, and the derived action extends it. A base that is never
  started itself, such as one with no `body()`, is `abstract`. An action declares only the fields and
  constraint blocks its base does not already have; a block of the same name
  overrides the base's, as in SV.
- **Left-out fields.** A rand field whose type did not lift, or that
  `rand_mode(0)` turns off, is not in the action; the constraints that use
  it are already residual. A field the derived class turns off but a lifted
  base declares stays in the base action.
- **Fields left to SV.** When a rand field has constraints and all of them are
  residual, PSS would choose any value of its type and SV would refuse most of
  them. So the field is not in the action, SV `randomize()` chooses it, and the
  report has a `type` warning. If PSS should choose it all the same, list it
  under `[pass]` in [`psslift.toml`](report.md#psslifttoml) and give it limits
  in your PSS. The same holds for the fields of an
  [object the sequence holds](#actions), listed under the object's class. A
  derived class that adds a constraint that lifts gets the field
  in its action.
- **Bodies that do not end.** A body that loops or waits on a field which the
  sequence itself never writes (`while (!stop_req)`, `wait (go)`) ends only when
  another thread sets that field, and so does the action. It lifts, with a
  `body` warning. Start such a sequence in the test and list it under `skip`, or
  run it from PSS only beside something that stops it.
- **UVM schedules the sequencer.** An action does not lock its sequencer, so
  PSS may run two actions on one sequencer in parallel. Their items are then
  ordered as for any two sequences: by the sequencer's arbitration, sequence
  priorities, and `lock()` or `grab()`.
- **Starting the sequence.** A concrete action calls
  `psslift_<class>(comp.component_h, ...)` with its lifted rand fields in declaration
  order, inherited ones first. The SV side creates the sequence, randomizes
  it with those values fixed, and starts it.
- **Outputs.** A public non-rand field the sequence writes and never reads first
  becomes a non-rand action field, read back after the run by
  `psslift_<class>_get_<field>()`. The call that ran the sequence returns an
  id for this, so parallel runs of one action each get their own results.

```systemverilog
# tests/fixtures/bench_a/bench_a.sv
  virtual class bus_base_seq extends uvm_sequence #(bus_item);
    rand bit [31:0] base_addr;
    rand int unsigned count;
    `uvm_declare_p_sequencer(bus_sequencer)
    function new(string name = "bus_base_seq"); super.new(name); endfunction
    constraint c_count { count inside {[1:8]}; }
  endclass
```

```pss
# tests/golden/pss/bench_a_actions.pss
    // from bus_base_seq: never started itself
    abstract action bus_base_seq_a {
        rand bit[32] base_addr;
        rand bit[32] count;
        constraint c_count { count in [1..8]; }
    }

    action read_seq_a {
        rand bit[32] addr;
        bit[32]      rdata;
        exec body {
            bit[64] psslift_seq = psslift_read_seq(comp.component_h, addr);
            rdata = psslift_read_seq_get_rdata(psslift_seq);
        }
    }
```

```pss
# tests/golden/pss/bench_a_actions.pss
    action write_seq_a : bus_base_seq_a {
        rand bit[32] wdata;
        exec body {
            psslift_write_seq(comp.component_h, base_addr, count, wdata);
        }
    }
```

What pssc can pass to SV shapes the calls:

- **Imports are at file scope**, not inside the component; pssc rejects an
  import there.
- **Parameters are scalars of at most 64 bits.** A fixed array passes one
  parameter per element (`t_fixed_0`, `t_fixed_1`, ...), a struct one per
  member (`t_struct_lo`). A wider field is not passed; the report lists it,
  and the SV side leaves it to `randomize`.
- **At most 16 arguments per call.** When the component handle and the
  parameters do not fit, the first ones go through
  `psslift_<class>_args<k>(...)` calls, and the last call starts the
  sequence. The first call returns an id that ties them together.

```pss
# tests/golden/pss/bench_a_actions.pss
import target function void psslift_types_seq(chandle component_h, bit[64] psslift_args, bit[4] t_struct_hi, bit[8] t_fixed_0, bit[8] t_fixed_1, bit[8] t_fixed_2, bit[8] t_fixed_3, op_e t_enums_0, op_e t_enums_1);
import target function bit[64] psslift_types_seq_args0(bit t_bit, bit[8] t_bits, bit[8] t_ubyte, bit[64] t_ulong, bit[8] t_alias, int[12] t_sbits, int[8] t_byte, int[16] t_short, int[64] t_long, bit[4] t_logic, bit t_reg, int t_integer, int t_int, op_e t_enum, speed_e t_cenum, bit[4] t_struct_lo);
```

```pss
# tests/golden/pss/bench_a_actions.pss
        exec body {
            bit[64] psslift_args = psslift_types_seq_args0(t_bit, t_bits, t_ubyte, t_ulong, t_alias, t_sbits, t_byte, t_short, t_long, t_logic, t_reg, t_integer, t_int, t_enum, t_cenum, t_struct.lo);
            psslift_types_seq(comp.component_h, psslift_args, t_struct.hi, t_fixed[0], t_fixed[1], t_fixed[2], t_fixed[3], t_enums[0], t_enums[1]);
        }
```

Here `t_wide` (100 bits) is in the action, so PSS constraints can use it,
but is not passed.

**Settings.** A public field that is not `rand`, and that the sequence only
reads (`int unsigned n_req = 1;`), becomes an input of the action:
`rand bit[32] n_req;` with `constraint default n_req == 1;`. It keeps the
SystemVerilog default unless you give it another one, in an action that
extends it or in one that runs it:

```pss
action three_reqs_a : hs_req_seq_a { constraint default n_req == 3; }
action run_five_a {
    hs_req_seq_a s;
    constraint default s.n_req == 5;
    activity { s; }
}
```

`with { n_req == 5; }` alone contradicts the default and does not solve; add
`constraint default disable s.n_req;` in the action around it first. Write
the value of an enum setting with its type, `gap_e::GAP_NONE`. The glue
assigns settings before `randomize()`, and constraints may read them:
`n inside {[1:num_ch]}` lifts to `n in [1..num_ch]`. A field with no initial value has the
default 0. A field that the sequence writes itself (in `new`, `body`, the
other UVM hooks or what they call) is its own state, not a setting. A public
field that is a handle (but see below), an array, a string, `static`, wider
than 64 bits, or whose default is not a known constant cannot be set from PSS,
and gets a `type` warning in the report.

**Objects a sequence holds.** Many sequences take their inputs in an object
that their user creates, randomizes and assigns (`dma_xfer xfer;`). When the
sequence only reads such a handle, the action has a `rand` struct of the same
name, with the object's `rand` fields, settings and constraints, and the glue
creates a new object for each run, with the contents PSS chose:

```pss
struct dma_xfer_s {
    rand bit[3]  ch;
    rand bit[5]  words;
    rand bit[32] num_ch;
    constraint default num_ch == 4;            // a setting of the object
    constraint c_ch { (bit[32])ch < num_ch; }
}
```

You constrain it as any other field, in an action that extends this one or in
one that runs it:

```pss
action ch2_a : dma_xfer_seq_a { constraint xfer.ch == 2; }
action two_ch_a : dma_xfer_seq_a { constraint default xfer.num_ch == 2; }
action ch1_two_ch_a {
    dma_xfer_seq_a x;
    constraint x.xfer.ch == 1;
    constraint default x.xfer.num_ch == 2;
    activity { x; }
}
```

As with settings, change a field that has a `constraint default` with another
`constraint default`: a plain constraint contradicts it and does not solve.

The class must be a concrete `uvm_object`, registered with the factory, with a
`rand` field that lifts, and not a component or a sequence. Any other handle
gets the `type` warning above, and so does a handle inside the object. An
[activity](#as-activities) does not have the struct, because it does not run
the body that reads the object. If the bench gives the sequence a particular
object, for example one that two sequences share, start that sequence from the
bench: from PSS, every run gets its own.

## Component tree

With `--env CLASS`, psslift reads the env's `build_phase` (and its
children's) and lifts the component tree into PSS components, so an action
sits in the agent it runs on and a test can steer it to one instance.
Without `--env`, every action goes into one component (`--comp`).

- **Which classes become components.** One component type `<class>_c` per
  UVM component class that is an agent, holds a sequencer, is reached by a
  virtual sequence's handle (below), or has children that do. Drivers, monitors and scoreboards are left out. The root is the
  `--env` class, `<env>_c`; each child is a field named after its member.
- **No sequencer resources.** psslift writes no PSS resource, pool or lock
  for a sequencer; [UVM schedules it](#actions). If a scenario must not run
  two actions at once, for example two transfers on one DMA channel, add a
  [resource of your own](#resources-of-your-own).
- **UVM components.** Every component extends pss-uvm-pkg's
  `uvm_component_c`, whose `component_h` is the handle of the UVM component
  named by `fullname`. The root's `exec init_down` sets the `fullname` of every
  descendant, relative to the env the model runs in (`--root-inst`, or
  `+psslift.root=` in the simulation), so a class instantiated twice gets two
  handles, and the glue finds each sequencer under its own. The root's
  `fullname` stays empty and its `component_h` null: it stands for that env.
- **Where an action goes.** A chain of lifted actions (a base and the
  actions extending it) goes into the component holding the sequencer its
  concrete sequences are bound to: through `p_sequencer`, the `start()`
  calls in the bench, the sequencer of the item type, or `psslift.toml`.
- **Sequences with a component handle.** A virtual sequence that runs on no
  sequencer and has a public handle to a component of the tree
  (`dma_env env;`), its own or a base's, goes into that component's type.
  The glue sets the handle to the component the action runs in, before
  `randomize()`, and starts the sequence on `null`. If it has several such
  handles, the one nearest the root is set and the others get a `sequencer`
  row.
- **Root fallback.** A chain that is unbound, bound to a sequencer outside
  the tree, or bound to sequencers or handles of more than one component goes into the
  root. Each such chain has a `sequencer` row in the [report](report.md).
  Only these root-placed classes use a `[sequencer]` entry of `psslift.toml`
  for their path; the others find their sequencer under their component.
- **Conditional children.** A child created only under a condition
  (`if (cfg.has_agent)`) is lifted as always present, with a
  `// created if <cond>` comment and an `elaboration` warning. Its `fullname`
  goes through `psslift_optional_s`, so the model is also created when the env
  left the child out; [only an action that runs on it
  fails](glue.md#one-task-per-lifted-sequence).

Bench A's env holds two agents of one class, so its component has two
instances of `bus_agent_c`:

```pss
# tests/golden/pss/bench_a_env.pss
component bench_a_env_c : uvm_component_c {
    bus_agent_c agent;
    bus_agent_c agent2;

    exec init_down {
        agent.fullname = "agent";
        agent2.fullname = "agent2";
    }
```

```pss
# tests/golden/pss/bench_a_env.pss
component bus_agent_c : uvm_component_c {
    action burst_write_seq_a : write_seq_a {
```

To run an action on one agent instance only, constrain its `comp` from an
action in the root. With Bench A's two agents, this runs `write_seq` on
`uvm_test_top.env.agent2`'s sequencer and never on `agent`'s
(`psslift.export=bench_a_env_c::to_agent2_a`):

```pss
extend component bench_a_env_c {
    action to_agent2_a {
        activity {
            do bus_agent_c::write_seq_a with { comp == this.comp.agent2; };
        }
    }
}
```

### Resources of your own

A bench often has something that only one sequence may use at a time, such as
a DMA channel. Declare it as a PSS resource, in a file of your own that you
add to the lifted model (the `pss` parameter of
[`flow.yaml`](glue.md#the-host-sequence-and-test)). This runs four of Bench B's
transfers at once, each on a channel that no other transfer is using:

```pss
extend component dma_env_c {
    resource dma_channel_r {}
    pool [4] dma_channel_r channels;       // the design has 4 channels
    bind channels *;

    // One transfer that holds a channel while it runs.
    action ch_xfer_a {
        lock dma_channel_r chan;
        dma_xfer_seq_a x;
        constraint (bit[32])x.xfer.ch == chan.instance_id;
        activity { x; }
    }
    action par4_a {
        activity { parallel { do ch_xfer_a; do ch_xfer_a; do ch_xfer_a; do ch_xfer_a; } }
    }
}
```

The `lock` gives every transfer that runs at the same time another
`instance_id`, and the constraint makes that the channel of the sequence. Use
`ch_xfer_a`, not `dma_xfer_seq_a`, in all your scenarios: the lifted action
does not know about the pool. A `parallel` with more transfers than channels
does not solve, and PSS reports it as unsatisfiable.

The pool covers only what you lock. If transfers can also meet in memory,
constrain their addresses too; Bench B's `dma_xfer` already gives each channel
its own part of memory. If a transfer ends by interrupt, the bench's interrupt
service must run beside the scenario ([setup and
cleanup](glue.md#setup-and-cleanup)).

## Virtual sequences

A virtual sequence lifts like any other: one action with its rand fields and
constraints, whose `body()` runs in SV and starts the other sequences there.
Bench A's `vseq_mix` runs on the virtual sequencer `vseqr`, so its action is
in the env component:

```pss
# tests/golden/pss/bench_a_env.pss
    action vseq_mix_a {
        rand bit[32] n;
        rand bit     both;
        constraint c_n { n in [1..3]; }
        exec body {
            psslift_vseq_mix(comp.component_h, n, both);
        }
    }
```

To run it, export it by its SV name, `--export bench_a_tb::vseq_mix`; psslift
turns that into `bench_a_env_c::vseq_mix_a`.

PSS does not know what such a body uses, for example which DMA channels.
Running the action in parallel with others may conflict, and the
[report](report.md) has an `info` row that says so for each sequence that
starts others. For transfers in parallel from PSS, run the sequence that does
one transfer several times, each with [a channel of its
own](#resources-of-your-own).

### As activities

With `--activities`, or `activities = true` in `psslift.toml`, a sequence
whose body only starts other lifted sequences, under control statements PSS
has, becomes a compound action: no `exec body`, no glue task, and its body is
an `activity`. PSS then chooses the fields of every sequence it starts.
Translation is whole-body or none: the first statement outside the table below
is reported (a `body` warning) and the sequence keeps the default form, one
action that runs its SV `body()`.

| SV in `body()` | PSS activity | when |
|---|---|---|
| `seq.start(seqr)`, `` `uvm_do(seq, seqr, ...) `` | `do <comp>::seq_a with { comp == this.comp.<agent>; };` | the started class is lifted; the sequence object is made where it is declared, not by a statement of its own (below); `seqr` is a `p_sequencer` handle psslift follows to an agent's sequencer through the env's `connect_phase`, or the sequence's own sequencer (no `comp` constraint) |
| inline `with { ... }` on a start | more terms in the traversal's `with` | each term lifts as a constraint does |
| statements in order | the activity's statements, in order | |
| `fork ... join` | `parallel { }`, one branch per arm | `join_any` and `join_none` are refused |
| `repeat (c)` | `repeat (c)` | `c` a constant or a rand field |
| `for (int i = 0; i < N; i++)` | `repeat (i : N)` | `N` a constant |
| `foreach (arr[i])` | `foreach` | one dimension |
| `if (cond) ... else ...` | `if (cond) ... else ...` | `cond` lifts as a constraint does |
| `case (x)` | `match (x) { [v]: ... }` | |
| `randcase` | `select { [w]: ... }` | every weight a constant |
| an item (`start_item`, `` `uvm_do `` of an item) | refused | |
| `#delay`, `wait`, `@event`, `raise_objection`, a task call, `config_db`, anything else | refused | |
| `forever` | the sequence is reactive, never an action | |

Creating a sequence in a separate statement counts as "anything else", and so
does a call of its `randomize()`:

```systemverilog
write_seq ws = write_seq::type_id::create("ws");  // lifts: part of the declaration
ws.start(p_sequencer.seqr1);

write_seq ws;
ws = write_seq::type_id::create("ws");            // refused
ws.start(p_sequencer.seqr1);
```

With `` `uvm_do `` there is nothing to create. Do not use `` `uvm_create ``
followed by `start()` with this option: psslift takes the macro for a start
too, and the activity runs the sequence twice.

A body that starts no sequence has the default form, with or without the
option.

In `vseq_mix`, the env sets the virtual sequencer's handles `seqr1` and
`seqr2` to `agent.seqr` and `agent2.seqr`:

```systemverilog
# tests/fixtures/bench_a/bench_a_tb.sv
    virtual task body();
      write_seq ws;
      read_seq  rs;
      repeat (n) begin
        fork
          `uvm_do(ws, p_sequencer.seqr1, -1, { count == 1; })
          `uvm_do(rs, p_sequencer.seqr2)
        join
      end
      if (both)
        `uvm_do(ws, p_sequencer.seqr2)
      randcase
        3: `uvm_do(ws, p_sequencer.seqr1)
        1: `uvm_do(rs, p_sequencer.seqr1)
      endcase
    endtask
```

With the option on, its starts are steered to the two agents:

```pss
# tests/golden/pss/bench_a_env_activities.pss
    action vseq_mix_a {
        rand bit[32] n;
        rand bit     both;
        constraint c_n { n in [1..3]; }
        activity {
            repeat (n) {
                parallel {
                    do bus_agent_c::write_seq_a with {
                        comp == this.comp.agent;
                        count == 1;
                    };
                    do bus_agent_c::read_seq_a with { comp == this.comp.agent2; };
                }
            }
            if (both != 0) {
                do bus_agent_c::write_seq_a with { comp == this.comp.agent2; };
            }
            select {
                [3]: do bus_agent_c::write_seq_a with { comp == this.comp.agent; };
                [1]: do bus_agent_c::read_seq_a with { comp == this.comp.agent; };
            }
        }
    }
```

### Split the sequence

`vseq_fallback` waits between its two starts, and `#10` is not in the
table, so even with `--activities` it stays one action and PSS sees none of
its starts:

```systemverilog
# tests/fixtures/bench_a/bench_a_tb.sv
    virtual task body();
      write_seq ws;
      `uvm_do(ws, p_sequencer.seqr1)
      #10;
      `uvm_do(ws, p_sequencer.seqr2)
    endtask
```

To lift its starts as an activity, move the refused statement into a
sequence of its own, a leaf, and start that one in its place:

```systemverilog
class delay_seq extends uvm_sequence;
  `uvm_object_utils(delay_seq)
  function new(string name = "delay_seq"); super.new(name); endfunction
  virtual task body(); #10; endtask
endclass

// in vseq_fallback's body()
`uvm_do(ws, p_sequencer.seqr1)
`uvm_do(ds, p_sequencer.seqr1)  // delay_seq ds;
`uvm_do(ws, p_sequencer.seqr2)
```

The body is now three starts, an activity of three traversals; `delay_seq`
is a leaf action whose `exec body` runs the `#10` in SV.
psslift does not yet use the starts inside a virtual sequence to find the
new leaf's sequencer, so `delay_seq` goes into the root component with a
`sequencer` row; answer it in `psslift.toml`, or give `delay_seq` a
`` `uvm_declare_p_sequencer `` of the sequencer it runs on.

# The lift report

Every lift writes three files beside its outputs:

- `lift-report.json`: for tools and CI. Its shape is
  `docs/schemas/lift-report.schema.json` (`"format": "psslift-lift-report"`,
  `"version": 1`).
- `lift-report.md`: the same, for people.
- `psslift.toml.suggested`: the `psslift.toml` lines that would answer the
  report's rows, each commented with the row it answers.

## What refusals look like

The dpram example, `examples/dpram`, lifts with no errors or
warnings. Bench A, the test bench in `tests/fixtures/bench_a`, is built to have
parts that do not lift, and the examples on this page come from it:

```bash
B=tests/fixtures/bench_a
psslift uvm $B/bench_a.sv $B/bench_a_tb.sv \
    --env bench_a_env --top bench_a_top \
    --export bus_agent_c::write_seq_a \
    --test-base bench_a_tb::bench_a_base_test --test-import bench_a_tb \
    -o out
```

```text
psslift uvm: 7 actions, 17 errors, 13 warnings; see out/lift-report.md
```

Each error and warning is a row of the report, with its source line. Errors in the
report do not stop the lift: the command exits 0 and writes the model for
what did lift. With `--strict` it exits 1 when a `constraint` or `body`
row needs an answer.

## What is in it

The header states what psslift cannot see in the source: which factory
override is in force at run time, and the values a test puts in
`config_db`. A `§` number in a reason names a section of the
[design document](https://github.com/psstools/psslift/blob/main/docs/design/psslift-design.md).

**Classes.** One entry per sequence class: its body kind (`leaf`, one action
that runs the body in SV; `compositional`, an activity, only with
`--activities`; `reactive`; `abstract`), its status and its action:

| status | means |
|---|---|
| `lifted` | a concrete action the PSS model can run |
| `base` | an abstract action, there only so lifted actions can extend it |
| `not-lifted` | left in the bench; a `body` row says why |
| `skipped` | `skip` in `psslift.toml` |

Each class lists the constraint blocks it declares, each `lifted`,
`partial` (some items residual), `residual` (none lifted) or
`residual-config` (`residual` in `psslift.toml`).

**Rows.** One per thing psslift could not read, lift or pass, with its SV
location (relative to the bench root; for code from a macro, where the
macro was invoked), a category, a severity, a one-line reason naming the
rule, and, where a `psslift.toml` line answers it, that line as `fix`. The
severity is `error` (not lifted), `warning` (lifted, with a difference to know
about) or `info` (lifted as intended; nothing to fix):

| category | for example | fix |
|---|---|---|
| `elaboration` | a missing file or a slang error; a filelist option that was ignored; with `--env`, a child created only under a condition (lifted as always present), in a loop, or under a name psslift cannot read | |
| `type` | a dynamic-array field (refused); a `randc` field (lifted as `rand`), a 4-state field, a field wider than 64 bits, a `protected` or `local` rand field (SV chooses it), a rand field with only residual constraints (SV chooses it), a public non-rand field that PSS cannot set (most handles, a string, an array, no constant default), a rand field that `post_randomize` writes, a `rand_mode(0)` field a derived action inherits as rand (warnings); an object that the glue creates for a sequence's handle (`info`) | `pass`, for the field with only residual constraints |
| `constraint` | a constraint item kept residual: SV `randomize` still enforces it, the PSS model does not see it | `residual` |
| `body` | a reactive sequence left in the bench (`skip`); a sequence that starts other sequences, lifted as one action (`info`); one that loops or waits until another thread sets a field (a warning: the action does not end by itself); with `--activities`, one that also does something outside the [activities table](rules.md#as-activities), such as a `#10`, so it stays one action (a warning: split the sequence to lift its starts) | `skip` |
| `sequencer` | with `--env`, a sequence with no `p_sequencer`, `start()` call sequencer of its item type or component handle in the tree; a chain whose sequences run on sequencers of more than one component (placed in the root) | `sequencer` |
| `override` | with `--env`, a factory override that changes a component's kind, or a sequence's rand fields (lifted actions keep the original's), or whose types are not read from the text | |
| `reg` | not used yet: register models are not lifted | |

Bench A's `vseq_fallback` starts other sequences, so it gets this row:

```
tests/fixtures/bench_a/bench_a_tb.sv:106:9  info  body  bench_a_tb::vseq_fallback
§6.6: starts other sequences: lifted as one action. PSS does not know what else its body uses (such as DMA channels), so running it in parallel with other actions may conflict
```

Before you run such an action in parallel with others in a PSS scenario, check
what its body uses. With `--activities`, `vseq_fallback` also gets a warning,
because it waits between its two starts:

```
tests/fixtures/bench_a/bench_a_tb.sv:113:7  warning  body  bench_a_tb::vseq_fallback
§6.6: a delay (Delay) among sequence starts: lifted as a leaf; split the sequence to lift its starts as an activity
```

`--export` takes an action by either name: `bench_a_env_c::vseq_mix_a`, or
the SV class `bench_a_tb::vseq_mix`, which psslift maps to its component and
action.

`psslift uvm --strict` exits non-zero when a `constraint` or `body` row
is an error or has a `fix`; a warning with nothing to act on (a dropped
`solve before`) does not fail it.

## psslift.toml

`psslift.toml` holds your answers where psslift's inference falls short.
Classes are named as the report names them (`pkg::name`):

```toml
# sequences to leave in the bench
skip = ["bench_a::responder_seq"]
# sequences to lift as leaf actions although their body looks reactive
force-lift = ["bench_a::poll_seq"]
# lift sequences that only start others to PSS activities (default: false)
activities = true

[residual]   # constraint blocks to keep whole in SV, not lifted
"bench_a::types_seq" = ["c_resid"]

[pass]       # rand fields PSS chooses although it sees none of their constraints
"bench_a::types_seq" = ["t_int"]

[rename]     # action names
"bench_a::write_seq" = "wr_a"

[sequencer]  # the sequencer a sequence runs on, as a UVM path
"bench_a::write_seq" = "uvm_test_top.env.agent.sqr"
```

A block under `[residual]` is hidden from PSS as a whole. If it held the only
constraint of a field that PSS could see, SV chooses that field from then on, and
the report says so. `[residual]` and `[pass]` also take the class of an
[object that a sequence holds](rules.md#actions), such as
`"bench_b_seq_pkg::dma_xfer"`; its rows name that class, not the sequence's.

The suggested file has a `[sequencer]` table for each unbound sequence,
with `"<sequencer path>"` for you to fill in. With `--env`, a `[sequencer]`
entry only matters for a class placed in the root component (see
[Component tree](rules.md#component-tree)); the others find their
sequencer under their component's instance path.

A row answered by `psslift.toml` leaves the report. To clear a report,
copy the lines you agree with from `psslift.toml.suggested`.

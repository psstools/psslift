# Example: a dual-port RAM

A small UVM bench for a dual-port RAM, lifted to PSS by psslift. The
bench checks itself: a scoreboard compares every read with a model of the
memory, so a lifted run passes only if the stimulus PSS chose is legal and
the bench's own checks still hold.

This walkthrough runs the bench natively, lifts it, runs a lifted action,
and then runs a new scenario written in PSS against the lifted actions.
Every step is a `dfm run` from this directory; the tests in
`tests/sim/test_dpram_readme.py` run the `dfm run` lines of this page as
written.

## The bench

| File | What it is |
|---|---|
| `rtl/dpram.sv` | the RAM: 256 words of 32 bits, ports A and B on one clock, byte enables, read-first |
| `tb/dpram_if.sv` | one port's interface |
| `tb/dpram_tb_pkg.sv` | item, driver, monitor, agent (one per port), scoreboard, sequences, virtual sequencer, virtual sequences, tests |
| `tb/dpram_tb_top.sv` | the top: RAM, two interfaces, config_db handles |
| `dpram.f` | the filelist; psslift reads it (`-f dpram.f`) |
| `flow.yaml` | the `dfm` tasks this page runs |
| `scenario.pss` | a scenario the UVM bench does not have, in PSS |

The sequences psslift lifts:

- `write_seq`, `read_seq`: one access, with constraints on the address
  (word-aligned, in range) and byte enables (not zero);
- `burst_write_seq`: a burst of `len` words from `base`;
- `rand_rw_seq`: a random read or write;
- `vseq_fill_check`: a virtual sequence that writes four words on port A
  and reads them back on port B;
- `vseq_port_mix`: a virtual sequence that runs both ports at once (`fork`),
  `n` times, each round ending in a burst on A or a read on B (`randcase`).

## Before you start

From a checkout set up with `ivpm update -a`, put the repo's Python and
Verilator on `PATH`. Verilator's constrained randomize runs `bitwuzla`,
which is in `packages/verilator/bin`:

```bash
cd examples/dpram
export PATH=$PWD/../../packages/python/bin:$PWD/../../packages/verilator/bin:$PATH
```

`dfm` puts everything it builds under `rundir/` here (git-ignored).

## 1. Run the bench natively

```bash
dfm run native
```

This builds the bench with UVM and runs `dpram_smoke_test`. `dfm` exits 0
even when the test ends in `UVM_FATAL`, so read the verdict in
`rundir/dpram.native/sim.log`: the scoreboard's line ends in
`0 mismatches`, and the report says `UVM_ERROR :    0`.

To run a virtual sequence instead:

```bash
dfm run -D test=dpram_vseq_test -D vseq=vseq_port_mix -D seed=4 native
```

## 2. Lift the bench

```bash
dfm run lift
```

This runs `psslift uvm -f dpram.f` and writes its output to
`rundir/dpram.lift/`: the PSS model `dpram_env_c_lift.pss`, the SV glue,
a `flow.yaml` that builds and runs the lifted model, and `lift-report.md`.
The report lists 6 sequence classes, all lifted, with 0 errors and 0
warnings: no row needs an answer in a `psslift.toml`. Its two `info` rows say
that the virtual sequences start other sequences, which PSS does not see.
Each class becomes one action, whose body runs in SV: `write_seq` becomes
`dpram_agent_c::write_seq_a`, `vseq_fill_check` becomes
`dpram_env_c::vseq_fill_check_a`. To lift the virtual sequences to PSS
activities instead, see
[virtual sequences](../../docs/rules.md#as-activities).

`dfm` does not rerun `lift` when only psslift changes. After updating
psslift, run `rm -rf rundir/dpram.lift` first.

## 3. Run a lifted action

```bash
dfm run -D export=dpram_env_c::vseq_fill_check_a -D count=5 lifted
```

This runs the flow the lift generated: pssc compiles the PSS model, the
bench is built with the glue, and the PSS VM runs the action 5 times,
choosing its random fields with the solver and starting the sequences in
the real bench. The task fails unless the run's log,
`rundir/dpram.lift/rundir/dpram_env_c_lift.run/sim.log`, reports no
`UVM_ERROR` or `UVM_FATAL`; the scoreboard's line there gives the reads and
writes it checked. `export` takes any action in `lift-report.md`, and
`pss_seed` sets the seed of the PSS VM and of the lifted simulation
(`-D pss_seed=3`).

## 4. Write a new scenario in PSS

`scenario.pss` extends the lifted component with an action the UVM bench
does not have: port A bursts a region, then port B reads it back while
port A bursts elsewhere, in parallel:

```pss
# examples/dpram/scenario.pss
            parallel {
                repeat (i : 4) {
                    do dpram_agent_c::read_seq_a with {
                        comp == this.comp.port_b;
                        (bit[32])raddr == (bit[32])this.base + 4 * i;
                    };
                }
                do dpram_agent_c::burst_write_seq_a with {
                    comp == this.comp.port_a;
                    (bit[32])base >= 512;  // away from the region port B reads
                };
            }
```

`comp == this.comp.port_b` steers a sequence to port B's agent. Run it:

```bash
dfm run scenario
```

It compiles `scenario.pss` with the lifted model, runs
`dpram_env_c::xport_burst_a`, and checks the same `sim.log` as `lifted`.
The bench's scoreboard is unchanged: it checks every read port B makes.

See [the quickstart](../../docs/quickstart.md) for psslift's commands and
[the glue](../../docs/glue.md) for how the lifted model drives the bench.

# Benches driven by virtual sequences

In many benches a test does not start item sequences. It starts virtual
sequences on no sequencer; they reach the bench through an `env` handle,
program the design through the register model, and take their inputs from a
descriptor object:

```systemverilog
class dma_xfer_seq extends dma_vseq_base;   // has: dma_env env;
  dma_xfer xfer;                            // rand fields and constraints
  task body(); /* program, wait for the interrupt or poll, check */ endtask
endclass
```

This page lifts such a bench and runs scenarios on it. It uses Bench B, a small
DMA bench in `tests/fixtures/bench_b`; the OpenCores wb_dma bench works the
same way.

## What lifts

| In the bench | In PSS | |
|---|---|---|
| a sequence with an `env` handle | an action in the env's component; the glue sets the handle | [component tree](rules.md#component-tree) |
| the descriptor it holds | a `rand` struct with the object's fields, constraints and settings | [actions](rules.md#actions) |
| a plain field with a default, such as `poll_clks` | an input with a `constraint default` | [actions](rules.md#actions) |
| `body()`: register accesses, clock and event waits, checks | stays in SystemVerilog; the action runs it | [virtual sequences](rules.md#virtual-sequences) |
| a sequence that forks others, their number known at run time | one action; SystemVerilog still chooses what PSS cannot see | [virtual sequences](rules.md#virtual-sequences) |
| an interrupt service that loops until stopped | nothing useful to run from PSS: the generated test starts and stops it | [setup and cleanup](glue.md#setup-and-cleanup) |
| a constraint PSS cannot express | stays in SystemVerilog, with a row in the report | [report](report.md) |

## Lift it

At the top of the psslift checkout:

```bash
cd tests/fixtures/bench_b
psslift uvm bench_b_ral.sv bench_b_env.sv bench_b_seq.sv bench_b_tb.sv \
    --env bench_b_env_pkg::dma_env --root-inst uvm_test_top.env --top bench_b_top \
    --test-base bench_b_tb::bench_b_base_test --test-import bench_b_tb \
    --test-before 'start_isr()' --test-after 'stop_isr()' \
    -o /tmp/lift-b
```

- `--test-base` keeps the bench's own test, which builds and configures the
  env. The generated test replaces only its `run_phase`.
- `--test-before` and `--test-after` do what that `run_phase` did around its
  sequences: wait for reset, start and stop the interrupt service. Without the
  service, a transfer that ends by interrupt waits forever.
- Older RTL may need a simulator option, passed with
  [`--build-arg`](glue.md#build-options). wb_dma needs
  `--build-arg=--no-assert-case` with Verilator.

Read the [report](report.md) before you write scenarios: it lists the
constraints and fields that PSS does not see. Bench B's has 5 errors, all of
them such parts: the array of channels in `dma_par_vseq` and its constraints,
and a constraint that the bench turns on and off. The rest lifts, and those
parts still hold in SystemVerilog.

## Write scenarios

Put them in a file of your own, here `/tmp/dma.pss`:

```pss
extend component dma_env_c {
    // the contents of the descriptor, set where the sequence is run
    action short_ch2_a {
        dma_xfer_seq_a x;
        constraint x.xfer.ch == 2;
        constraint x.xfer.words in [1..4];
        activity { x; }
    }

    // transfers at once, each on a channel of its own
    resource dma_channel_r {}
    pool [4] dma_channel_r channels;
    bind channels *;
    action ch_xfer_a {
        lock dma_channel_r chan;
        dma_xfer_seq_a x;
        constraint (bit[32])x.xfer.ch == chan.instance_id;
        activity { x; }
    }
    action par3_a {
        activity { repeat (5) { parallel { do ch_xfer_a; do ch_xfer_a; do ch_xfer_a; } } }
    }
}
```

[Resources of your own](rules.md#resources-of-your-own) explains the pool.

## Run them

```bash
cd /tmp/lift-b
dfm run -D pss=/tmp/dma.pss -D export=dma_env_c::short_ch2_a -D count=5 run
dfm run -D pss=/tmp/dma.pss -D export=dma_env_c::par3_a -D seed=2 run
```

The bench's scoreboard and checks run as in its own tests. Read
`rundir/dma_env_c_lift.run/sim.log`, not only dfm's exit code, and look for
proof that the scoreboard saw the transfers; Bench B prints `15 transfers
checked` for the second run. An edit of `dma.pss` takes effect on the next run.

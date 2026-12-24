# Examples

Each example is a directory under `examples/` with its own bench, a
`flow.yaml` whose `dfm run` tasks do every step, and a README that walks
through them. A test runs each README's `dfm run` lines as written.

| example | what it shows | steps | time |
|---|---|---|---|
| `examples/dpram` | a dual-port RAM bench with two agents, virtual sequences and a scoreboard; lifted with 0 errors; a new cross-port scenario written in PSS | `dfm run native`, `lift`, `lifted`, `scenario` | lift: a few seconds; first native and first lifted run: one to two minutes each (build); reruns: a few seconds |

To run an example, put `packages/python/bin` and `packages/verilator/bin`
on `PATH` (see the [quickstart](quickstart.md)), `cd` into its directory
and follow its `README.md`.

Bench A, under `tests/fixtures/bench_a`, is the test bench psslift's own
tests use. It is built to have parts that do not lift; the
[lift report](report.md) page uses it to show what refusals look like.

Bench B, under `tests/fixtures/bench_b`, is a small DMA bench whose virtual
sequences reach it through an `env` handle and hold a transfer descriptor.
`tests/sim/test_bench_b_vlt.py` has the command that lifts it and PSS
scenarios for it: descriptor contents, transfers in parallel on their own
channels, and transfers that end by interrupt.

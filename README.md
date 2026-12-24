# psslift

psslift reads a UVM testbench and writes a PSS model of it: sequences become
actions, the env becomes the component tree, and generated SV glue lets the
lifted PSS model drive the bench's own sequencers. The output compiles with
[pssc](https://github.com/psstools/pssc).

**Documentation: <https://psstools.github.io/psslift/>**

Status: early. `psslift uvm` lifts a bench's sequences and env and runs the
result on the bench; register models are not lifted yet. The plan and its
status are in
[docs/plan/psslift-impl-plan.md](docs/plan/psslift-impl-plan.md); the design is
[docs/design/psslift-design.md](docs/design/psslift-design.md).

## Install (development)

```bash
ivpm update -a      # venv in packages/python; pssc checked out in packages/pssc
direnv allow        # or: export PYTHONPATH=src
pytest -m "not sim"
make -C docs html
```

## Usage

The [dual-port RAM example](examples/dpram/README.md) walks through a lift
and a lifted run; [docs/quickstart.md](docs/quickstart.md) shows the same
with the `psslift` command, and [docs/examples.md](docs/examples.md) lists
every example. For a bench whose tests start virtual sequences through an `env`
handle, see
[docs/virtual-sequence-benches.md](docs/virtual-sequence-benches.md).

```bash
psslift uvm -f bench.f --uvm packages/uvm/src --env my_env -o lifted
```

Licensed under Apache-2.0; see [LICENSE](LICENSE) and [NOTICE](NOTICE).

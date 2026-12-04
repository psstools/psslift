"""Plan §12 X1.6: the dual-port RAM example's README is what is tested.
Every ``dfm run`` line of examples/dpram/README.md's bash blocks runs, in
the README's order, in a copy of the example (so its rundir stays under
``tmp_path``), and each step's verdict is read where the README says to
read it: dfm exits 0 even when a simulation ends in UVM_FATAL."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples" / "dpram"
BIN = Path(sys.executable).parent
VLT = ROOT / "packages" / "verilator" / "bin"

pytestmark = pytest.mark.sim

_FENCE = re.compile(r"^```bash\n(.*?)^```$", re.MULTILINE | re.DOTALL)


def _commands():
    """The README's ``dfm run`` lines, in order."""
    text = (EXAMPLE / "README.md").read_text()
    return [line.split() for block in _FENCE.findall(text)
            for line in block.replace("\\\n", " ").splitlines()
            if line.startswith("dfm run")]


def test_the_readme_shows_every_task():
    tasks = [cmd[-1] for cmd in _commands()]
    assert tasks == ["native", "native", "lift", "lifted", "scenario"], tasks


def _passed(log: str):
    assert "UVM_ERROR :    0" in log and "UVM_FATAL :    0" in log, log[-2000:]
    assert "RNDFLD" not in log
    assert re.search(r"\d+ writes, \d+ reads checked, 0 mismatches", log), log[-2000:]


def test_the_readme_commands_pass(tmp_path):
    path = os.pathsep.join([str(BIN), str(VLT), os.environ.get("PATH", "")])
    if shutil.which("verilator", path=path) is None:
        pytest.skip("no verilator")
    if shutil.which("bitwuzla", path=path) is None:
        pytest.skip("no bitwuzla: Verilator's constrained randomize needs it")
    # flow.yaml finds psslift at <srcdir>/../../src
    ex = tmp_path / "examples" / "dpram"
    shutil.copytree(EXAMPLE, ex, ignore=shutil.ignore_patterns("rundir"))
    (tmp_path / "src").symlink_to(ROOT / "src")
    env = dict(os.environ, PATH=path)
    env.pop("PYTHONPATH", None)
    rundir = ex / "rundir"
    lifted_log = rundir / "dpram.lift" / "rundir" / "dpram_env_c_lift.run" / "sim.log"
    for cmd in _commands():
        with open(tmp_path / "dfm.log", "a") as f:
            f.write(f"$ {' '.join(cmd)}\n")
            f.flush()
            dfm = subprocess.run([str(BIN / "dfm"), *cmd[1:]], cwd=ex, env=env,
                                 stdout=f, stderr=subprocess.STDOUT, timeout=900)
        assert dfm.returncode == 0, f"{cmd} failed; see {tmp_path / 'dfm.log'}"
        task = cmd[-1]
        if task == "native":
            _passed((rundir / "dpram.native" / "sim.log").read_text())
        elif task == "lift":
            log = (rundir / "dpram.lift" / "dpram.lift.log").read_text()
            assert "6 actions, 0 errors, 0 warnings" in log, log
            assert (rundir / "dpram.lift" / "lift-report.md").is_file()
        else:
            _passed(lifted_log.read_text())

"""Plan §12 X1.4: every lifted action of the dual-port RAM example
(examples/dpram) runs under Verilator through the flow.yaml ``psslift uvm``
writes, and the bench's own scoreboard (dpram_tb_pkg.sv ``dpram_sb``)
checks what it does: no mismatches, no failed randomize, and the reads and
writes the action should make. The example is lifted once from its
filelist, as ``dfm run lift`` does; logs stay under ``tmp_path``.
X1.5: scenario.pss, compiled with the lifted model, passes too."""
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
COUNT = 3

# export -> check of (writes, reads) the scoreboard saw for COUNT runs
EXPORTS = {
    "dpram_agent_c::write_seq_a": lambda w, r: (w, r) == (COUNT, 0),
    "dpram_agent_c::read_seq_a": lambda w, r: (w, r) == (0, COUNT),
    "dpram_agent_c::burst_write_seq_a":
        lambda w, r: COUNT <= w <= 8 * COUNT and r == 0,
    "dpram_agent_c::rand_rw_seq_a": lambda w, r: w + r == COUNT,
    "dpram_env_c::vseq_fill_check_a":
        lambda w, r: (w, r) == (4 * COUNT, 4 * COUNT),
    "dpram_env_c::vseq_port_mix_a": lambda w, r: w + r >= 3 * COUNT,
}


def _path():
    return os.pathsep.join([str(BIN), str(VLT), os.environ.get("PATH", "")])


@pytest.fixture(scope="module")
def lifted(tmp_path_factory):
    """(out dir, env) of the example lifted from dpram.f."""
    if shutil.which("verilator", path=_path()) is None:
        pytest.skip("no verilator")
    if shutil.which("bitwuzla", path=_path()) is None:
        pytest.skip("no bitwuzla: Verilator's constrained randomize needs it")
    out = tmp_path_factory.mktemp("dpram_vlt")
    env = dict(os.environ, PATH=_path(), PYTHONPATH=str(ROOT / "src"))
    lift = subprocess.run(
        [sys.executable, "-m", "psslift", "uvm", "-f", "dpram.f",
         "--env", "dpram_env", "--top", "dpram_tb_top",
         "--test-base", "dpram_tb_pkg::dpram_base_test",
         "--test-import", "dpram_tb_pkg", "-o", str(out)],
        cwd=EXAMPLE, env=env, capture_output=True, text=True)
    (out / "lift.log").write_text(lift.stdout + lift.stderr)
    assert lift.returncode == 0, lift.stderr
    return out, env


def _run(out, env, export, pss=""):
    """Run *export* COUNT times through the generated flow, with the PSS
    files *pss* added to the lifted model (dfm reads an empty ``-D pss=``
    as ``None``, so it is left out then); the sim log. Each export is a new
    parameter value, so dfm reruns the run task."""
    with open(out / "dfm.log", "a") as f:
        dfm = subprocess.run(
            [str(BIN / "dfm"), "run", "-D", f"export={export}",
             "-D", f"count={COUNT}", "-D", "seed=2",
             *(["-D", f"pss={pss}"] if pss else []), "run"],
            cwd=out, env=env, stdout=f, stderr=subprocess.STDOUT, timeout=900)
    assert dfm.returncode == 0, f"dfm failed; see {out / 'dfm.log'}"
    return (out / "rundir" / "dpram_env_c_lift.run" / "sim.log").read_text()


def test_lift_is_clean(lifted):
    log = (lifted[0] / "lift.log").read_text()
    assert "6 actions" in log and "0 errors, 0 warnings" in log, log


def _scoreboard(log):
    """(writes, reads) of a passing run's scoreboard report."""
    assert "UVM_ERROR :    0" in log and "UVM_FATAL :    0" in log, log[-2000:]
    assert "RNDFLD" not in log
    sb = re.search(r"(\d+) writes, (\d+) reads checked, (\d+) mismatches", log)
    assert sb, log[-2000:]
    w, r, bad = map(int, sb.groups())
    assert bad == 0
    return w, r


@pytest.mark.parametrize("export", list(EXPORTS))
def test_passes_scoreboard(lifted, export):
    w, r = _scoreboard(_run(*lifted, export))
    assert EXPORTS[export](w, r), f"{export}: {w} writes, {r} reads"


def test_scenario_passes_scoreboard(lifted):
    """scenario.pss: a 4-word burst on port A, then port B reads it back
    while port A bursts 1-8 more words elsewhere."""
    w, r = _scoreboard(_run(*lifted, "dpram_env_c::xport_burst_a",
                            str(EXAMPLE / "scenario.pss")))
    assert r == 4 * COUNT and 5 * COUNT <= w <= 12 * COUNT, (w, r)


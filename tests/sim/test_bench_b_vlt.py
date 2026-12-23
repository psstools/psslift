"""Plan Q3 (docs/plan/pss-uvm-pkg-plan.md): Bench B, a bench in the style of
§3 there, under Verilator. ``test_native``: the bench runs its own sequences
without psslift, and its scoreboard passes them. Logs stay under
``tmp_path``."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BENCH = ROOT / "tests" / "fixtures" / "bench_b"
BIN = Path(sys.executable).parent
VLT = ROOT / "packages" / "verilator" / "bin"

pytestmark = pytest.mark.sim
COUNT = 10


def _path():
    return os.pathsep.join([str(BIN), str(VLT), os.environ.get("PATH", "")])


def test_native(tmp_path):
    if shutil.which("verilator", path=_path()) is None:
        pytest.skip("no verilator")
    out = tmp_path / "bench_b"
    shutil.copytree(BENCH, out, ignore=shutil.ignore_patterns("rundir"))
    with open(tmp_path / "dfm.log", "w") as f:
        dfm = subprocess.run(
            [str(BIN / "dfm"), "run", "-D", f"count={COUNT}", "native"],
            cwd=out, env=dict(os.environ, PATH=_path()), stdout=f,
            stderr=subprocess.STDOUT, timeout=900)
    assert dfm.returncode == 0, f"dfm failed; see {tmp_path / 'dfm.log'}"
    log = (out / "rundir" / "bench_b.native" / "sim.log").read_text()
    assert "UVM_ERROR :    0" in log and "UVM_FATAL :    0" in log
    done, peak = map(int, re.search(
        r"(\d+) transfers checked, at most (\d+) at once", log).groups())
    # Each round: two single transfers, then two to four at once.
    assert 4 * COUNT <= done <= 6 * COUNT
    assert 2 <= peak <= 4
    assert log.count("[DMA_WORD] ch=") == COUNT
    # Both ways of ending a transfer, and both ways of pacing it, happened.
    assert int(re.search(r"(\d+) interrupts", log).group(1)) > 0
    assert "hs=1" in log and "hs=0" in log and "[HS_ITEM]" in log

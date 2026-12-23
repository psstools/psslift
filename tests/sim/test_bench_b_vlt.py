"""Plan Q3 (docs/plan/pss-uvm-pkg-plan.md): Bench B, a bench in the style of
§3 there, under Verilator. ``test_native``: the bench runs its own sequences
without psslift, and its scoreboard passes them. ``test_env_handle_sequence``:
a virtual sequence that reaches the bench through its ``env`` handle runs from
PSS. ``test_settings``: a sequence's plain fields are set from PSS.
``test_parallel_transfers``: PSS chooses how many transfers run at once. Logs
stay under ``tmp_path``."""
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


def _lift(out, export):
    """Lift Bench B's *export* into *out*; the env to run its flow with."""
    if shutil.which("verilator", path=_path()) is None:
        pytest.skip("no verilator")
    toml = out / "psslift.toml"
    toml.write_text("")
    env = dict(os.environ, PATH=_path(), PYTHONPATH=str(ROOT / "src"))
    lift = subprocess.run(
        [sys.executable, "-m", "psslift", "uvm",
         *(str(BENCH / f"bench_b_{f}.sv") for f in ("ral", "env", "seq", "tb")),
         "--config", str(toml), "--env", "bench_b_env_pkg::dma_env",
         "--root-inst", "uvm_test_top.env", "--top", "bench_b_top",
         "--export", export, "--test-base", "bench_b_tb::bench_b_base_test",
         "--test-import", "bench_b_tb", "-o", str(out)],
        env=env, capture_output=True, text=True)
    (out / "lift.log").write_text(lift.stdout + lift.stderr)
    assert lift.returncode == 0, lift.stderr
    return env


def _run(out, env, **params):
    """Run the lifted flow with *params* (``-D k=v``); the sim log."""
    args = [a for k, v in params.items() for a in ("-D", f"{k}={v}")]
    with open(out / "dfm.log", "a") as f:
        dfm = subprocess.run([str(BIN / "dfm"), "run", *args, "run"], cwd=out,
                             env=env, stdout=f, stderr=subprocess.STDOUT,
                             timeout=900)
    assert dfm.returncode == 0, f"dfm failed; see {out / 'dfm.log'}"
    return (out / "rundir" / "dma_env_c_lift.run" / "sim.log").read_text()


# dma_vseq_base::pre_body is fatal when `env` is not set, and the sequence
# reads back what it wrote through env.regs (DMA_CHECK).
def test_env_handle_sequence(tmp_path):
    env = _lift(tmp_path, "dma_env_c::dma_word_vseq_a")
    log = _run(tmp_path, env, count=COUNT)
    assert "UVM_ERROR :    0" in log and "UVM_FATAL :    0" in log
    assert log.count("[DMA_WORD] ch=") == COUNT


SETTINGS = """
extend component dma_env_c {
    action five_a {
        hs_agent_c::hs_req_seq_a s;
        constraint default s.n_req == 5;
        constraint default s.ch == 2;
        constraint default s.gap == gap_e::GAP_LONGEST;
        constraint default s.gap_max == 7;
        activity { s; }
    }
    action default_a {
        activity { do hs_agent_c::hs_req_seq_a; }
    }
}
"""


# hs_req_seq sends n_req items on channel ch, with the gap that `gap` (an
# enum) and gap_max say; none of the four is rand.
def test_settings(tmp_path):
    env = _lift(tmp_path, "hs_agent_c::hs_req_seq_a")
    with open(tmp_path / "dma_env_c_lift.pss", "a") as f:
        f.write(SETTINGS)

    def items(export):
        log = _run(tmp_path, env, export=f"dma_env_c::{export}", count=2)
        assert "UVM_ERROR :    0" in log and "UVM_FATAL :    0" in log
        return re.findall(r"\[HS_ITEM\] ch=(\d+) delay=(\d+)", log)

    assert items("five_a") == [("2", "7")] * 10
    # Nothing set: one request on channel 0, as in SystemVerilog.
    got = items("default_a")
    assert [ch for ch, _ in got] == ["0"] * 2
    assert all(int(delay) <= 4 + 3 for _, delay in got)


PARALLEL = """
extend component dma_env_c {
    action par_poll_a : dma_par_vseq_a { constraint default force_poll == 1; }
    action par_three_a : par_poll_a { constraint n == 3; }
    action par_two_ch_a : par_poll_a { constraint default num_ch == 2; }
}
"""


# dma_par_vseq runs n transfers at once: PSS chooses n within a limit that is
# a setting, and SV the array of channels, whose constraints PSS does not see.
# No test here starts the bench's interrupt sequence, hence force_poll.
def test_parallel_transfers(tmp_path):
    env = _lift(tmp_path, "dma_env_c::dma_par_vseq_a")
    with open(tmp_path / "dma_env_c_lift.pss", "a") as f:
        f.write(PARALLEL)

    def run(export):
        log = _run(tmp_path, env, export=f"dma_env_c::{export}", count=COUNT)
        assert "UVM_ERROR :    0" in log and "UVM_FATAL :    0" in log
        done, peak = map(int, re.search(
            r"(\d+) transfers checked, at most (\d+) at once", log).groups())
        return done, peak, set(re.findall(r"\[DMA_XFER\] ch=(\d+)", log))

    done, peak, chs = run("par_three_a")
    assert done == 3 * COUNT and peak <= 3 and chs == set("0123")
    done, peak, _ = run("par_poll_a")
    assert COUNT < done < 4 * COUNT and 2 <= peak <= 4
    done, peak, chs = run("par_two_ch_a")
    assert COUNT < done < 2 * COUNT and peak <= 2 and chs == set("01")

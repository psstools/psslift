"""Plan Q3 (docs/plan/pss-uvm-pkg-plan.md): Bench B, a bench in the style of
§3 there, under Verilator. ``test_native``: the bench runs its own sequences
without psslift, and its scoreboard passes them. ``test_env_handle_sequence``:
a virtual sequence that reaches the bench through its ``env`` handle runs from
PSS. ``test_settings``: a sequence's plain fields are set from PSS.
``test_parallel_transfers``: PSS chooses how many transfers run at once.
``test_object_contents``: PSS fills the descriptor a sequence holds.
``test_channels_from_a_pool``: transfers in a PSS ``parallel``, each on a
channel from a PSS pool. Logs stay under ``tmp_path``."""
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


def _lift(out, export, *options):
    """Lift Bench B's *export* into *out* with more psslift *options*; the
    env to run its flow with."""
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
         "--test-import", "bench_b_tb", *options, "-o", str(out)],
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


OBJECTS = """
extend component dma_env_c {
    action poll_a : dma_xfer_seq_a { constraint xfer.int_en == 0; }
    action ch2_a : poll_a { constraint xfer.ch == 2; constraint xfer.words == 5; }
    action two_ch_a : poll_a { constraint default xfer.num_ch == 2; }
}
"""


# dma_xfer_seq holds a dma_xfer, an object that its user creates and fills:
# PSS chooses the contents, and the object's own settings (num_ch).
def test_object_contents(tmp_path):
    env = _lift(tmp_path, "dma_env_c::dma_xfer_seq_a")
    with open(tmp_path / "dma_env_c_lift.pss", "a") as f:
        f.write(OBJECTS)

    def run(export):
        log = _run(tmp_path, env, export=f"dma_env_c::{export}", count=COUNT)
        assert "UVM_ERROR :    0" in log and "UVM_FATAL :    0" in log
        got = re.findall(r"\[DMA_XFER\] ch=(\d+) .* words=(\d+)", log)
        assert len(got) == COUNT
        return [tuple(map(int, g)) for g in got]

    assert run("ch2_a") == [(2, 5)] * COUNT
    got = run("poll_a")
    assert {ch for ch, _ in got} > {0, 1} and len({w for _, w in got}) > 2
    assert {ch for ch, _ in run("two_ch_a")} == {0, 1}


CHANNELS = """
extend component dma_env_c {
    resource dma_channel_r {}
    pool [4] dma_channel_r channels;
    bind channels *;
    // One transfer that holds a channel while it runs.
    action ch_xfer_a {
        lock dma_channel_r chan;
        dma_xfer_seq_a x;
        constraint (bit[32])x.xfer.ch == chan.instance_id;
        constraint x.xfer.int_en == 0;
        activity { x; }
    }
    action par2_a { activity { parallel { do ch_xfer_a; do ch_xfer_a; } } }
    action par4_a {
        activity { parallel { do ch_xfer_a; do ch_xfer_a; do ch_xfer_a; do ch_xfer_a; } }
    }
}
"""


# PSS runs the transfers at once and a pool of its own gives each a channel.
# The bench reports a channel started while busy (DMA_CHECK).
def test_channels_from_a_pool(tmp_path):
    env = _lift(tmp_path, "dma_env_c::dma_xfer_seq_a")
    with open(tmp_path / "dma_env_c_lift.pss", "a") as f:
        f.write(CHANNELS)

    def run(export, width):
        """The channels of each `parallel`, in the order they started."""
        log = _run(tmp_path, env, export=f"dma_env_c::{export}", count=COUNT)
        assert "UVM_ERROR :    0" in log and "UVM_FATAL :    0" in log
        done, peak = map(int, re.search(
            r"(\d+) transfers checked, at most (\d+) at once", log).groups())
        assert done == width * COUNT and peak == width
        chs = re.findall(r"\[DMA_XFER\] ch=(\d+)", log)
        # One `parallel` ends before the next starts.
        groups = [chs[i:i + width] for i in range(0, done, width)]
        assert all(len(set(g)) == width for g in groups), groups
        return chs

    assert set(run("par4_a", 4)) == set("0123")
    assert len(set(run("par2_a", 2))) > 2


PROGRAM = """
extend component dma_env_c {
    action by_hand_a {
        dma_cfg_seq_a cfg;
        constraint cfg.xfer.ch == 1;
        constraint cfg.xfer.words == 3;
        constraint cfg.xfer.int_en == 0;
        constraint default cfg.xfer.hs == 1;
        hs_agent_c::hs_req_seq_a req;
        constraint default req.ch == 1;
        constraint default req.n_req == 3;
        dma_word_vseq_a after;
        constraint after.ch == 3;
        activity { cfg; req; after; }
    }
    action idle_a : dma_cfg_seq_a { constraint default start == 0; }
}
"""


# dma_cfg_seq only programs a channel. PSS puts together what dma_xfer_seq
# does in SV: program, then give one request per word. The access after it
# lets the last word move before the test ends (DMA_CHECK if it did not).
def test_programmed_by_hand(tmp_path):
    env = _lift(tmp_path, "dma_env_c::dma_cfg_seq_a")
    with open(tmp_path / "dma_env_c_lift.pss", "a") as f:
        f.write(PROGRAM)

    def run(export):
        log = _run(tmp_path, env, export=f"dma_env_c::{export}", count=3)
        assert "UVM_ERROR :    0" in log and "UVM_FATAL :    0" in log
        done = int(re.search(r"(\d+) transfers checked", log).group(1))
        return done, re.findall(
            r"\[DMA_XFER\] ch=(\d+) .* words=(\d+) .* hs=(\d)", log)

    assert run("by_hand_a") == (3, [("1", "3", "1")] * 3)
    # `start`, a field of the sequence, is off: nothing is transferred.
    assert run("idle_a") == (0, [])


INTERRUPT = """
extend component dma_env_c {
    action int_a : dma_xfer_seq_a { constraint xfer.int_en == 1; }
    action isr_once_a : dma_isr_vseq_a { constraint default stop_req == 1; }
}
"""


# A transfer with int_en waits for the bench's interrupt service, which the
# generated test starts and stops around the PSS action. That service is dma_isr_vseq, which loops until another
# thread sets stop_req: the report warns about it, and from PSS it ends only
# if stop_req is set from the start (it then just unmasks the interrupts).
def test_transfers_end_by_interrupt(tmp_path):
    env = _lift(tmp_path, "dma_env_c::dma_xfer_seq_a",
                "--test-before", "start_isr()", "--test-after", "stop_isr()")
    with open(tmp_path / "dma_env_c_lift.pss", "a") as f:
        f.write(INTERRUPT)

    def run(export):
        log = _run(tmp_path, env, export=f"dma_env_c::{export}", count=COUNT)
        assert "UVM_ERROR :    0" in log and "UVM_FATAL :    0" in log
        return [int(re.search(rf"(\d+) {what}", log).group(1))
                for what in ("transfers checked", "interrupts")]

    assert run("int_a") == [COUNT, COUNT]
    # Here SV chooses how each of the parallel transfers ends.
    done, irqs = run("dma_par_vseq_a")
    assert done > COUNT and 0 < irqs < done
    assert run("isr_once_a") == [0, 0]


# With src's alignment gone from the lifted model, PSS picks any address; the
# bench's own c_align then refuses the pinned randomize of the object. That
# transfer is reported and not started, so the bench sees none that is wrong.
def test_deleted_object_constraint_is_refused(tmp_path):
    env = _lift(tmp_path, "dma_env_c::dma_xfer_seq_a")
    pss = tmp_path / "dma_env_c_lift.pss"
    text = pss.read_text()
    cut = text.replace("        src[1:0] == 0;\n", "")
    assert cut != text, "no src alignment in the lifted PSS"
    pss.write_text(cut + OBJECTS)
    log = _run(tmp_path, env, export="dma_env_c::poll_a", count=5)
    assert "a constraint of dma_xfer refused the PSS values" in log
    assert "UVM_ERROR :    0" not in log and "UVM_FATAL :    0" in log
    assert "[DMA_CHECK]" not in log and "[DMA_DATA]" not in log
    refused = log.count("refused the PSS values")
    assert refused + log.count("[DMA_XFER] ch=") == 5

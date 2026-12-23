"""Plan P1d.1-2: lifted actions of Bench A run under Verilator through the
flow.yaml ``psslift uvm`` writes, and every item they send passes the
bench's own constraint check (bench_a_tb.sv ``bus_driver::check_item``).
P1d.3: lifted runs spread each field's values as the bench's own sequence
does when run natively (bench_a_tb.sv ``native_test``) on the same build.
P1d.4: a constraint deleted from the lifted PSS shows up in the run as the
glue's PSSLIFT refusal, not as a silently pinned randomize.
P2.6: an action constrained to one of the env's two agents runs only on
that agent's sequencer; ``+psslift.root=`` moves the lookup to another env.
P3a.6: the lifted virtual sequence vseq_mix starts its sequences on the
same sequencers, in the same order, as vseq_mix run natively (``vseq_test``).
Q2 (docs/plan/pss-uvm-pkg-plan.md): a model whose env left out a component it
creates under a condition still runs on the components that exist.
Logs stay under ``tmp_path``."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BENCH = ROOT / "tests" / "fixtures" / "bench_a"
BIN = Path(sys.executable).parent
VLT = ROOT / "packages" / "verilator" / "bin"

pytestmark = pytest.mark.sim
COUNT = 20


def _path():
    return os.pathsep.join([str(BIN), str(VLT), os.environ.get("PATH", "")])


def _run(out, env, **params):
    """Run the flow's ``run`` task with *params* (``-D k=v``); the sim log.
    dfm reruns only the run task when just its parameters change; each
    call must use parameters not run before in *out*."""
    args = [a for k, v in params.items() for a in ("-D", f"{k}={v}")]
    with open(out / "dfm.log", "a") as f:
        dfm = subprocess.run([str(BIN / "dfm"), "run", *args, "run"], cwd=out,
                             env=env, stdout=f, stderr=subprocess.STDOUT,
                             timeout=900)
    assert dfm.returncode == 0, f"dfm failed; see {out / 'dfm.log'}"
    return (out / "rundir" / "bench_a_env_c_lift.run" / "sim.log").read_text()


def _lift(out, export, tb=BENCH / "bench_a_tb.sv", opts=()):
    """Lift Bench A's *export* into *out*; the env to run its flow with.
    *tb*: the testbench file, for a changed copy of it."""
    if shutil.which("verilator", path=_path()) is None:
        pytest.skip("no verilator")
    toml = out / "psslift.toml"
    toml.write_text("")
    env = dict(os.environ, PATH=_path(),
               PYTHONPATH=str(ROOT / "src"))
    lift = subprocess.run(
        [sys.executable, "-m", "psslift", "uvm",
         str(BENCH / "bench_a.sv"), str(tb),
         "--config", str(toml), "--env", "bench_a_env",
         "--top", "bench_a_top", "--export", export,
         "--test-base", "bench_a_tb::bench_a_base_test",
         "--test-import", "bench_a_tb", "-o", str(out), *opts],
        env=env, capture_output=True, text=True)
    (out / "lift.log").write_text(lift.stdout + lift.stderr)
    assert lift.returncode == 0, lift.stderr
    return env


@pytest.fixture(scope="module",
                params=["bus_agent_c::write_seq_a", "bus_agent_c::read_seq_a"])
def lifted(request, tmp_path_factory):
    """(export, out dir, env, log of one run of the export COUNT times)."""
    out = tmp_path_factory.mktemp("bench_a_vlt")
    env = _lift(out, request.param)
    return request.param, out, env, _run(out, env, count=COUNT)


@pytest.fixture(scope="module")
def run_log(lifted):
    return lifted[3]


def test_builds_and_starts(run_log):
    assert "Running test bench_a_env_c_lift_test" in run_log


# These run on the default engine, pssc's C engine.
def test_drives_items(run_log):
    assert "UVM_FATAL :    0" in run_log and "UVM_ERROR :    0" in run_log
    assert f"{COUNT} items driven" in run_log


def test_items_pass_bench_check(run_log):
    assert "BUS_CHECK" not in run_log


# The fields each sequence sets, as the driver prints them (BUS_ITEM lines).
FIELDS = {"bus_agent_c::write_seq_a": ("addr", "data", "count"),
          "bus_agent_c::read_seq_a": ("addr",)}
ITEM = re.compile(r"\[BUS_ITEM\] \S+ op=\w+ addr='h(?P<addr>[0-9a-f]+) "
                  r"data='h(?P<data>[0-9a-f]+)(?: count=(?P<count>\d+))?")


def _values(log, fields):
    rows = [m.groupdict() for m in ITEM.finditer(log)]
    return {f: [int(r[f], 10 if f == "count" else 16) for r in rows]
            for f in fields}


# Each top-level traversal of one VM gets the same values, so the lifted
# side runs once per seed (-D seed=1..COUNT); natively, COUNT runs in
# one simulation. Same spread: every value legal (BUS_CHECK) and, per
# field, at least half as many distinct values as the native runs give.
def test_value_spread_matches_native(lifted):
    export, out, env, _ = lifted
    fields = FIELDS[export]
    native = _values(_run(out, env, test="native_test", count=COUNT), fields)
    lift = {f: [] for f in fields}
    for seed in range(1, COUNT + 1):
        log = _run(out, env, seed=seed)
        assert "BUS_CHECK" not in log and "UVM_ERROR :    0" in log
        for f, v in _values(log, fields).items():
            lift[f] += v
    for f in fields:
        assert len(native[f]) == len(lift[f]) == COUNT, f
        n, l = len(set(native[f])), len(set(lift[f]))
        assert 2 * l >= n, f"{f}: {l} distinct lifted values, {n} native"
    if "count" in fields:
        assert set(lift["count"]) <= set(range(1, 9))


# With c_count gone from the lifted model, PSS picks count from all of
# bit[32]; the bench's c_count ([1:8]) then refuses the pinned randomize,
# and the glue reports it as a PSSLIFT error naming the values.
def test_deleted_constraint_is_refused(tmp_path):
    env = _lift(tmp_path, "bus_agent_c::write_seq_a")
    pss = tmp_path / "bench_a_env_c_lift.pss"
    text = pss.read_text()
    cut = re.sub(r"\n\s*constraint c_count \{[^}]*\}", "", text)
    assert cut != text, "no c_count in the lifted PSS"
    pss.write_text(cut)
    log = _run(tmp_path, env, count=5)
    assert "a constraint of write_seq refused the PSS values" in log
    assert "UVM_ERROR :    0" not in log


# The env has two bus agents (bench_a_tb.sv bench_a_env.agent, .agent2); a
# compound action added to the lifted root constrains write_seq_a's comp to
# one of them, and only that agent's driver sees the items.
STEER = """
extend component bench_a_env_c {{
    action steer_a {{
        activity {{
            do bus_agent_c::write_seq_a with {{ comp == this.comp.{agent}; }};
        }}
    }}
}}
"""


@pytest.mark.parametrize("agent,other", [("agent2", "agent"),
                                         ("agent", "agent2")])
def test_steered_to_one_agent(tmp_path, agent, other):
    env = _lift(tmp_path, "bus_agent_c::write_seq_a")
    with open(tmp_path / "bench_a_env_c_lift.pss", "a") as f:
        f.write(STEER.format(agent=agent))
    log = _run(tmp_path, env, export="bench_a_env_c::steer_a", count=5)
    assert f"[BUS_ITEM] uvm_test_top.env.{agent}.drv " in log
    assert f"uvm_test_top.env.{other}.drv " not in log
    assert "UVM_ERROR :    0" in log


# +psslift.root= (flow param root) runs the model in another env instance than
# the lifted uvm_test_top.env; Bench A has no second env, so the run must stop
# at the path given.
def test_root_override_moves_the_lookup(tmp_path):
    env = _lift(tmp_path, "bus_agent_c::write_seq_a")
    with open(tmp_path / "bench_a_env_c_lift.pss", "a") as f:
        f.write(STEER.format(agent="agent2"))
    log = _run(tmp_path, env, export="bench_a_env_c::steer_a",
               root="uvm_test_top.other")
    assert "no component at 'uvm_test_top.other'" in log
    assert "[BUS_ITEM]" not in log


# agent2 is created only with +with_agent2, which no run here passes. The model
# is created all the same; an action on agent runs, one on agent2 is a fatal
# that names the sequence.
NO_AGENT2 = {
    'agent2 = bus_agent::type_id':
        'if ($test$plusargs("with_agent2")) agent2 = bus_agent::type_id',
    'vseqr.seqr2 = agent2.seqr;': 'if (agent2 != null) vseqr.seqr2 = agent2.seqr;',
    'env.agent.drv.n_items + env.agent2.drv.n_items': 'env.agent.drv.n_items'}


def test_env_without_a_conditional_agent(tmp_path):
    text = (BENCH / "bench_a_tb.sv").read_text()
    for old, new in NO_AGENT2.items():
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    tb = tmp_path / "bench_a_tb.sv"
    tb.write_text(text)
    env = _lift(tmp_path, "bus_agent_c::write_seq_a", tb)
    pss = tmp_path / "bench_a_env_c_lift.pss"
    assert 'agent2.fullname = psslift_optional_s("agent2");' in pss.read_text()
    with open(pss, "a") as f:
        f.write(STEER.format(agent="agent"))
        f.write(STEER.format(agent="agent2").replace("steer_a", "steer_absent_a"))
    log = _run(tmp_path, env, export="bench_a_env_c::steer_a", count=5)
    assert log.count("[BUS_ITEM] uvm_test_top.env.agent.drv ") == 5
    assert "UVM_ERROR :    0" in log and "UVM_FATAL :    0" in log
    log = _run(tmp_path, env, export="bench_a_env_c::steer_absent_a")
    assert "write_seq has no UVM component to run in" in log
    assert "[BUS_ITEM]" not in log


# P3a.6: vseq_mix (bench_a_tb.sv) lifts to one leaf action, or with
# --activities to a compound action. Either way it starts
# write_seq on agent and read_seq on agent2 in parallel n times, then
# maybe a write on agent2, then a write or read on agent. Each item becomes
# a token (agent a/b, op W/R, 1 for count=1); every traversal, lifted or
# native, must spell one vseq_mix body, in order.
TOKEN = re.compile(r"\[BUS_ITEM\] uvm_test_top\.env\.agent(2?)\.drv op=(\w)\w*"
                   r" addr='h[0-9a-f]+ data='h[0-9a-f]+(?: count=(\d+))?")
VSEQ = r"(?:(?:aW1 bR |bR aW1 ){1,3}(?:bW\d? )?a[WR]\d? )"


def _tokens(log):
    return "".join(f"{'b' if m[1] else 'a'}{m[2]}{'1' if m[3] == '1' else ''} "
                   for m in TOKEN.finditer(log))


@pytest.mark.parametrize("opts", [(), ("--activities",)],
                         ids=["leaf", "activity"])
def test_vseq_order_and_counts_match_native(tmp_path, opts):
    env = _lift(tmp_path, "bench_a_tb::vseq_mix", opts=opts)
    native = _tokens(_run(tmp_path, env, test="vseq_test", count=COUNT))
    assert re.fullmatch(VSEQ + f"{{{COUNT}}}", native), native
    lift = ""
    for seed in range(1, COUNT + 1):
        log = _run(tmp_path, env, seed=seed, count=1)
        assert "UVM_ERROR :    0" in log and "BUS_CHECK" not in log
        toks = _tokens(log)
        assert re.fullmatch(VSEQ, toks), f"seed {seed}: {toks}"
        lift += toks
    # Every (sequencer, op) native runs use, the lifted runs use too.
    kinds = lambda s: {t.rstrip("1") for t in s.split()}
    assert kinds(native) == kinds(lift) == {"aW", "bR", "bW", "aR"}


# Runs of one sequence in parallel, on one sequencer and on two, keep their
# own values. wide_seq passes more of them than two imports carry (addr and
# the 32 bytes of pat); its constraint refuses the values of two runs mixed.
# The driver answers a read of addr with ~addr, in zero time.
WIDE_SEQ = """
  class wide_seq extends read_seq;
    rand bit [7:0] pat[32];
    `uvm_object_utils(wide_seq)
    constraint c_pat { foreach (pat[i]) pat[i] == addr[7:0]; }
    function new(string name = "wide_seq"); super.new(name); endfunction
  endclass

  class bench_a_env extends uvm_env;"""
PARALLEL = """
extend component bus_agent_c {
    import std_pkg::*;
    action read_chk_a : read_seq_a {
        exec body {
            super;
            message(NONE, "READ_CHK addr=%d rdata=%d", addr, rdata);
        }
    }
    action wide_chk_a : wide_seq_a {
        exec body {
            super;
            message(NONE, "WIDE_CHK addr=%d rdata=%d", addr, rdata);
        }
    }
}
extend component bench_a_env_c {
    action parallel_a {
        activity {
            parallel {
                do bus_agent_c::read_chk_a with { comp == this.comp.agent; addr == 1; };
                do bus_agent_c::read_chk_a with { comp == this.comp.agent; addr == 2; };
                do bus_agent_c::read_chk_a with { comp == this.comp.agent2; addr == 3; };
                do bus_agent_c::wide_chk_a with { comp == this.comp.agent; addr == 4; };
                do bus_agent_c::wide_chk_a with { comp == this.comp.agent; addr == 5; };
                do bus_agent_c::wide_chk_a with { comp == this.comp.agent2; addr == 6; };
            }
        }
    }
}
"""


def test_parallel_runs_keep_their_own_values(tmp_path):
    text = (BENCH / "bench_a_tb.sv").read_text()
    old = "\n  class bench_a_env extends uvm_env;"
    assert text.count(old) == 1
    tb = tmp_path / "bench_a_tb.sv"
    tb.write_text(text.replace(old, WIDE_SEQ))
    env = _lift(tmp_path, "bus_agent_c::read_seq_a", tb)
    with open(tmp_path / "bench_a_env_c_lift.pss", "a") as f:
        f.write(PARALLEL)
    log = _run(tmp_path, env, export="bench_a_env_c::parallel_a", count=3)
    runs = re.findall(r"(READ|WIDE)_CHK addr=(\d+) rdata=(\d+)", log)
    want = [(k, str(a), str(0xffffffff - a)) for a, k in
            enumerate(("READ",) * 3 + ("WIDE",) * 3, 1)]
    assert sorted(runs) == sorted(want * 3)
    assert "UVM_ERROR :    0" in log and "UVM_FATAL :    0" in log


# Two actions on one sequencer overlap; UVM alone orders their items. A burst
# takes 40 ns, so bursts that took turns would not start before one ends. With
# lock() or grab() its items come one after another, whatever else runs.
BURST_SEQ = """
  class burst_seq extends read_seq;
    rand bit [1:0] mode;
    `uvm_object_utils(burst_seq)
    constraint c_mode { mode < 3; }
    function new(string name = "burst_seq"); super.new(name); endfunction
    virtual task body();
      `uvm_info("BURST", $sformatf("start %0d", addr), UVM_LOW)
      if (mode == 1) lock();
      if (mode == 2) grab();
      repeat (4) begin
        #10ns;
        super.body();
      end
      if (mode == 1) unlock();
      if (mode == 2) ungrab();
      `uvm_info("BURST", $sformatf("end %0d", addr), UVM_LOW)
    endtask
  endclass

  class bench_a_env extends uvm_env;"""
OVERLAP = """
extend component bench_a_env_c {
    action plain_a {
        activity {
            parallel {
                do bus_agent_c::burst_seq_a with { comp == this.comp.agent; addr == 1; mode == 0; };
                do bus_agent_c::burst_seq_a with { comp == this.comp.agent; addr == 2; mode == 0; };
            }
        }
    }
    action locked_a {
        activity {
            parallel {
                do bus_agent_c::burst_seq_a with { comp == this.comp.agent; addr == 1; mode == 0; };
                do bus_agent_c::burst_seq_a with { comp == this.comp.agent; addr == 2; mode == 1; };
                do bus_agent_c::burst_seq_a with { comp == this.comp.agent; addr == 3; mode == 2; };
            }
        }
    }
    action one_a {
        activity {
            do bus_agent_c::burst_seq_a with { comp == this.comp.agent; addr == 1; mode == 0; };
        }
    }
    action two_a {
        activity {
            do bus_agent_c::burst_seq_a with { comp == this.comp.agent; addr == 2; mode == 0; };
        }
    }
}
"""
# Two host sequences on one model, started at the same time.
TWO_HOSTS = """
class two_hosts_test extends bench_a_tb::bench_a_base_test;
  `uvm_component_utils(two_hosts_test)
  function new(string name, uvm_component parent);
    super.new(name, parent);
  endfunction
  task run_phase(uvm_phase phase);
    bench_a_env_c_lift_host_seq a, b;
    phase.raise_objection(this);
    a = bench_a_env_c_lift_host_seq::type_id::create("a");
    b = bench_a_env_c_lift_host_seq::type_id::create("b");
    a.action = "bench_a_env_c::one_a";
    b.action = "bench_a_env_c::two_a";
    a.new_model();
    b.pss = a.pss;
    fork
      a.start(null);
      b.start(null);
    join
    if (!a.passed() || !b.passed())
      `uvm_error("PSSLIFT", "a host sequence failed")
    phase.drop_objection(this);
  endtask
endclass
"""


def _bursts(log):
    """The (marks, items) of a log: the starts and ends of the bursts, and
    the address of each item, in order."""
    assert "UVM_ERROR :    0" in log and "UVM_FATAL :    0" in log
    return (re.findall(r"\[BURST\] (start|end) (\d)", log),
            "".join(re.findall(r"\[BUS_ITEM\].* addr='h(\d) ", log)))


def test_actions_on_one_sequencer_overlap(tmp_path):
    text = (BENCH / "bench_a_tb.sv").read_text()
    old = "\n  class bench_a_env extends uvm_env;"
    assert text.count(old) == 1
    tb = tmp_path / "bench_a_tb.sv"
    tb.write_text(text.replace(old, BURST_SEQ))
    env = _lift(tmp_path, "bus_agent_c::read_seq_a", tb)
    with open(tmp_path / "bench_a_env_c_lift.pss", "a") as f:
        f.write(OVERLAP)
    with open(tmp_path / "bench_a_env_c_lift_test.svh", "a") as f:
        f.write(TWO_HOSTS)

    marks, items = _bursts(_run(tmp_path, env, export="bench_a_env_c::plain_a"))
    assert [m for m, _ in marks] == ["start"] * 2 + ["end"] * 2
    assert sorted(items) == list("11112222")
    assert "1111" not in items and "2222" not in items, items

    marks, items = _bursts(_run(tmp_path, env, export="bench_a_env_c::locked_a"))
    assert [m for m, _ in marks] == ["start"] * 3 + ["end"] * 3
    assert sorted(items) == list("111122223333")
    assert "2222" in items and "3333" in items, items

    # From SystemVerilog, whether the two overlap is the PSS engine's choice
    # (docs/plan/pss-uvm-pkg-plan.md §7); both must complete.
    marks, items = _bursts(_run(tmp_path, env, test="two_hosts_test"))
    assert sorted(marks) == [("end", "1"), ("end", "2"),
                             ("start", "1"), ("start", "2")]
    assert sorted(items) == list("11112222")

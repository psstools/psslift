"""Compound actions from virtual sequences in the env component (plan P3a.4c),
which ``activities`` turns on, and the leaf action they are without it."""
import pathlib

import pytest

from psslift import config, frontend
from psslift.frontend import load
from psslift.lift import actions, components, ir
from psslift.lift import report
from psslift.model import BodyClass
from psslift.model.uvm.seqr import bind, resolve
from psslift.model.uvm.sequences import sequences
from psslift.model.uvm.tree import tree

pytestmark = [
    pytest.mark.uvm,
    pytest.mark.skipif(not frontend.REPO_UVM.is_dir(),
                       reason="packages/uvm/src absent"),
]

BENCH_A = pathlib.Path(__file__).parents[1] / "fixtures" / "bench_a"


@pytest.fixture(scope="module")
def bench():
    fe = load([str(BENCH_A / "bench_a.sv"), str(BENCH_A / "bench_a_tb.sv")])
    seqs = sequences(fe)
    t = tree(fe, "bench_a_env", path="uvm_test_top.env")
    bindings, _ = bind(fe, seqs, t)
    seqs = resolve(fe, seqs, t, bindings)
    lift = actions.lift_actions(seqs)
    c = components.components(t, lift, tuple(seqs), bindings)
    return seqs, lift, c


def _action(c, comp, name):
    k = next(k for k in c.components if k.name == comp)
    return next(a for a in k.actions if a.name == name)


def _traversals(a):
    if isinstance(a, ir.Traverse):
        yield a
    elif isinstance(a, tuple):
        for x in a:
            yield from _traversals(x)
    elif hasattr(a, "__dataclass_fields__"):
        for f in ("body", "then", "else_", "branches", "arms"):
            yield from _traversals(getattr(a, f, ()))


def test_compound_in_root_without_exec(bench):
    _, _, c = bench
    a = _action(c, "bench_a_env_c", "vseq_mix_a")
    assert a.activity and not a.claims and not a.execs and not a.abstract
    assert {f.name for f in a.fields} == {"n", "both"}


def test_starts_steered_to_their_agent(bench):
    _, _, c = bench
    a = _action(c, "bench_a_env_c", "vseq_mix_a")
    ts = list(_traversals(a.activity))
    assert [t.action for t in ts] == [
        "bus_agent_c::write_seq_a", "bus_agent_c::read_seq_a",
        "bus_agent_c::write_seq_a", "bus_agent_c::write_seq_a",
        "bus_agent_c::read_seq_a"]
    agents = [t.with_[0].expr.rhs.name for t in ts]
    assert agents == ["agent", "agent2", "agent2", "agent", "agent"]
    assert len(ts[0].with_) == 2      # comp, then count == 1


def test_no_import_for_compound(bench):
    _, lift, _ = bench
    assert not any("vseq_mix" in i.name for i in lift.imports)


def test_report_says_lifted_without_body_row(bench):
    seqs, lift, _ = bench
    r = report.build(seqs, lift, cfg=config.Config(activities=True))
    st = next(x for x in r.classes if x.cls.endswith("::vseq_mix"))
    assert st.status == "lifted"
    assert not any(e.cls and e.cls.endswith("::vseq_mix")
                   and e.row.category == "body" for e in r.rows)


def test_without_the_option_it_is_a_leaf_with_an_info_row(bench):
    seqs, _, _ = bench
    lift = actions.lift_actions(config.apply(config.Config(), seqs))
    a = next(a for a in lift.actions if a.name == "vseq_mix_a")
    assert a.activity == () and a.execs
    assert {f.name for f in a.fields} == {"n", "both"}
    r = report.build(seqs, lift)
    for name in ("vseq_mix", "vseq_fallback"):
        st = next(x for x in r.classes if x.cls.endswith("::" + name))
        assert (st.body, st.status) == ("leaf", "lifted")
        (row,) = [e.row for e in r.rows
                  if e.cls and e.cls.endswith("::" + name)]
        assert (row.category, row.severity, row.fix) == ("body", "info", None)
        assert "in parallel" in row.reason
    assert not any("starts other sequences" in e.row.reason for e in r.rows
                   if e.cls and "vseq" not in e.cls)


def test_force_lift_makes_it_a_leaf(bench):
    seqs, _, _ = bench
    s = next(x for x in seqs if x.cls.endswith("::vseq_mix"))
    out, = config.apply(config.Config(force_lift=frozenset({s.cls}),
                                      activities=True), [s])
    assert out.body is BodyClass.LEAF and out.activity == ()


def test_p_sequencer_binds_a_virtual_sequencer_outside_the_agents():
    fe = load([str(BENCH_A / "bench_a.sv"), str(BENCH_A / "bench_a_tb.sv")])
    seqs = sequences(fe)
    t = tree(fe, "bench_a_env", path="uvm_test_top.env")
    bindings, _ = bind(fe, seqs, t)
    b = bindings["bench_a_tb::vseq_mix"]
    assert (b.paths, b.how) == (("uvm_test_top.env.vseqr",), "p_sequencer")

"""Lift report and psslift.toml (design §8, plan P1c.2)."""
import json
from pathlib import Path

import jsonschema
import pytest

from psslift import config
from psslift.frontend import load
from psslift.lift import actions, ir, report
from psslift.model import BodyClass, ConstraintBlock, RandField, SeqClass
from psslift.model.uvm.sequences import sequences

import model_cases

SCHEMA = Path(__file__).resolve().parents[2] / "docs" / "schemas" / \
    "lift-report.schema.json"
ROOT = str(model_cases.BENCH_A.parent)


@pytest.fixture(scope="module")
def bench_a():
    fe = load([str(model_cases.BENCH_A)])
    return fe, sequences(fe)


def lift_report(bench, cfg=config.Config()):
    fe, seqs = bench
    lift = actions.lift_actions(config.apply(cfg, seqs), root=ROOT,
                                renames=cfg.rename)
    return report.build(seqs, lift, diags=fe.diags, cfg=cfg, root=ROOT)


def test_json_validates_against_schema(bench_a):
    schema = json.loads(SCHEMA.read_text())
    jsonschema.Draft202012Validator.check_schema(schema)
    doc = report.to_json(lift_report(bench_a))
    jsonschema.validate(doc, schema)
    assert doc["summary"]["strict_failures"] > 0
    jsonschema.validate(report.to_json(report.Report((), ())), schema)


def test_every_refusal_is_located_under_the_root(bench_a):
    rep = lift_report(bench_a)
    errors = [e for e in rep.rows if e.row.severity == "error"]
    assert errors
    for e in errors:
        assert e.row.loc is not None, e.row
        assert e.row.loc.file == "bench_a.sv", e.row


def test_rows_cover_each_kind(bench_a):
    rep = lift_report(bench_a)
    reasons = [(e.cls, e.row.category, e.row.reason) for e in rep.rows]
    def has(cls, cat, text):
        return any(c == "bench_a::" + cls and k == cat and text in r
                   for c, k, r in reasons)
    assert has("types_seq", "type", "dynamic array")           # refusal
    assert has("types_seq", "type", "4-state")                 # note
    assert has("types_seq", "type", "`t_wide` is not passed")  # unpassed
    assert has("types_seq", "constraint", "call to `lim`")     # residual
    assert has("types_seq", "constraint", "solve t_bits")      # block note
    assert has("burst_write_seq", "type", "`count.rand_mode(0)`")
    assert has("responder_seq", "body", "reactive")
    status = {c.cls: c.status for c in rep.classes}
    assert status["bench_a::bus_base_seq"] == "base"
    assert status["bench_a::responder_seq"] == "not-lifted"


def test_suggested_round_trips_and_clears_its_rows(bench_a, tmp_path):
    rep = lift_report(bench_a)
    fixed = [e for e in rep.rows if e.row.fix]
    assert {e.row.category for e in fixed} == {"body", "constraint"}
    report.write(rep, str(tmp_path))
    cfg = config.load(tmp_path / "psslift.toml.suggested")
    assert "bench_a::responder_seq" in cfg.skip
    assert cfg.is_residual("bench_a::types_seq", "c_resid")
    for e in fixed:          # each fix line alone parses to part of cfg
        one = config.parse(e.row.fix)
        assert one.skip <= cfg.skip
        for k, v in one.residual.items():
            assert set(v) <= set(cfg.residual[k])
    again = lift_report(bench_a, cfg)
    assert not [e for e in again.rows if e.row.fix]
    assert again.strict_failures() == 0      # the solve-before note is left
    status = {c.cls: c for c in again.classes}
    assert status["bench_a::responder_seq"].status == "skipped"
    blocks = {b.name: b.status
              for b in status["bench_a::types_seq"].constraints}
    assert blocks["c_resid"] == "residual-config"
    assert {p.name for p in tmp_path.iterdir()} == {
        "lift-report.json", "lift-report.md", "psslift.toml.suggested"}


def test_md_lists_limits_classes_and_fixes(bench_a):
    md = report.to_md(lift_report(bench_a))
    assert "## What psslift cannot see" in md
    assert "factory override" in md
    assert "| `bench_a::types_seq` | leaf | lifted | types_seq_a |" in md
    assert '`skip = ["bench_a::responder_seq"]`' in md


def test_residual_config_makes_the_block_one_residual():
    b = ConstraintBlock("c", "p::s", None, items=(
        ir.ExprC(ir.Binary(">", ir.Ref("x"), ir.Lit(0))),))
    s = SeqClass("p::s", None, None, None, None, constraints=(b,),
                 rand_fields=(RandField("x", "int", "p::s", "rand", None),))
    (out,) = config.apply(config.parse('residual."p::s" = ["c"]'), (s,))
    (item,) = out.constraints[0].items
    assert isinstance(item, ir.Residual)
    assert item.reason == config.RESIDUAL_REASON


def test_force_lift_and_skip():
    s = SeqClass("p::r", None, None, None, None, body=BodyClass.REACTIVE)
    cfg = config.parse('force-lift = ["p::r"]')
    assert config.apply(cfg, (s,))[0].body is BodyClass.LEAF
    assert config.apply(config.parse('skip = ["p::r"]'), (s,)) == ()


@pytest.mark.parametrize("text,msg", [
    ('skips = ["a"]', "unknown key 'skips'"),
    ('skip = "a"', "skip: expected a list of strings"),
    ('rename = ["a"]', "rename: expected a table"),
    ('[residual]\n"p::s" = "c"', 'residual.p::s: expected a list'),
    ('activities = "yes"', "activities: expected true or false"),
    ('skip = [', "psslift.toml:"),
])
def test_config_errors_name_the_key(text, msg):
    with pytest.raises(config.ConfigError, match=msg.replace(".", r"\.")
                       .replace("[", r"\[").replace("(", r"\(")):
        config.parse(text)


def test_missing_config_is_empty(tmp_path):
    assert config.load(tmp_path / "psslift.toml") == config.Config()


def test_docs_toml_example_parses():
    md = (SCHEMA.parents[1] / "report.md").read_text()
    text = md.split("```toml\n", 1)[1].split("```", 1)[0]
    cfg = config.parse(text)
    assert cfg.rename == {"bench_a::write_seq": "wr_a"}
    assert cfg.is_residual("bench_a::types_seq", "c_resid")


def test_suggested_names_the_sequencer_of_unbound_sequences(tmp_path):
    from psslift.report import Row
    row = Row("sequencer", "no sequencer found",
              fix='sequencer."b::s" = "<sequencer path>"')
    rep = report.build((), actions.lift_actions(()), tree=(row,))
    assert [e.row for e in rep.rows] == [row]
    text = report.suggested(rep)
    assert '[sequencer]\n"b::s" = "<sequencer path>"  # no sequencer found' \
        in text
    assert config.parse(text).sequencer == {"b::s": "<sequencer path>"}


def test_a_lifted_leaf_reports_its_refused_body_node():
    from psslift.loc import Loc
    from psslift.report import Row
    why = Row("body", "§6.6: a delay among sequence starts: lifted as a leaf",
              Loc("/b/tb.sv", 113, 7, "uvm_do"), severity="warning")
    s = SeqClass("p::v", None, Loc("/b/tb.sv", 100, 3), None, None,
                 body_refusal=why)
    lift = actions.lift_actions((s,), root="/b")
    rep = report.build((s,), lift, cfg=config.Config(activities=True), root="/b")
    (e,) = [e for e in rep.rows if e.row.severity == "warning"]
    assert e.cls == "p::v"
    assert str(e.row.loc) == "tb.sv:113:7 (in `uvm_do)"
    (row,) = [r for r in report.to_json(rep)["rows"] if r["severity"] == "warning"]
    assert row["loc"] == {"file": "tb.sv", "line": 113, "col": 7,
                          "macro": "uvm_do"}

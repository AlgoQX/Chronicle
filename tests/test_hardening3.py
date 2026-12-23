"""Dot's second-round findings: no false clear on source-count or terminal-state contradictions,
no positive proof without a production defect, full-batch replay counts extras, full-bundle
verification, masking gaps, retrieved Python off by default."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil

import duckdb
import pytest

from investigator import proof, replay
from investigator.evidence import verify_artifacts
from investigator.masking import mask


# --------------------------------------------------------------------- false clears
@pytest.fixture(scope="module")
def diwali_rt(tmp_path_factory):
    from chronicle_platform.runtime import Runtime
    from chronicle_platform.scenarios import run_scenario
    base = tmp_path_factory.mktemp("diwali")
    old = os.environ.get("CHRONICLE_RUNTIME")
    os.environ["CHRONICLE_RUNTIME"] = str(base / "rt")
    try:
        rt = Runtime(base / "rt")
        inc = run_scenario("diwali", seed=1, runtime=rt)
        rep = json.loads((rt.root / "reports" / f"{inc}.json").read_text())
    finally:
        if old is None:
            os.environ.pop("CHRONICLE_RUNTIME", None)
        else:
            os.environ["CHRONICLE_RUNTIME"] = old
    assert rep["verdict"] == "false_alarm"  # the untouched case still clears
    return rt.root, rep


def _reinvestigate(src, tmp_path, mutate):
    from investigator.graph import investigate
    work = tmp_path / "rt"
    shutil.copytree(src[0], work, symlinks=True)
    shutil.rmtree(work / "reports", ignore_errors=True)
    mutate(work, src[1]["alert"]["batch_date"] if "batch_date" in src[1]["alert"] else None)
    return investigate(src[1]["alert"], runtime_root=work, label="mut")


def _batch(alert):
    return alert.get("batch_date") or alert.get("partition")


def test_manifest_disagrees_with_landing_is_not_cleared(diwali_rt, tmp_path):
    def mutate(work, _):
        days = sorted(p for p in (work / "landing").iterdir() if p.is_dir())
        m = days[-1] / "manifest.json"
        d = json.loads(m.read_text())
        d["total_events"] += 37
        m.write_text(json.dumps(d))
    rep = _reinvestigate(diwali_rt, tmp_path, mutate)
    assert rep["verdict"] != "false_alarm"
    assert any(o.get("kind") == "source_count_mismatch" for o in rep.get("operational") or [])


def test_successful_run_with_terminal_failure_in_log_is_not_cleared(diwali_rt, tmp_path):
    def mutate(work, _):
        logs = sorted((work / "logs").glob("run-*.jsonl"))
        with logs[-1].open("a") as f:
            f.write(json.dumps({"ts": "2026-12-21T00:31:00+05:30", "level": "error", "run_id": logs[-1].stem,
                                "stage": "fct", "event": "run_failed", "error": "connection lost"}) + "\n")
    rep = _reinvestigate(diwali_rt, tmp_path, mutate)
    assert rep["verdict"] != "false_alarm"
    assert any(o.get("kind") == "contradictory_terminal_state" for o in rep.get("operational") or [])


def test_false_alarm_confidence_text_matches_its_score(diwali_rt):
    fa = diwali_rt[1]["root_causes"][0]
    assert "False-alarm heuristic" in fa["confidence_explanation"]


# --------------------------------------------------------------------- proof builder
def test_empty_production_defect_is_never_a_reproduction():
    rep = {"executed": True}
    outcome = {"faulty": dict(replay.CLEAN), "control": dict(replay.CLEAN)}
    reasons = proof.judge_outcome(rep, outcome, dict(replay.CLEAN))
    assert reasons and "no defect" in reasons[0]


class _FakeTb:
    def __init__(self, con):
        self.con = con

    def raw_value(self, q):
        return self.con.execute(q).fetchone()[0]

    def call(self, tool, **a):
        return "ev-0001", self.con.execute(a["query"]).fetchall()


def test_full_batch_observed_counts_unexpected_production_ids():
    con = duckdb.connect()
    con.execute("create table up as select 'E' || i as event_id, DATE '2026-12-20' as batch_date from range(5) t(i)")
    # E4 partially lost (dropped), and X9 appears downstream with no upstream row
    con.execute("create table dn as select event_id, batch_date from up where event_id <> 'E4' "
                "union all select 'X9', DATE '2026-12-20'")
    tb = _FakeTb(con)
    sample = "(select event_id, batch_date from up where batch_date = DATE '2026-12-20')"
    _, full = proof._observed(tb, sample, "dn", [], "2026-12-20", full_batch=True)
    assert full["lost"] == ["E4"] and full["extra"] == {"X9": 1}
    _, samp = proof._observed(tb, sample, "dn", [], "2026-12-20")
    assert samp["extra"] == {}
    # a replay that reproduces only the loss no longer matches the full batch
    faulty = replay.signature([f"E{i}" for i in range(5)], [f"E{i}" for i in range(4)])
    assert proof.judge_outcome({"executed": True}, {"faulty": faulty, "control": dict(replay.CLEAN)}, full)


def test_set_dependence_checked_on_the_parent_too():
    assert proof._set_dependent("select * from t qualify row_number() over (partition by a) = 1")
    assert not proof._set_dependent("select * from t where a > 1")


# --------------------------------------------------------------------- verifier
def _report(tmp_path, arts, aev="ev-0001", result=None):
    return {"root_causes": [{"id": "H1", "proof": {"reproduced": True, "artifacts": arts, "artifact_evidence": aev}}],
            "evidence": [{"id": "ev-0001", "tool": "artifact_hashes", "result": arts if result is None else result}]}


def test_full_bundle_verification(tmp_path):
    f = tmp_path / "proofs" / "a.txt"
    f.parent.mkdir()
    f.write_text("x")
    good = {"proofs/a.txt": hashlib.sha256(b"x").hexdigest()}
    assert verify_artifacts(_report(tmp_path, good), tmp_path) == []
    assert verify_artifacts(_report(tmp_path, good, aev="ev-0009"), tmp_path)
    assert verify_artifacts(_report(tmp_path, good, result={}), tmp_path)
    assert any("escapes" in p for p in verify_artifacts(_report(tmp_path, {"../x": "0"}), tmp_path))
    assert any("escapes" in p for p in verify_artifacts(_report(tmp_path, {"/etc/passwd": "0"}), tmp_path))
    (tmp_path / "proofs" / "l.txt").symlink_to(f)
    assert any("symlink" in p for p in verify_artifacts(_report(tmp_path, {"proofs/l.txt": good["proofs/a.txt"]}), tmp_path))
    f.write_text("y")
    assert any("mismatch" in p for p in verify_artifacts(_report(tmp_path, good), tmp_path))
    bare = {"root_causes": [{"id": "H1", "proof": {"reproduced": True}}], "evidence": []}
    assert verify_artifacts(bare, tmp_path)


# --------------------------------------------------------------------- masking
def test_masking_gaps():
    out = mask("postgres://admin:hunter2pw@db.internal:5432/x")
    assert "hunter2pw" not in out and "admin" not in out and "db.internal" in out
    assert mask(out) == out
    k = mask({9876543210: 1})
    assert 9876543210 not in k and all(str(x).startswith("[MOBILE#") for x in k)
    lo, up = mask("abcde1234f"), mask("ABCDE1234F")
    assert lo == up and lo.startswith("[PAN#")
    assert mask("29abcde1234f1z5").startswith("[GSTIN#")


# --------------------------------------------------------------------- python replay
def test_retrieved_python_not_executed_by_default(monkeypatch):
    monkeypatch.delenv("CHRONICLE_PYTHON_REPLAY", raising=False)
    r = replay.python_replay("def f(): pass", "def f(): pass", ["a"], 1, 1, 0)
    assert r["executed"] is False and "not executed by default" in r["sandbox"]


def test_failure_then_explicit_success_is_recovered_not_contradictory(diwali_rt, tmp_path):
    def mutate(work, _):
        logs = sorted((work / "logs").glob("run-*.jsonl"))
        with logs[-1].open("a") as f:
            for ts, line in (("00:31:00", {"level": "error", "stage": "fct", "event": "stage_failed", "attempt": 1}),
                             ("00:31:30", {"level": "info", "stage": "fct", "event": "write_complete", "attempt": 2})):
                f.write(json.dumps({"ts": f"2026-12-21T{ts}+05:30", "run_id": logs[-1].stem, **line}) + "\n")
    rep = _reinvestigate(diwali_rt, tmp_path, mutate)
    assert not any(o.get("kind") == "contradictory_terminal_state" for o in rep.get("operational") or [])
    assert any("recovered" in g["gap"] for g in rep.get("evidence_gaps") or [])
    assert rep["verdict"] == "false_alarm"


def test_oracle_needs_commit_and_stage_and_category():
    from bench.blind_benchmark import match_cause
    exp = {"fault": "branch_fault", "commit": "b61bd6dca283fc0027749dfbd83ba5ebe75b727b", "stage": "fct_cod_collections"}
    good = {"category": "code_change", "stage": "fct_cod_collections", "commit": exp["commit"]}
    assert match_cause(good, exp)
    assert not match_cause(dict(good, stage="fct_shipment_events"), exp)
    assert not match_cause(dict(good, category="tz_partition"), exp)


def test_full_batch_counts_rejection_only_ids():
    con = duckdb.connect()
    con.execute("create table up as select 'E' || i as event_id, DATE '2026-12-20' as batch_date from range(3) t(i)")
    con.execute("create table dn as select * from up")
    con.execute("create table rej as select 'R7' as event_id, DATE '2026-12-20' as batch_date")
    sample = "(select event_id, batch_date from up)"
    _, full = proof._observed(_FakeTb(con), sample, "dn", ["rej"], "2026-12-20", full_batch=True)
    assert full["extra"] == {"R7": 1}


def test_model_proposal_cannot_upgrade_an_observation_to_a_cause():
    from investigator import engine
    assert not engine.proposal_establishes_cause("post_ingest_mutation", [], 0)
    engine_h = [{"category": "source_under_delivery", "finding": 0, "establishes_cause": False}]
    assert not engine.proposal_establishes_cause("source_under_delivery", engine_h, 0)
    assert engine.proposal_establishes_cause("source_under_delivery", engine_h, 1)
    assert engine.proposal_establishes_cause("retry_replay_bug", engine_h, 0)


@pytest.mark.parametrize("sql,want", [
    ("select * from t where a > 1", "sample"),
    ("with x as (select * from t) select * from x where a > 1", "full_batch"),
    ("with x as (select * from t where a in (select a from t)) select * from x", "full_batch"),
    ("select * from t offset 5", "full_batch"),
    ("select * from t where random() < 0.5", "abstain"),
    ("select *, now() as at from t", "abstain"),
    ("select * from t qualify count(*) over () > 5", "full_batch"),
    ("select event_id, row_number() over (order by event_id) as rn from t", "full_batch"),
    ("select * from t where a in (select a from t where b > 1)", "full_batch"),
    ("select distinct * from t", "full_batch"),
    ("select * from t limit 5", "full_batch"),
    ("select t.* from t join u on t.a = u.a", "abstain"),
    ("select * from t where a in (select a from u)", "abstain"),
    ("select from where", "abstain"),
])
def test_replay_scope_from_parsed_sql(sql, want):
    assert proof.replay_scope(sql, "t")[0] == want


def test_model_cause_without_reproduction_stays_a_lead():
    from investigator import graph
    h = {"id": "ING-M1", "finding": 0, "source": "model", "category": "retry_replay_bug", "stage": "ingest",
         "statement": "x", "cites": [], "critic": [{"check": "viruddha", "name": "Contradicted", "result": "pass"}],
         "proof": {"reproduced": False, "limitations": []}}
    s = {"hypotheses": [h], "findings": [{"missing": 1, "duplicated": 0, "boundary": "b", "stage": "ingest",
                                          "evidence": ["ev-0001"]}]}
    try:
        graph.score(s)
    except (KeyError, TypeError):
        pass  # the rest of scoring needs a full state; the gate runs first
    assert h["establishes_cause"] is False
    assert any("not reproduced" in x for x in h["proof"]["limitations"])


def test_model_duplicate_of_engine_cause_is_corroboration_not_a_second_cause():
    from investigator import graph
    base = {"finding": 0, "category": "tz_partition", "commit": "abc1234def", "stage": "fct_shipment_events",
            "statement": "x", "cites": [], "critic": [{"check": "viruddha", "name": "Contradicted", "result": "pass"}]}
    eng = dict(base, id="FCT-H1", proof={"reproduced": True, "limitations": []})
    mod = dict(base, id="FCT-M1", source="model", proof={"reproduced": True, "limitations": []})
    s = {"hypotheses": [eng, mod], "findings": [{"missing": 1, "duplicated": 0, "boundary": "b",
                                                 "stage": "fct_shipment_events", "evidence": ["ev-0001"]}]}
    try:
        graph.score(s)
    except (KeyError, TypeError):
        pass
    assert mod["establishes_cause"] is False and mod["corroborates"] == "FCT-H1"
    assert eng.get("establishes_cause", True) is True

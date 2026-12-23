"""Tamper detection for a sealed report: hash-chained evidence + an envelope over the report body.

Builds a small EvidenceStore by hand (no platform build), seals a fake report, and checks that each
kind of after-the-fact edit is reported by verify_report().
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from investigator.evidence import EvidenceStore, record_sha256, seal, verify_report

REPO_ROOT = Path(__file__).resolve().parent.parent


def _store() -> EvidenceStore:
    s = EvidenceStore()
    s.record("reconcile", {"boundary": "ingest", "batch_date": "2026-12-20"}, "select ...",
             {"missing": 300, "duplicated": 300, "extra": 0}, "300 missing, 300 duplicated")
    s.record("runs", {"batch_date": "2026-12-20"}, "select * from ops.pipeline_runs",
             [{"run_id": "run-20261220-0030", "retries": 2}], "2 retries")
    s.record("git_changes", {"since": "a1", "until": "b2"}, "git log a1..b2",
             {"commits": [{"sha": "b2", "msg": "retry chunk"}]}, "1 commit")
    s.record("logs", {"run_id": "run-20261220-0030"}, "select ...", {"lines": ["retry offset 6000"]}, "1 retry line")
    return s


def _report() -> dict:
    return {
        "incident_id": "INC-20261220-test", "scenario": "test", "verdict": "incident",
        "alert": {"name": "missing_updates", "dataset": "fct_shipment_events", "batch_date": "2026-12-20"},
        "summary": "300 events missing and 300 duplicated at ingest [ev-0001], replayed by a retry [ev-0004].",
        "narrative": None,
        "findings": [{"boundary": "landing -> raw.ingested_events", "stage": "ingest", "missing": 300,
                      "duplicated": 300, "extra": 0, "first_violated": True, "evidence": ["ev-0001"]}],
        "root_causes": [{"id": "H1", "category": "retry_replay_bug", "stage": "ingest", "statement": "retry replays",
                         "confidence": 0.9, "supporting": ["ev-0002", "ev-0003"], "contradicting": [],
                         "critic": [{"check": "asiddha", "name": "unretrieved evidence", "result": "pass",
                                     "detail": "ok", "evidence": "ev-0003"}],
                         "proof": {"reproduced": True, "sql_evidence": "ev-0001", "sample_evidence": "ev-0004"},
                         "limitations": []}],
        "rejected_hypotheses": [{"id": "H2", "category": "timezone", "statement": "tz", "reason": "no skew",
                                 "critic": [{"check": "viruddha", "result": "fail", "evidence": "ev-0002"}]}],
        "stats": {"tool_calls": 4, "evidence_records": 4},
    }


@pytest.fixture
def sealed() -> dict:
    rep = seal(_report(), _store())
    # what a reader gets: the report as written to disk and read back
    return json.loads(json.dumps(rep, indent=2, default=str))


def _ev(rep: dict, ev_id: str) -> dict:
    return next(e for e in rep["evidence"] if e["id"] == ev_id)


def test_sealed_report_verifies(sealed):
    assert verify_report(sealed) == []
    env = sealed["envelope"]
    assert env["algorithm"] == "sha256" and len(env["sha256"]) == 64
    assert env["evidence_head"] == sealed["evidence"][-1]["sha256"]
    assert sealed["evidence"][0]["prev"] == "0" * 64
    assert all(sealed["evidence"][i]["prev"] == sealed["evidence"][i - 1]["sha256"] for i in range(1, 4))
    assert all("result" in e for e in sealed["evidence"])


def test_seal_returns_same_object_and_is_idempotent():
    s, rep = _store(), _report()
    out = seal(rep, s)
    assert out is rep
    first = rep["envelope"]["sha256"]
    seal(rep, s)
    assert rep["envelope"]["sha256"] == first and verify_report(rep) == []


def test_unsealed_report_is_a_problem():
    assert verify_report(_report())


def test_changed_result_detected(sealed):
    _ev(sealed, "ev-0002")["result"][0]["retries"] = 0
    problems = verify_report(sealed)
    assert any("ev-0002" in p for p in problems), problems


def test_changed_result_with_recomputed_record_hash_detected(sealed):
    # a forger who rehashes the edited record still breaks the next record's link and the envelope
    rec = _ev(sealed, "ev-0002")
    rec["result"][0]["retries"] = 0
    rec["sha256"] = record_sha256(rec)
    problems = verify_report(sealed)
    assert any("ev-0003" in p and "chain" in p for p in problems), problems
    assert any("envelope" in p for p in problems), problems


def test_changed_summary_of_record_detected(sealed):
    _ev(sealed, "ev-0003")["summary"] = "0 commits"
    assert any("ev-0003" in p for p in verify_report(sealed))


def test_changed_ts_of_record_detected(sealed):
    _ev(sealed, "ev-0001")["ts"] = "2026-12-21T00:00:00.000+00:00"
    assert any("ev-0001" in p for p in verify_report(sealed))


def test_deleted_record_detected(sealed):
    sealed["evidence"] = [e for e in sealed["evidence"] if e["id"] != "ev-0003"]
    problems = verify_report(sealed)
    assert problems
    assert any("ev-0003" in p for p in problems), problems  # cited but gone


def test_deleted_uncited_last_record_detected(sealed):
    rep = copy.deepcopy(sealed)
    rep["evidence"] = rep["evidence"][:-1]
    assert verify_report(rep)  # evidence head no longer matches the envelope


def test_reordered_records_detected(sealed):
    ev = sealed["evidence"]
    ev[1], ev[2] = ev[2], ev[1]
    problems = verify_report(sealed)
    assert any("chain" in p for p in problems), problems


def test_changed_finding_number_detected(sealed):
    sealed["findings"][0]["missing"] = 0
    assert any("envelope" in p for p in verify_report(sealed))


def test_citation_to_unknown_evidence_detected(sealed):
    sealed["root_causes"][0]["supporting"].append("ev-9999")
    problems = verify_report(sealed)
    assert any("ev-9999" in p for p in problems), problems


@pytest.mark.parametrize("where", ["critic", "sql_evidence", "finding", "rejected", "narrative"])
def test_unknown_citation_found_everywhere(where):
    rep = _report()
    if where == "critic":
        rep["root_causes"][0]["critic"][0]["evidence"] = "ev-0042"
    elif where == "sql_evidence":
        rep["root_causes"][0]["proof"]["sql_evidence"] = "ev-0042"
    elif where == "finding":
        rep["findings"][0]["evidence"] = ["ev-0042"]
    elif where == "rejected":
        rep["rejected_hypotheses"][0]["critic"][0]["evidence"] = "ev-0042"
    else:
        rep["narrative"] = "See [ev-0042]."
    seal(rep, _store())  # sealed with the bad citation: the envelope is valid, the citation isn't
    problems = verify_report(rep)
    assert problems and all("ev-0042" in p for p in problems), problems


def test_edited_summary_text_detected(sealed):
    sealed["summary"] = sealed["summary"].replace("300 events", "no events")
    assert any("envelope" in p for p in verify_report(sealed))


def test_edited_envelope_detected(sealed):
    sealed["envelope"]["sha256"] = hashlib.sha256(b"forged").hexdigest()
    assert any("envelope" in p for p in verify_report(sealed))


def test_verifier_does_not_remask(sealed):
    # masking happens before hashing; a report whose body carries a [MASKED] value still verifies
    assert verify_report(sealed) == []
    s = EvidenceStore()
    s.record("sql", {"query": "select consignee_mobile"}, "select consignee_mobile",
             [{"consignee_mobile": 9876543210}], "1 row")
    rep = seal({"summary": "1 row [ev-0001]", "findings": []}, s)
    assert re.fullmatch(r"\[MASKED#[a-p]{32}\]", rep["evidence"][0]["result"][0]["consignee_mobile"])
    assert verify_report(json.loads(json.dumps(rep))) == []


def test_non_string_keys_and_odd_types_roundtrip():
    import datetime as dt
    from decimal import Decimal
    s = EvidenceStore()
    s.record("sql", {}, "q", [{"d": dt.date(2026, 12, 20), "n": Decimal("1.50"), 10: "a", 2: "b"}], "odd")
    rep = seal({"summary": "[ev-0001]", "findings": [], "created": dt.datetime(2026, 12, 21)}, s)
    assert verify_report(json.loads(json.dumps(rep, default=str))) == []


def test_evidence_log_cross_check(tmp_path, sealed):
    s = EvidenceStore(tmp_path / "ev.jsonl")
    for e in _store().items.values():
        s.record(e.tool, e.args, e.query, e.result, e.summary)
    rep = json.loads(json.dumps(seal(_report(), s), default=str))
    assert verify_report(rep, evidence_log=tmp_path / "ev.jsonl") == []
    # an attacker who rewrites the whole report consistently (records, chain, envelope) is still
    # caught by the separately written evidence log
    forged = copy.deepcopy(rep)
    forged["evidence"][1]["result"][0]["retries"] = 0
    store2 = EvidenceStore()
    for e in forged["evidence"]:
        store2.record(e["tool"], e["args"], e["query"], e["result"], e["summary"])
    del forged["evidence"], forged["envelope"]
    forged = json.loads(json.dumps(seal(forged, store2), default=str))
    assert verify_report(forged) == []
    assert any("log" in p for p in verify_report(forged, evidence_log=tmp_path / "ev.jsonl"))


def test_evidence_log_payload_is_rehashed(tmp_path):
    """Editing a log record's content while keeping its stored sha256 must be caught, even when the
    report is edited the same way."""
    s = EvidenceStore(tmp_path / "ev.jsonl")
    for e in _store().items.values():
        s.record(e.tool, e.args, e.query, e.result, e.summary)
    rep = json.loads(json.dumps(seal(_report(), s), default=str))
    lines = (tmp_path / "ev.jsonl").read_text().splitlines()
    rec = json.loads(lines[0])
    rec["summary"] = "edited after the fact"
    lines[0] = json.dumps(rec)
    (tmp_path / "ev.jsonl").write_text("\n".join(lines) + "\n")
    problems = verify_report(rep, evidence_log=tmp_path / "ev.jsonl")
    assert any("does not match its own sha256" in p for p in problems)
    assert any("summary" in p and "differ" in p for p in problems)


def test_cli(tmp_path, sealed):
    good = tmp_path / "INC-good.json"
    good.write_text(json.dumps(sealed))
    bad_rep = copy.deepcopy(sealed)
    bad_rep["findings"][0]["duplicated"] = 0
    bad = tmp_path / "INC-bad.json"
    bad.write_text(json.dumps(bad_rep))
    script = REPO_ROOT / "scripts" / "verify_report.py"
    ok = subprocess.run([sys.executable, str(script), str(good)], capture_output=True, text=True)
    assert ok.returncode == 0 and "OK" in ok.stdout, ok.stdout + ok.stderr
    ko = subprocess.run([sys.executable, str(script), str(bad)], capture_output=True, text=True)
    assert ko.returncode == 1 and "envelope" in ko.stdout, ko.stdout + ko.stderr


def test_hero_report_verifies(hero_env):
    rt, incident_id, report = hero_env
    if "envelope" not in report:
        pytest.skip("report not sealed yet")
    assert verify_report(report) == []
    log = rt.root / "reports" / f"{incident_id}.evidence.jsonl"
    if log.exists():
        assert verify_report(report, evidence_log=log) == []

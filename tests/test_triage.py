"""Acceptance tests T1.1-T1.5: triage can never clear a failed, missing, empty or stale run."""
from __future__ import annotations

import json

import pytest

from investigator.graph import investigate
from chronicle_platform.runtime import Runtime
from chronicle_platform.scenarios import run_scenario


def _build(tmp_path_factory, name):
    rt = Runtime(tmp_path_factory.mktemp(name) / "rt")
    inc = run_scenario(name, seed=1, runtime=rt)
    assert isinstance(inc, str), f"monitor raised no alert for {name}"
    return rt, json.loads((rt.root / "reports" / f"{inc}.json").read_text())


@pytest.fixture(scope="module")
def dbt_failure(tmp_path_factory):
    return _build(tmp_path_factory, "dbt_failure")


@pytest.fixture(scope="module")
def missing_run(tmp_path_factory):
    return _build(tmp_path_factory, "missing_run")


@pytest.fixture(scope="module")
def empty_batch(tmp_path_factory):
    return _build(tmp_path_factory, "empty_batch")


@pytest.fixture(scope="module")
def diwali(tmp_path_factory):
    return _build(tmp_path_factory, "diwali")


def _cites(report, ev):
    return any(ev in json.dumps(i) for i in report["operational"])


def test_t1_1_failed_run_is_an_operational_incident(dbt_failure):
    _, r = dbt_failure
    assert r["verdict"] == "incident"
    assert r["domain"] == "operational"
    assert r["severity"] in ("high", "critical")
    failed = [i for i in r["operational"] if i["kind"] == "pipeline_run_failed"]
    assert failed and failed[0]["evidence"], "the failed run must be cited"
    ids = {e["id"] for e in r["evidence"]}
    assert all(e in ids for e in failed[0]["evidence"])
    assert "cod_amount" in failed[0]["statement"], "the dbt error should be quoted"


def test_t1_2_missing_run_is_never_cleared(missing_run):
    _, r = missing_run
    assert r["verdict"] == "insufficient_evidence"
    assert any("no pipeline run" in g["gap"] for g in r["evidence_gaps"])


def test_t1_3_empty_batch_is_not_a_false_alarm(empty_batch):
    _, r = empty_batch
    assert r["verdict"] != "false_alarm"
    assert r["domain"] == "source"
    assert any(i["kind"] == "empty_batch" for i in r["operational"])


def test_t1_4_missing_telemetry_blocks_a_false_alarm(diwali):
    rt, r = diwali
    run_log = rt.logs / "run-20261108-0030.jsonl"
    assert run_log.exists()
    run_log.unlink()
    r2 = investigate(r["alert"], runtime_root=rt.root, label="diwali-nolog")
    assert r2["verdict"] == "insufficient_evidence"
    assert any("no log lines" in g["gap"] for g in r2["evidence_gaps"])


def test_t1_5_genuine_festive_spike_is_still_a_false_alarm(diwali):
    _, r = diwali
    assert r["verdict"] == "false_alarm"
    assert r["domain"] == "volume"
    assert r["evidence_gaps"] == []


@pytest.mark.parametrize("fixture", ["dbt_failure", "missing_run", "empty_batch", "diwali"])
def test_every_report_has_domain_severity_and_gaps(fixture, request):
    _, r = request.getfixturevalue(fixture)
    assert r["domain"] and r["severity"] and isinstance(r["evidence_gaps"], list)

"""Small independent source-failure fixtures; no dbt build or external provider."""
import hashlib
import json
import subprocess

import duckdb
import pytest

from investigator.evidence import verify_report
from investigator.graph import investigate
from investigator.llm import LLM
from investigator.tools import Toolbox, ToolError
from remediation import package

DAY = "2026-12-20"
PREV = "2026-12-19"
ALERT = {"batch_date": DAY, "name": "volume_anomaly", "dataset": "fct_shipment_events", "message": "synthetic volume alert"}
INPUTS = ("warehouse.duckdb", "dbt_target", "landing", "logs", "iam", "refdata", "pipeline_repo")


def _fingerprint(root):
    """Compare only original source files, never the investigator's output dirs."""
    out = {}
    for name in INPUTS:
        path = root / name
        files = [path] if path.is_file() else list(path.rglob("*")) if path.is_dir() else []
        for f in sorted(files):
            if f.is_file():
                out[f.relative_to(root).as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for key in ("CHRONICLE_LLM_BASE_URL", "CHRONICLE_LLM_API_KEY", "CHRONICLE_LLM_MODEL", "CHRONICLE_PYTHON_REPLAY"):
        monkeypatch.delenv(key, raising=False)


def _source(root, days=None):
    days = days if days is not None else {DAY: 0}
    git = root / "pipeline_repo"
    (git / "dbt/models").mkdir(parents=True)
    (git / "config.yaml").write_text("contracts:\n  ingest:\n    upstream: landing.events\n    target: raw.ingested_events\n    event_key: event_id\n    cardinality: one_to_one\n  \nstage_files:\n  ingest: [ingest.py]\n")
    (git / "dbt/models/schema.yml").write_text("models:\n  - name: fct_shipment_events\n    meta:\n      chronicle:\n        upstream: raw.ingested_events\n        event_key: event_id\n        cardinality: one_to_one\n")
    subprocess.run(["git", "-C", str(git), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(git), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(git), "-c", "user.name=Synthetic QA", "-c", "user.email=qa@example.invalid",
                    "commit", "-qm", "test fixture"], check=True)
    sha = subprocess.check_output(["git", "-C", str(git), "rev-parse", "HEAD"], text=True).strip()
    con = duckdb.connect(str(root / "warehouse.duckdb"))
    con.execute("create schema raw; create schema ops; create schema ref")
    con.execute("create table raw.ingested_events(event_id varchar, batch_date date, region varchar)")
    con.execute("create table main.fct_shipment_events(event_id varchar, batch_date date, region varchar)")
    con.execute("create table ref.holidays(holiday_date date, name varchar)")
    con.execute("""create table ops.pipeline_runs(run_id varchar, batch_date date, started_at timestamp,
                 finished_at timestamp, git_sha varchar, config_version int, rows_landed int, rows_ingested int,
                 retries int, warnings int, status varchar)""")
    (root / "dbt_target").mkdir(); (root / "dbt_target/manifest.json").write_text("{}")
    for folder, name in (("iam", "audit.jsonl"), ("refdata", "versions.jsonl")):
        (root / folder).mkdir(); (root / folder / name).write_text("")
    (root / "logs").mkdir()
    for day, count in days.items():
        landing = root / "landing" / day
        landing.mkdir(parents=True)
        (landing / "manifest.json").write_text(json.dumps({"batch_date": day, "total_events": count,
                                                          "shipments": count, "regions": {"south": count} if count else {}}))
        con.execute("insert into ops.pipeline_runs values (?, ?, ?, ?, ?, 1, ?, ?, 0, 0, 'success')",
                    [f"run-{day}", day, f"{day} 00:00:00", f"{day} 00:01:00", sha, count, count])
        if count:
            rows = [{"event_id": f"ev-{day}-{i}", "region": "south"} for i in range(count)]
            (landing / "south").mkdir()
            (landing / "south/part-1.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            for row in rows:
                for rel in ("raw.ingested_events", "main.fct_shipment_events"):
                    con.execute(f"insert into {rel} values (?, ?, ?)", [row["event_id"], day, "south"])
        rec = {"ts": f"{day}T00:01:00Z", "level": "info", "run_id": f"run-{day}", "stage": "ingest", "event": "write_complete"}
        (root / "logs" / f"{day}.jsonl").write_text(json.dumps(rec) + "\n")
    con.close()


def _report(root, expected):
    before = _fingerprint(root)
    r = investigate(dict(ALERT), root, label="malformed")
    assert r["verdict"] == expected
    assert _fingerprint(root) == before
    path = root / "reports" / f"{r['incident_id']}.json"
    persisted = json.loads(path.read_text())
    assert verify_report(persisted, evidence_log=path.with_suffix(".evidence.jsonl")) == []
    review = package.build(path, root)
    assert package.verify(review, root) == review
    assert review["gate"] == {"human_decision_required": True, "execution_enabled": False}
    return r, review


def _abstention(root, stage, failure):
    r, review = _report(root, "insufficient_evidence")
    assert not r["root_causes"] and not review["recommendations"]
    assert review["status"] == "insufficient_evidence"
    assert r["stats"]["llm_calls"] == 0
    assert any(e["tool"] == "investigation_evidence_gap" and e["args"] == {"stage": stage}
               and e["result"] == {"failure_type": failure, "completed": False} for e in r["evidence"])
    assert r["evidence_gaps"] and stage in r["summary"]
    return r


def test_missing_warehouse_seals_abstention(tmp_path, monkeypatch):
    # Even if a model is configured, no failure narrative may send a provider call.
    monkeypatch.setenv("CHRONICLE_LLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setattr(LLM, "narrative", lambda *a: pytest.fail("model called on structural failure"))
    r = _abstention(tmp_path, "snapshot", "FileNotFoundError")
    assert r["stats"]["tool_calls"] == 0


def test_malformed_landing_seals_abstention(tmp_path):
    _source(tmp_path, {DAY: 1})
    (tmp_path / "landing" / DAY / "south/part-1.jsonl").write_text("{not-json}\n")
    _abstention(tmp_path, "snapshot", "JSONDecodeError")


def test_empty_landing_is_observed_zero_not_missing_schema(tmp_path):
    _source(tmp_path)
    r, review = _report(tmp_path, "incident")
    assert any(x["kind"] == "empty_batch" for x in r["operational"])
    assert not r["root_causes"] and not review["recommendations"]
    assert not any(e["tool"] == "investigation_evidence_gap" for e in r["evidence"])


def test_missing_runs_tool_seals_gap_without_raw_error_text(tmp_path, monkeypatch):
    _source(tmp_path, {DAY: 1})
    def fail(*a, **k):
        raise ToolError("PRIVATE_FIXTURE_SENTINEL_SHOULD_NOT_LEAK")
    monkeypatch.setattr(Toolbox, "_t_runs", fail)
    r = _abstention(tmp_path, "reconcile", "ToolError")
    assert "PRIVATE_FIXTURE_SENTINEL" not in json.dumps(r)


def test_operational_tool_failure_preserves_prior_evidence(tmp_path, monkeypatch):
    _source(tmp_path, {DAY: 1})
    def fail(*a, **k):
        raise ToolError("PRIVATE_FIXTURE_SENTINEL_SHOULD_NOT_LEAK")
    monkeypatch.setattr(Toolbox, "_t_logs", fail)
    r = _abstention(tmp_path, "operational", "ToolError")
    assert len(r["evidence"]) > 1
    assert "PRIVATE_FIXTURE_SENTINEL" not in json.dumps(r)


def test_malformed_run_log_is_gap_not_false_alarm(tmp_path):
    _source(tmp_path, {PREV: 1, DAY: 3})
    with (tmp_path / "logs" / f"{DAY}.jsonl").open("a") as f:
        f.write("{invalid-json}\n")
    r, review = _report(tmp_path, "insufficient_evidence")
    assert not r["root_causes"] and not review["recommendations"]
    assert any("malformed run-log" in g["gap"] for g in r["evidence_gaps"])
    assert any(e["tool"] == "logs" and e["result"]["malformed_log_lines"] == 1 for e in r["evidence"])


def test_valid_volume_spike_still_clears(tmp_path):
    _source(tmp_path, {PREV: 1, DAY: 3})
    r, review = _report(tmp_path, "false_alarm")
    assert review["status"] == "no_change" and not review["recommendations"]
    assert not any(e["tool"] == "investigation_evidence_gap" for e in r["evidence"])

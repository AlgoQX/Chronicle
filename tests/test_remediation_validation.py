import copy
import json
import shutil
from pathlib import Path

import pytest

from remediation import validation
from remediation.planner import recommend

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
ARCHIVED = Path(__file__).resolve().parent / "fixtures" / "archived_examples"


def load_example(name, tmp_path, *, archived=False):
    root = tmp_path / name
    shutil.copytree((ARCHIVED if archived else EXAMPLES) / name, root)
    report = json.loads(next((root / "reports").glob("*.json")).read_text())
    plans = recommend(report)["recommendations"]
    return root, report, plans


def test_actual_sealed_sql_control_validates_without_writing(tmp_path):
    root, report, plans = load_example("novel_stg", tmp_path)
    rec = next(r for r in plans if r["change_type"] == "code_revision")
    before = validation._inventory(root)
    out = validation.validate_recommendation(report, rec, root)
    assert out["status"] == "validated", out
    assert out["method"] == "sealed_masked_witness_sql_replay"
    assert out["source_unchanged"] is True
    assert validation._inventory(root) == before
    checks = {x["name"]: x["status"] for x in out["checks"]}
    assert checks["faulty_observed_signature"] == checks["candidate_control_contract"] == "pass"


def test_tampered_artifact_fails_closed(tmp_path, monkeypatch):
    root, report, plans = load_example("novel_stg", tmp_path, archived=True)
    rec = next(r for r in plans if r["change_type"] == "code_revision")
    proof = report["root_causes"][0]["proof"]
    p = root / proof["test_path"]
    p.write_bytes(p.read_bytes() + b"\n# tampered\n")
    monkeypatch.setattr(validation.replay, "sql_replay", lambda *a, **kw: pytest.fail("replayed tampered proof"))
    out = validation.validate_recommendation(report, rec, root)
    assert out["status"] == "blocked"
    assert any(x["name"] == "artifact_integrity" and x["status"] == "fail" for x in out["checks"])


def test_unsealed_and_forged_recommendation_fail_closed(tmp_path, monkeypatch):
    root, report, plans = load_example("novel_stg", tmp_path, archived=True)
    rec = next(r for r in plans if r["change_type"] == "code_revision")
    monkeypatch.setattr(validation.replay, "sql_replay", lambda *a, **kw: pytest.fail("replayed unbound proposal"))
    changed = copy.deepcopy(report)
    changed.pop("envelope")
    assert validation.validate_recommendation(changed, rec, root)["status"] == "blocked"
    changed = copy.deepcopy(rec)
    changed["proposed_action"] = "unbound action"
    assert validation.validate_recommendation(report, changed, root)["status"] == "blocked"


def test_missing_log_fails_closed(tmp_path):
    root, report, plans = load_example("novel_stg", tmp_path, archived=True)
    next((root / "reports").glob("*.jsonl")).unlink()
    assert validation.validate_recommendation(report, plans[0], root)["status"] == "blocked"


def test_hero_never_executes_retrieved_python(tmp_path, monkeypatch):
    root, report, plans = load_example("hero", tmp_path)
    monkeypatch.setattr(validation.replay, "sql_replay", lambda *a, **kw: pytest.fail("SQL replay unexpected"))
    monkeypatch.setattr(validation.replay, "python_replay", lambda *a, **kw: pytest.fail("Python replay forbidden"))
    assert plans
    for rec in plans:
        out = validation.validate_recommendation(report, rec, root)
        assert out["status"] in {"needs_review", "blocked", "not_applicable"}
        assert out["source_unchanged"] is True


@pytest.mark.parametrize("sql", [
    "SELECT * FROM data; SELECT * FROM data",
    "SELECT * FROM read_csv('/tmp/data')",
    "SELECT * FROM data WHERE random() > 0",
    "SELECT * FROM another",
    "SELECT * FROM data JOIN another ON data.event_id=another.event_id",
    "SELECT event_id FROM data LIMIT 1",
    "SELECT dangerous(event_id) FROM data",
])
def test_unsafe_sql_rejected(sql):
    assert not validation._safe_sql(sql, "data")


def test_literal_parser_does_not_execute_calls():
    with pytest.raises(ValueError):
        validation._literal_spec(b'SAMPLE = forbidden_call()')


def test_source_mutation_during_replay_blocks(tmp_path, monkeypatch):
    root, report, plans = load_example("novel_stg", tmp_path, archived=True)
    rec = next(r for r in plans if r["change_type"] == "code_revision")
    original = validation.replay.sql_replay
    def change_source(*a, **kw):
        (root / "changed.txt").write_text("synthetic change")
        return original(*a, **kw)
    monkeypatch.setattr(validation.replay, "sql_replay", change_source)
    out = validation.validate_recommendation(report, rec, root)
    assert out["status"] == "blocked"
    assert out["source_unchanged"] is False


@pytest.mark.parametrize("offset", ["interval 0 minute", "interval 330 minute",
                                    "interval '330' minute", "interval 1440 minute"])
def test_bounded_literal_minute_offset_is_row_local(offset):
    sql = f"SELECT event_id, cast(event_ts + {offset} as date) AS event_date FROM data"
    assert validation._safe_sql(sql, "data")


@pytest.mark.parametrize("offset", [
    "interval (weight_kg) minute", "interval (1 + 2) minute",
    "interval -330 minute", "interval 1.5 minute", "interval 1441 minute",
    "interval 999999999 minute", "interval 330 second", "interval 1 day",
    "interval '330 minutes'", "interval '330' invalid",
    "interval '330' minute to second", "interval '1e3' minute",
    "interval (random()) minute", "interval '330 minute; DROP TABLE data'",
])
def test_computed_unbounded_or_wrong_unit_interval_rejected(offset):
    assert not validation._safe_sql(f"SELECT event_id, event_ts + {offset} FROM data", "data")


def test_literal_interval_does_not_widen_other_sql_nodes():
    assert not validation._safe_sql("SELECT interval 330 minute FROM data", "data")
    assert not validation._safe_sql("SELECT event_id FROM data WHERE event_ts + interval 330 minute > now()", "data")
    assert not validation._safe_sql("SELECT event_id FROM data; SELECT event_ts + interval 330 minute FROM data", "data")

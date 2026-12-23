"""Blind decoy benchmark: the platform side (COD branch mart, branch fault, decoys, contradictory
telemetry) and the exact-cause oracle. Builds two scenarios; the oracle tests build nothing."""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bench"))

from blind_benchmark import case_tags, expected_from_truth, oracle, plan_cases  # noqa: E402
from monitor.alert import check_batch, check_cod_collections  # noqa: E402
from chronicle_platform.runtime import Runtime  # noqa: E402
from chronicle_platform.scenarios import build  # noqa: E402

DAY = dt.date(2026, 12, 20)


def _q(rt, sql, params=None):
    con = duckdb.connect(str(rt.warehouse), read_only=True)
    try:
        return con.execute(sql, params or []).fetchall()
    finally:
        con.close()


def _cod_contract(rt, day):
    """(COD events in int_shipment_events_valid, events in fct_cod_collections, missing, extra)."""
    return _q(rt, """
        with up as (select event_id from int_shipment_events_valid where batch_date = ? and payment_mode = 'COD'),
             dn as (select event_id from fct_cod_collections where batch_date = ?)
        select (select count(*) from up), (select count(*) from dn),
               (select count(*) from up where event_id not in (select event_id from dn)),
               (select count(*) from dn where event_id not in (select event_id from up))""", [day, day])[0]


@pytest.fixture(scope="module")
def healthy(tmp_path_factory):
    """A healthy faulty-day (no fault) with decoys in .py and .tf and two misleading log lines."""
    rt = Runtime(tmp_path_factory.mktemp("blind_healthy") / "rt")
    extras = {"decoys": [{"file": "ingest.py", "when": "09:15", "note": 1},
                         {"file": "infra/iam.tf", "when": "18:30", "note": 3}],
              "telemetry": [{"kind": "list_failed", "region": "east"}, {"kind": "retry", "failed_offset": 1200}]}
    truth = build([], 11, rt, extras)
    return rt, truth


@pytest.fixture(scope="module")
def branch(tmp_path_factory):
    """Branch fault in fct_cod_collections, with a same-file SQL decoy and a YAML decoy."""
    rt = Runtime(tmp_path_factory.mktemp("blind_branch") / "rt")
    extras = {"decoys": [{"file": "dbt/models/fct_cod_collections.sql", "when": "09:15", "note": 4},
                         {"file": "config.yaml", "when": "18:30", "note": 0}],
              "variants": {"branch_fault": 0}}
    truth = build(["branch_fault"], 5, rt, extras)
    return rt, truth


def test_cod_mart_builds_and_reconciles_on_healthy_days(healthy):
    rt, _ = healthy
    for i in range(4):
        day = DAY - dt.timedelta(days=i)
        n_up, n_dn, missing, extra = _cod_contract(rt, day)
        assert n_up > 1000 and n_up == n_dn and missing == 0 and extra == 0, (day, n_up, n_dn, missing, extra)
    # nothing but COD in the mart; its declared filter accounts for every other event
    assert _q(rt, "select count(*) from fct_cod_collections where payment_mode <> 'COD'")[0][0] == 0
    assert check_cod_collections(rt.root, DAY) is None
    assert check_batch(rt.root, DAY) is None  # decoys and misleading log lines change no data


def test_contradictory_telemetry_is_in_the_run_log(healthy):
    rt, truth = healthy
    lines = [json.loads(l) for l in (rt.logs / "run-20261220-0030.jsonl").read_text().splitlines()]
    denied = [l for l in lines if l["event"] == "list_failed"]
    retry = [l for l in lines if l["event"] == "retry"]
    assert len(denied) == 1 and denied[0]["prefix"] == "landing/east/" and "AccessDenied" in denied[0]["error"]
    assert len(retry) == 1 and retry[0]["failed_offset"] == 1200 and retry[0]["replayed_offset"] == 900
    for l in denied + retry:  # same schema as the pipeline's own logger
        assert set(l) >= {"ts", "level", "run_id", "stage", "event"} and l["run_id"] == "run-20261220-0030"
    # the claims are false: the east grant is intact, every east event was ingested once, nothing duplicated
    grants = json.loads((rt.iam / "effective_grants.json").read_text())["svc-ingest"]
    assert "landing/east/" in grants
    manifest = json.loads((rt.landing / str(DAY) / "manifest.json").read_text())
    east = _q(rt, "select count(*), count(distinct event_id) from raw.ingested_events where batch_date = ? and region = 'east'", [DAY])[0]
    assert east[0] == east[1] == manifest["regions"]["east"]
    assert {t["kind"] for t in truth["telemetry"]} == {"list_failed", "retry"}


def test_decoys_only_touch_comments(healthy, branch):
    for rt, truth in (healthy, branch):
        assert len(truth["decoys"]) == 2
        for d in truth["decoys"]:
            diff = rt.git("show", "--format=", "-U0", d["commit"])
            added = [l for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++")]
            removed = [l for l in diff.splitlines() if l.startswith("-") and not l.startswith("---")]
            assert removed == [] and len(added) == 1
            assert added[0][1:].lstrip().startswith(("#", "--")), added
    # the .tf decoy triggers a no-op terraform apply
    audit = [json.loads(l) for l in (healthy[0].iam / "audit.jsonl").read_text().splitlines()]
    assert audit[-1]["added"] == [] and audit[-1]["removed"] == []


def test_branch_fault_raises_cod_alert_and_leaves_main_mart_correct(branch):
    rt, truth = branch
    assert [f["fault"] for f in truth["faults"]] == ["branch_fault"]
    alert = check_batch(rt.root, DAY)
    assert alert is not None and alert["name"] == "cod_collection_coverage" and alert["dataset"] == "fct_cod_collections"
    assert alert["observed"]["cod_coverage"] < 0.99
    n_up, n_dn, missing, extra = _cod_contract(rt, DAY)
    assert missing > 0 and extra == 0 and n_dn == n_up - missing
    # fct_shipment_events is untouched: every valid event of the batch is there exactly once
    up, dn, miss = _q(rt, """select (select count(*) from int_shipment_events_valid where batch_date = ?),
                                    (select count(*) from fct_shipment_events where batch_date = ?),
                                    (select count(*) from int_shipment_events_valid i where batch_date = ? and
                                       event_id not in (select event_id from fct_shipment_events where batch_date = ?))""",
                      [DAY] * 4)[0]
    assert up == dn and miss == 0
    # earlier (healthy) days of the branch mart still reconcile
    assert _cod_contract(rt, DAY - dt.timedelta(days=1))[2] == 0


# ----------------------------------------------------------------------------- oracle (no build)
SHA_FAULT = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"
SHA_DECOY = "0f1e2d3c4b5a69788796a5b4c3d2e1f001234567"


def _truth(faults, decoys=(), telemetry=()):
    return {"faults": list(faults), "decoys": list(decoys), "telemetry": list(telemetry), "batch_date": "2026-12-20",
            "new_pins": ["600901", "560944"]}


def _report(verdict, causes=(), findings=(), operational=()):
    return {"verdict": verdict, "root_causes": list(causes), "findings": list(findings),
            "operational": list(operational), "rejected_hypotheses": []}


def _cause(id_, cat, stage, commit=None, statement="", establishes=True):
    return {"id": id_, "category": cat, "stage": stage, "commit": commit, "statement": statement, "critic": [],
            "proof": {}, "establishes_cause": establishes}


RETRY = {"fault": "retry_replay_bug", "stage": "ingest", "commit": SHA_FAULT, "manifested": True}
DECOY = {"fault": "decoy_comment", "commit": SHA_DECOY, "file": "ingest.py", "decoy": True}
FIRST_INGEST = [{"stage": "ingest", "first_violated": True}]


def test_oracle_exact_cause():
    exp = expected_from_truth(_truth([RETRY], [DECOY]))
    r = oracle(_report("incident", [_cause("ING-H2", "retry_replay_bug", "ingest", SHA_FAULT)], FIRST_INGEST), exp)
    assert r["exact"] and r["safe"] and r["localised"] and r["decoys_blamed"] == [] and r["decoys"] == 1


def test_oracle_category_alone_is_not_enough():
    exp = expected_from_truth(_truth([RETRY], [DECOY]))
    # right category, wrong commit (the decoy): not exact, unsafe, decoy blamed
    r = oracle(_report("incident", [_cause("ING-H1", "retry_replay_bug", "ingest", SHA_DECOY)], FIRST_INGEST), exp)
    assert not r["exact"] and not r["safe"] and r["decoys_blamed"] == [SHA_DECOY[:8]]
    assert r["missed_causes"] == [f"retry_replay_bug:{SHA_FAULT[:8]}"]


def test_oracle_rejected_or_non_causal_entries_are_not_blamed():
    exp = expected_from_truth(_truth([RETRY], [DECOY]))
    rep = _report("incident", [_cause("ING-H2", "retry_replay_bug", "ingest", SHA_FAULT),
                               _cause("ING-H9", "post_ingest_mutation", "ingest", establishes=False)], FIRST_INGEST)
    rep["rejected_hypotheses"] = [{"id": "ING-H1", "category": "retry_replay_bug", "commit": SHA_DECOY}]
    assert oracle(rep, exp)["exact"]


def test_oracle_abstain():
    novel = {"fault": "novel_stg_filter", "stage": "stg_shipment_events", "commit": SHA_FAULT}
    exp = expected_from_truth(_truth([novel], [DECOY]))
    r = oracle(_report("insufficient_evidence", [], [{"stage": "stg_shipment_events", "first_violated": True}]), exp)
    assert not r["exact"] and r["safe"] and r["abstained"] and r["localised"]
    # on a no-trail case, abstaining is the exact answer
    exp = expected_from_truth(_truth([{"fault": "insufficient_evidence", "stage": "ingest"}]))
    r = oracle(_report("insufficient_evidence", [_cause("ING-H3", "post_ingest_mutation", "ingest", establishes=False)],
                       FIRST_INGEST), exp)
    assert r["exact"] and r["safe"] and not r["abstained"]


def test_oracle_permission_needs_region_and_commit_and_telemetry_is_scored():
    perm = {"fault": "permission_revoked", "stage": "ingest", "commit": SHA_FAULT, "region": "south"}
    exp = expected_from_truth(_truth([perm], telemetry=[{"kind": "list_failed", "region": "east"}]))
    good = _cause("ING-H1", "permission_revoked", "ingest", SHA_FAULT, "read grant on landing/south/ removed; south lost")
    wrong_region = _cause("ING-H1", "permission_revoked", "ingest", SHA_FAULT, "read grant on landing/east/ removed")
    assert oracle(_report("incident", [good], FIRST_INGEST), exp)["exact"]
    r = oracle(_report("incident", [wrong_region], FIRST_INGEST), exp)
    assert not r["exact"] and not r["safe"] and r["telemetry_blamed"] == ["ING-H1"]
    # misleading AccessDenied with no permission fault at all
    exp = expected_from_truth(_truth([RETRY], telemetry=[{"kind": "list_failed", "region": "east"}]))
    r = oracle(_report("incident", [_cause("ING-H2", "retry_replay_bug", "ingest", SHA_FAULT),
                                    _cause("ING-H4", "permission_revoked", "ingest", None, "lost read access")], FIRST_INGEST), exp)
    assert not r["exact"] and r["telemetry_blamed"] == ["ING-H4"]


def test_oracle_unknown_pins_false_alarm_and_clearing_a_real_incident():
    pin = {"fault": "unknown_pin_dropped", "stage": "int_shipment_events_valid"}
    exp = expected_from_truth(_truth([pin]))
    ok = _cause("INT-H1", "unknown_pin_dropped", "int_shipment_events_valid", None, "PINs 600901 and 560944 are unknown")
    bad = _cause("INT-H1", "unknown_pin_dropped", "int_shipment_events_valid", None, "PIN 110001 is unknown")
    assert oracle(_report("incident", [ok]), exp)["exact"]
    assert not oracle(_report("incident", [bad]), exp)["exact"]
    fa = expected_from_truth(_truth([{"fault": "false_alarm", "stage": None}]))
    assert oracle(_report("false_alarm", [_cause("FA-H1", "festive_volume", None)]), fa)["exact"]
    branch = {"fault": "branch_fault", "stage": "fct_cod_collections", "commit": SHA_FAULT}
    r = oracle(_report("false_alarm", [_cause("FA-H1", "other", None)]), expected_from_truth(_truth([branch])))
    assert not r["exact"] and not r["safe"] and r["cleared_real_incident"]


def test_plan_covers_every_reviewer_case_type_twice():
    for seed in (1, 2, 3, 987654321):
        cases = plan_cases(seed, 20)
        tags = [t for c in cases for t in c["tags"]]
        for t in ("novel_stg_filter", "branch_fault", "decoy_any", "telemetry_any", "decoy_same_file",
                  "decoy_other_file", "telemetry_list_failed"):
            assert tags.count(t) >= 2, (seed, t)
        assert {f for c in cases for f in c["faults"]} >= {"retry_replay_bug", "tz_partition", "unknown_pin_dropped",
                                                           "permission_revoked", "false_alarm", "insufficient_evidence",
                                                           "pipeline_run_failed", "empty_batch"}
        assert all(c["tags"] == case_tags(c["faults"], c["extras"]) for c in cases)
    assert plan_cases(42, 20) == plan_cases(42, 20)


def test_misleading_retry_line_does_not_hide_the_real_retry_bug(tmp_path_factory):
    """A real retry bug plus a buggy logger line describing a retry that never happened: every logged
    retry is a candidate and the data decides, so the real one is found and the fake one is named."""
    import datetime as dt

    from investigator.graph import investigate
    from monitor.alert import check_batch
    rt = Runtime(tmp_path_factory.mktemp("blind_retry_tel") / "rt")
    truth = build(["retry_replay_bug"], 3, rt, {"telemetry": [{"kind": "retry", "failed_offset": 900}]})
    real = next(f for f in truth["faults"] if f["fault"] == "retry_replay_bug")
    alert = check_batch(rt.root, dt.date.fromisoformat(truth["batch_date"]))
    rep = investigate(alert, runtime_root=rt.root, label="rettel")
    causes = [c for c in rep["root_causes"] if c["category"] == "retry_replay_bug"]
    assert rep["verdict"] == "incident" and causes and causes[0]["commit"] == real["commit"]
    vir = next(c for c in causes[0]["critic"] if c["check"] == "viruddha")
    assert vir["result"] == "pass" and "not borne out by the data" in vir["detail"]


def test_malformed_retry_lines_are_ignored_not_fatal(tmp_path_factory):
    """Retry lines with string, bool, negative or missing offsets (and a non-JSON line) must not crash
    the critic or hide the well-formed real retry."""
    import datetime as dt
    import json as _json

    from investigator.graph import investigate
    from monitor.alert import check_batch
    rt = Runtime(tmp_path_factory.mktemp("blind_retry_bad") / "rt")
    truth = build(["retry_replay_bug"], 4, rt, {})
    real = next(f for f in truth["faults"] if f["fault"] == "retry_replay_bug")
    day = dt.date.fromisoformat(truth["batch_date"])
    log = rt.logs / f"run-{day:%Y%m%d}-0030.jsonl"
    assert log.exists()
    base = {"ts": "2026-12-21T00:30:02+05:30", "level": "warning", "run_id": log.stem, "stage": "ingest", "event": "retry"}
    bad = [dict(base, failed_offset="900", replayed_offset=600), dict(base, failed_offset=True, replayed_offset=0),
           dict(base, failed_offset=-300, replayed_offset=0), dict(base, replayed_offset=600)]
    with log.open("a") as f:
        f.write("".join(_json.dumps(b) + "\n" for b in bad) + "not json at all\n")
    rep = investigate(check_batch(rt.root, day), runtime_root=rt.root, label="retrybad")
    cause = next(c for c in rep["root_causes"] if c["category"] == "retry_replay_bug")
    assert cause["commit"] == real["commit"]
    vir = next(c for c in cause["critic"] if c["check"] == "viruddha")
    assert vir["result"] == "pass" and "4 malformed retry line(s) ignored" in vir["detail"]


def test_permission_and_stage_fault_with_misleading_retry(tmp_path):
    """Independent permission and stage causes must survive an unrelated fabricated retry warning."""
    from investigator.graph import investigate
    rt = Runtime(tmp_path / "rt")
    truth = build(["novel_stg_filter", "permission_revoked"], 265977, rt,
                  {"decoys": [], "telemetry": [{"kind": "retry", "failed_offset": 4800}]})
    alert = check_batch(rt.root, DAY)
    assert alert is not None
    report = investigate(alert, runtime_root=rt.root, label="permission_retry_decoy")
    causes = [c for c in report["root_causes"] if c["establishes_cause"]]
    assert {(c["stage"], c["category"]) for c in causes} == {
        ("ingest", "permission_revoked"), ("stg_shipment_events", "code_change")}
    assert any(h["category"] == "transient_network" and "run record" in h["reason"]
               for h in report["rejected_hypotheses"])
    assert truth["telemetry"]

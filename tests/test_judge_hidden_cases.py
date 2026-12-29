"""Adversarial, low-cost contracts and telemetry regressions."""
from __future__ import annotations

import duckdb
import pytest

from investigator import graph, engine
from investigator.evidence import EvidenceStore
from investigator.tools import Toolbox, ToolError

DAY = "2026-12-20"

class Box(Toolbox):
    def __init__(self, con):
        self.con = con
        self.store = EvidenceStore()
        self.calls = 0
        self._contracts_sha = "a" * 40
        self.b = dict(name="x", stage="x", upstream="main.u", downstream="main.d",
                      parents=["main.u"], event_key="event_id", cardinality="one_to_one",
                      filters=[], rejections=["main.r"])

    def boundary(self, name):
        return self.b

@pytest.fixture
def box():
    con = duckdb.connect(":memory:")
    for rel in ("u", "d", "r"):
        con.execute(f"create table main.{rel}(event_id varchar, batch_date date)")
    con.execute("insert into main.u values ('A', ?), ('B', ?)", [DAY, DAY])
    yield Box(con)
    con.close()

def put(box, rel, eid):
    box.con.execute(f"insert into main.{rel} values (?, ?)", [eid, DAY])

def test_null_rejection_cannot_hide_lost_identities(box):
    put(box, "r", None)
    sql = box.reconcile_sql(box.b).replace("$d", f"DATE '{DAY}'")
    assert box._q(sql)[0]["missing"] == 2
    _, result, _ = box._t_reconcile("x", DAY)
    assert result["missing"] == 2 and result["rejection_null_ids"] == 1
    assert result["invalid_identity_rows"] == 1 and result["violated"]

@pytest.mark.parametrize("eid", ["X", "A"])
def test_bad_reject_multiplicity_abstains(box, eid):
    put(box, "r", eid)
    if eid == "A":
        put(box, "r", eid)
    _, result, _ = box._t_reconcile("x", DAY)
    assert result["rejection_ambiguous"] and result["violated"]
    assert result["rejection_rogue_ids" if eid == "X" else "rejection_over_ids"] == 1

def test_partial_rejected_identity_cannot_hide_other_copy(box):
    put(box, "u", "A")
    put(box, "r", "A")
    _, result, _ = box._t_reconcile("x", DAY)
    assert result["rejection_partial_ids"] == 1 and result["rejection_ambiguous"]
    assert result["missing"] == 2 and result["violated"]

def test_valid_rejection_and_healthy_downstream(box):
    put(box, "r", "A")
    put(box, "d", "B")
    _, result, _ = box._t_reconcile("x", DAY)
    assert result["violated"] is False
    assert result["declared_rejected"] == 1

@pytest.mark.parametrize("rel", ["u", "d"])
@pytest.mark.parametrize("key,kind", [(None, "null"), ("", "blank"), ("   ", "blank")])
def test_null_keys_are_not_silently_accounted(box, rel, key, kind):
    put(box, rel, key)
    _, result, _ = box._t_reconcile("x", DAY)
    prefix = "upstream" if rel == "u" else "downstream"
    assert result[f"{prefix}_{kind}_ids"] == 1
    assert result["invalid_identity_rows"] == 1
    assert result["missing"] == 2 and result["extra"] == 0
    assert result["violated"] is True

@pytest.mark.parametrize("field, value", [("cardinality", "many_to_one"), ("event_key", "shipment_id")])
def test_unsupported_contracts_abstain(box, field, value):
    box.b[field] = value
    with pytest.raises(ToolError, match="unsupported contract"):
        box._t_reconcile("x", DAY)

def test_model_cannot_retarget_contracts(box):
    with pytest.raises(ToolError, match="deployed contract revision"):
        box.call("contracts", _model_probe=True, sha="b"*40)
    assert box._contracts_sha == "a"*40

def test_graph_contract_failure_is_explicit_abstention(monkeypatch, box):
    runs = [{"batch_date": DAY, "git_sha": "a"*40}]
    def call(tool, **args):
        return box.store.record(tool, args, "", runs, "runs").id, runs
    monkeypatch.setattr(box, "call", call)
    def fail(*args, **kwargs):
        raise ToolError("unsupported contract")
    monkeypatch.setattr(engine, "reconcile_all", fail)
    s = {"tb":box, "store":box.store, "batch_date":DAY, "alert": {"name":"volume_anomaly","dataset":"fct_shipment_events"}}
    s.update(graph.reconcile(s))
    assert s["recon"] == {} and s["contract_gaps"]
    monkeypatch.setattr(engine,"operational_checks",lambda *a,**kw:
                        {"issues":[],"gaps":[],"volume":{"spike_verified":True,"evidence":["ev-0001"]}})
    s.update(graph.localise(s)); s.update(graph.operational(s))
    assert graph.route_after_localise(s) == "assess_operational"
    verdict = graph.assess_operational(s)
    assert verdict["verdict"] == "insufficient_evidence"
    assert "contract evidence is incomplete" in verdict["summary"]

def test_extra_and_partial_reported():
    finding = dict(boundary="u → d", missing=0, duplicated=0, partial=2, extra=3, evidence=["ev-0001"])
    msg = graph._finding_summary(finding)
    assert "partial multiplicity loss 2" in msg and "unexpected identities 3" in msg

def test_truncated_log_cannot_clear():
    class TB:
        def call(self, tool, **args):
            if tool == "sql":
                return "ev-0001", [{"landed":1000, "manifest_total":1000}]
            assert tool == "logs"
            return "ev-0002", {"lines":[{"event":"success","stage":"ingest","ts":"2026-12-20T00:00:00"}]*200,
                                "log_lines_total":201}
    run = dict(batch_date=DAY, run_id="run", status="success", rows_landed=1000)
    old = dict(batch_date="2026-12-19", rows_landed=10)
    out=engine.operational_checks(TB(), DAY, [old,run], "ev-0001", {"last_healthy":old}, {"name":"volume_anomaly"})
    assert out["volume"]["spike_verified"]
    assert any("retrieved 200 of 201" in g["gap"] for g in out["gaps"])

def test_hypothesis_ids_unique_for_siblings(monkeypatch):
    monkeypatch.setattr(engine,"generate_hypotheses",lambda f,c:[{"id":"FCT-H1"}])
    out=graph.hypothesise({"findings":[{},{}],"contexts":[{},{}]})
    assert len({h["id"] for h in out["hypotheses"]})==2

def test_unplaced_declared_contract_fails_closed(monkeypatch, box):
    cfg = """
contracts:
  ingest: {upstream: landing.events, target: raw.ingested_events, event_key: event_id, cardinality: one_to_one}
stage_files: {ingest: [ingest.py]}
"""
    schema = """
models:
  - name: fct
    meta:
      chronicle: {upstream: missing_parent, event_key: event_id, cardinality: one_to_one}
"""
    monkeypatch.setattr(box, "_require_commit", lambda sha:sha)
    monkeypatch.setattr(box, "_git", lambda *args: cfg if args[-1].endswith("config.yaml") else schema)
    box._contracts=None
    with pytest.raises(ToolError, match="unresolved upstream"):
        box.contracts(box._contracts_sha)

def test_model_malformed_fields_rejected_without_transport(monkeypatch, tmp_path):
    from investigator.llm import LLM
    llm=LLM(tmp_path/"model.jsonl")
    monkeypatch.setattr(llm,"chat",lambda *args,**kwargs:'{"action":"propose","proposal":{"commit":12}}')
    assert llm.step("state") is None
    assert llm.last["why_invalid"]=="invalid proposal fields"
    monkeypatch.setattr(llm,"chat",lambda *args,**kwargs:'{"action":"stop","reason":[]}')
    assert llm.step("state") is None

def test_unreproduced_model_lead_is_not_rival():
    engine_hyp = {"id":"A","category":"retry_replay_bug","source":"engine",
                  "critic":[{"result":"pass"}], "proof":{"reproduced":True}}
    model_hyp = {"id":"B","category":"permission_revoked","source":"model",
                 "critic":[{"result":"pass"}]*5, "proof":{"reproduced":False}}
    engine.counterbalance([engine_hyp, model_hyp], {"missing":1})
    assert engine_hyp["critic"][-1]["result"] == "pass"
    assert model_hyp["critic"][-1]["result"] == "n/a"


def test_null_rejection_does_not_hide_300_valid_missing_ids(box):
    box.con.execute("delete from main.u")
    box.con.execute("insert into main.u select cast(i as varchar), ? from range(300) t(i)", [DAY])
    put(box, "u", None)
    put(box, "r", None)
    _, result, _ = box._t_reconcile("x", DAY)
    assert result["missing"] == 300
    assert result["upstream_null_ids"] == result["rejection_null_ids"] == 1
    assert result["invalid_identity_rows"] == 2 and result["violated"]
    assert None not in result["sample_missing"]


def test_40_partial_rejections_leave_40_valid_expected_copies(box):
    box.con.execute("delete from main.u")
    box.con.execute("insert into main.u select cast(i % 40 as varchar), ? from range(80) t(i)", [DAY])
    box.con.execute("insert into main.r select cast(i as varchar), ? from range(40) t(i)", [DAY])
    _, result, _ = box._t_reconcile("x", DAY)
    assert result["missing"] == 40 and result["partial"] == 0
    assert result["rejection_partial_ids"] == 40 and result["rejection_ambiguous"]
    assert result["violated"]


def test_boundary_gap_keeps_4971_observed_losses_and_dirty_baseline(box):
    contracts = [dict(name=name, stage=name, depth=i) for i, name in enumerate(("staging", "rejection", "later"))]
    runs = [{"batch_date": "2026-12-19", "git_sha": "a" * 40}, {"batch_date": DAY, "git_sha": "b" * 40}]
    def recorded(tool, args, row):
        ev = box.store.record(tool, args, "", row, tool)
        return ev.id, ev.result
    class TB:
        store = box.store
        def lineage(self, dataset): return contracts
        def call(self, tool, **args):
            if tool == "contracts": return recorded(tool, args, contracts)
            if tool == "runs": return recorded(tool, args, runs)
            assert tool == "reconcile"
            if args["boundary"] == "rejection":
                raise ToolError("sensitive example test@redacted.invalid")
            n = 4971 if args["boundary"] == "staging" and args["batch_date"] == DAY else 0
            return recorded(tool, args, dict(boundary=args["boundary"], violated=bool(n), missing=n, duplicated=0, extra=0,
                                             partial=0, upstream_rows=10000, downstream_rows=10000-n))
    tb = TB()
    s = {"tb": tb, "store": tb.store, "batch_date": DAY, "alert": {"name":"coverage", "dataset":"fct"}}
    s.update(graph.reconcile(s)); s.update(graph.localise(s))
    assert list(s["recon"]) == ["staging", "later"]
    assert s["findings"][0]["missing"] == 4971 and s["findings"][0]["first_violated"]
    assert not s["baseline"]["healthy_runs"] and s["baseline"]["checked"][0]["clean"] is False
    assert len(s["contract_gaps"]) == len(s["baseline"]["gaps"]) == 1
    assert "sensitive example" not in str(s["contract_gaps"])
    assert all("sensitive example" not in str(e) for e in tb.store.items.values())
    assert graph.route_after_localise(s) == "assess_operational"
    s.update(operational=[], gaps=s["contract_gaps"], identity_evidence_gap=False)
    outcome = graph.assess_operational(s)
    assert outcome["verdict"] == "incident" and outcome["hypotheses"] == [] and "4971" in outcome["summary"]
    # An unchecked predecessor prevents a 'first violated' claim downstream.
    assert not engine.localise(contracts, {"later": dict(s["recon"]["staging"], boundary="later")}, ["staging", "rejection", "later"])[0]["first_violated"]

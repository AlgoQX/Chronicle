"""Evidence-bound human review details and conservative operational proposals."""
import copy
import hashlib
import json

import pytest

from investigator.evidence import EvidenceStore, seal
from remediation import approval, package
from remediation.planner import recommend

FAULTY = "a" * 40
PARENT = "b" * 40
BATCH = "2026-12-20"
PATH = "dbt/models/stg_shipment_events.sql"
FAULTY_TEXT = "select shipment_id,\n    cod_amount,\n    batch_date\nfrom raw.ingested_events\n"
PARENT_TEXT = "select shipment_id,\n    batch_date\nfrom raw.ingested_events\n"


def _record(s, tool, args, result):
    return s.record(tool, args, "", result, "synthetic evidence").id


def _write(root, report, store):
    reports = root / "reports"
    reports.mkdir(exist_ok=True)
    report = seal(report, store)
    target = reports / (report["incident_id"] + ".json")
    target.write_text(json.dumps(report))
    return report, target


def _build_break(root, *, git_show=True, stage=None, wrong_error=False, wrong_parent=False):
    reports = root / "reports"
    reports.mkdir()
    s = EvidenceStore(reports / "INC-DBT.evidence.jsonl")
    runs = _record(s, "runs", {"batch_date": BATCH}, [{"batch_date": BATCH, "run_id": "r20", "git_sha": FAULTY, "status": "failed"}])
    error = _record(s, "sql", {"query": "select output from obs.dbt_failures where batch_date = '2026-12-20'"},
                    [{"output": 'Runtime Error in model stg_shipment_events (models/stg_shipment_events.sql)\n'
                                'Binder Error: Referenced column "'+("other" if wrong_error else "cod_amount")+'" not found in FROM clause!'}])
    change = _record(s, "git_changes", {"since": PARENT, "until": FAULTY, "paths": None},
                     {"commits": [{"sha": FAULTY, "parent_sha": PARENT, "parents": [PARENT, "c"*40] if wrong_parent else [PARENT],
                                   "files": [PATH], "diff": (
                                       f"diff --git a/{PATH} b/{PATH}\n--- a/{PATH}\n+++ b/{PATH}\n"
                                       "@@ -1,2 +1,3 @@\n select shipment_id,\n+    cod_amount,\n     batch_date\n")}],
                      "deployment_relation": "forward"})
    support = [error, change]
    if git_show:
        for commit, content in ((FAULTY, FAULTY_TEXT), (PARENT, PARENT_TEXT)):
            v = {"sha": commit, "path": PATH}
            support.append(_record(s, "git_show", v, {**v, "content": content}))
    c = {"id": "OPS-H1", "category": "build_break", "stage": stage, "source": "engine", "role": "cause",
         "establishes_cause": True, "statement": "The added column broke this build.", "confidence": .67,
         "commit": FAULTY, "supporting": support, "critic": [{"check": "asiddha", "result": "pass", "evidence": error},
                  {"check": "viruddha", "result": "pass", "evidence": change}], "proof": {"reproduced": False}}
    if stage is not None:
        c["source_file"] = PATH
    return _write(root, {"incident_id": "INC-DBT", "verdict": "incident", "alert": {"batch_date": BATCH},
                         "operational": [{"kind": "pipeline_run_failed", "evidence": [runs, error]}],
                         "root_causes": [c]}, s)


@pytest.mark.parametrize("stage", [None, "stg_shipment_events"])
def test_build_failure_exact_diff_review_only(tmp_path, stage):
    report, target = _build_break(tmp_path, stage=stage)
    review = package.build(target, tmp_path)
    assert review["schema"] == 2
    item = review["recommendations"][0]
    assert item["diagnosis"]["statement"] == report["root_causes"][0]["statement"]
    assert item["diagnosis"]["confidence"] == .67
    assert item["diagnosis"]["commit"] == FAULTY
    assert item["diagnosis"]["files"] == [PATH]
    assert item["stage"] == "stg_shipment_events"
    assert item["change_type"] == "operational_restore"
    assert item["affected_batches"][0]["batch_date"] == BATCH
    c = item["revision_candidate"]
    assert (c["faulty_commit"], c["parent_commit"], c["status"], c["purpose"]) == (FAULTY, PARENT, "available", "for review, not applied")
    d = c["diffs"][0]
    assert "-    cod_amount," in d["unified_diff"]
    assert d["diff_sha256"] == hashlib.sha256(d["unified_diff"].encode()).hexdigest()
    assert d["faulty_content_sha256"] == hashlib.sha256(FAULTY_TEXT.encode()).hexdigest()
    assert d["parent_content_sha256"] == hashlib.sha256(PARENT_TEXT.encode()).hexdigest()
    assert set(d["faulty_git_show"] + d["parent_git_show"]) <= set(item["evidence_ids"])
    assert item["validation"]["status"] == "needs_review"
    assert package.verify(review, tmp_path) == review
    md = package.markdown(review)
    assert "    -    cod_amount," in md and "For review, not applied:" in md
    assert md.index("**Diagnosis**") < md.index("**Revision Candidate**") < md.index("**Proposed Action**") < md.index("**Rollback Plan**")
    assert any("Use the captured failed task output" in text for text in review["next_evidence_needed"])
    assert not any("Obtain the failed task output" in text for text in review["next_evidence_needed"])
    assert md == package.markdown(package.parse(package.canonical(review)))
    with pytest.raises(ValueError, match="validated"):
        approval.decide(review, tmp_path, review["sha256"], "approve", "synthetic", "not validated")
    assert approval.decide(review, tmp_path, review["sha256"], "request_changes", "synthetic", "not validated")["execution_enabled"] is False
    # A rebuilder cannot make a fabricated diff, scope, or diagnosis valid by resealing.
    for key, value in [("diagnosis", {"confidence": 1}), ("affected_batches", []), ("revision_candidate", {"status": "available"})]:
        bad = copy.deepcopy(review)
        bad["recommendations"][0][key] = value
        bad["sha256"] = package.digest({k:v for k,v in bad.items() if k != "sha256"})
        with pytest.raises(ValueError, match="matches"):
            package.verify(bad, tmp_path)


def test_legacy_report_no_git_show_explicitly_unavailable(tmp_path):
    report, target = _build_break(tmp_path, git_show=False)
    review = package.build(target, tmp_path)
    item = review["recommendations"][0]
    assert item["change_type"] == "operational_restore"
    assert item["revision_candidate"]["diffs"] == []
    assert item["revision_candidate"]["status"] == "unavailable"
    assert item["validation"]["status"] == "needs_review"
    legacy = dict(review, schema=1)
    legacy["sha256"] = package.digest({k:v for k,v in legacy.items() if k!="sha256"})
    with pytest.raises(ValueError, match="earlier policy"):
        package.verify(legacy, tmp_path)


@pytest.mark.parametrize("kw", [{"wrong_error": True}, {"wrong_parent": True}, {"stage": "unrelated"}])
def test_mismatched_build_evidence_not_a_change(tmp_path, kw):
    report, _ = _build_break(tmp_path, **kw)
    assert recommend(report)["recommendations"] == []


def _permission(root, *, wrong_principal=False, wrong_commit=False, healthy_denial=False):
    reports = root / "reports"; reports.mkdir()
    s = EvidenceStore(reports / "INC-IAM.evidence.jsonl")
    _record(s, "runs", {"batch_date": BATCH}, [
        {"run_id": "r19", "batch_date": "2026-12-19", "status": "success"},
        {"run_id": "r20", "batch_date": BATCH, "status": "success"}])
    profile = _record(s, "profile", {"boundary": "ingest", "batch_date": BATCH},
                      {"regions": [{"region": "south", "total": 30, "missing": 30}]})
    denial = {"event": "list_failed", "fields": {"prefix": "landing/south/",
             "error": "AccessDenied: "+("another" if wrong_principal else "svc-ingest")+" lacks objectViewer on landing/south/"}}
    fail = _record(s, "logs", {"run_id": "r20"}, {"lines": [] if healthy_denial else [denial]})
    healthy = _record(s, "logs", {"run_id": "r19"}, {"lines": [denial] if healthy_denial else []})
    iam = _record(s, "iam_audit", {}, [{"principal": "svc-ingest", "resource": "landing_bucket",
        "action": "SetIamPolicy", "source_commit": "ccccccc" if wrong_commit else FAULTY[:7],
        "removed": ["landing/south/", "landing/east/"]}])
    c = {"id": "ING-H1", "category": "permission_revoked", "stage": "ingest", "source": "engine",
         "role": "cause", "establishes_cause": True, "commit": FAULTY, "supporting": [profile,fail,iam,healthy],
         "critic": [{"check":"asiddha", "result":"pass", "evidence":profile},{"check":"viruddha","result":"pass","evidence":profile}],
         "proof": {"reproduced":False}}
    return _write(root, {"incident_id":"INC-IAM", "verdict":"incident", "alert":{"batch_date":BATCH}, "root_causes":[c]}, s)


def test_permission_not_overwritten_by_healthy_logs(tmp_path):
    report, target = _permission(tmp_path)
    review = package.build(target, tmp_path)
    item = review["recommendations"][0]
    assert item["change_type"] == "access_policy"
    assert "svc-ingest / landing_bucket / objectViewer / landing/south/" in item["proposed_action"]
    assert "landing/east/" not in item["proposed_action"]
    assert item["access_review"][0]["prefix"] == "landing/south/"
    assert item["validation"]["status"] == "needs_review"
    with pytest.raises(ValueError, match="validated"):
        approval.decide(review, tmp_path, review["sha256"], "approve", "synthetic", "no live replay")


@pytest.mark.parametrize("kw",[{"wrong_principal":True},{"wrong_commit":True},{"healthy_denial":True}])
def test_permission_missing_independent_corroboration_not_change(tmp_path, kw):
    report, _ = _permission(tmp_path, **kw)
    assert recommend(report)["recommendations"][0]["change_type"] == "investigation_only"


def test_archived_validated_sql_witness_needs_new_exact_diff_for_approval(tmp_path):
    from pathlib import Path
    import shutil
    example = Path(__file__).resolve().parent / "fixtures" / "archived_examples" / "novel_stg"
    root = tmp_path / "legacy"
    shutil.copytree(example, root)
    report = next((root / "reports").glob("*.json"))
    review = package.build(report, root)
    item = review["recommendations"][0]
    # The old report is still readable and its narrow witness validates, but it
    # did not seal a sole parent relation; approvals require fresh review.
    assert item["validation"]["status"] == "validated"
    assert item["revision_candidate"]["status"] == "unavailable"
    assert not item["approval_eligibility"]["eligible"]
    assert package.verify(review, root) == review
    with pytest.raises(ValueError, match="exact sealed reviewed revision diff"):
        approval.decide(review, root, review["sha256"], "approve", "synthetic", "legacy witness")


def test_different_review_parent_cannot_use_validated_witness(tmp_path):
    from pathlib import Path
    import shutil
    example = Path(__file__).resolve().parent / "fixtures" / "archived_examples" / "novel_stg"
    root = tmp_path / "wrong-parent"
    shutil.copytree(example, root)
    target = next((root / "reports").glob("*.json"))
    report = json.loads(target.read_text())
    cause = report["root_causes"][0]
    proof_bundle = json.loads((root / cause["proof"]["bundle_path"]).read_text())
    old_parent = proof_bundle["spec"]["control_version"].split(" at ")[1].split()[0]
    assert not PARENT.startswith(old_parent)
    records = report.pop("evidence")
    log = target.with_suffix(".evidence.jsonl")
    log.unlink()
    store = EvidenceStore(log)
    old_source = None
    for e in records:
        result = copy.deepcopy(e["result"])
        if e["tool"] == "git_changes":
            for change in result["commits"]:
                if change["sha"] == cause["commit"]:
                    change["parent_sha"], change["parents"] = PARENT, [PARENT]
        if e["tool"] == "git_show" and result["sha"].startswith(old_parent):
            old_source = result["content"]
        store.record(e["tool"],e["args"],e["query"],result,e["summary"])
    assert old_source
    # The attacker has resealed a different claimed parent with identical SQL.
    # That is not the actual revision used in the proof.
    path = f"dbt/models/{cause['stage']}.sql"
    a = {"sha":PARENT,"path":path}
    store.record("git_show",a,"",{**a,"content":old_source},"Synthetic adversarial parent")
    target.write_text(json.dumps(seal(report, store)))
    review = package.build(target, root)
    item = review["recommendations"][0]
    assert item["revision_candidate"]["status"] == "available"
    assert item["validation"]["status"] == "blocked"
    assert not item["approval_eligibility"]["eligible"]
    with pytest.raises(ValueError, match="validated"):
        approval.decide(review, root, review["sha256"], "approve", "synthetic", "different revision")


@pytest.mark.parametrize("kind", ["no_refs", "runs_only", "uncorroborated_error", "hard_critic"])
def test_failed_task_evidence_request_remains_without_exact_operational_proof(tmp_path, kind):
    report, _ = _build_break(tmp_path, wrong_error=kind == "uncorroborated_error")
    # Re-seal synthetic report body, keeping the original retrieved evidence.
    if kind in ("no_refs", "runs_only", "hard_critic"):
        if kind == "no_refs":
            report["operational"][0]["evidence"] = []
        elif kind == "runs_only":
            report["operational"][0]["evidence"] = report["operational"][0]["evidence"][:1]
        else:
            report["root_causes"][0]["critic"].append({"check": "viruddha", "result": "fail"})
        store = EvidenceStore()
        for record in report["evidence"]:
            store.record(record["tool"], record["args"], record["query"], record["result"], record["summary"])
        report = seal(report, store)
    plan = recommend(report)
    assert any("Obtain the failed task output" in text for text in plan["next_evidence_needed"])
    assert not any("Use the captured failed task output" in text for text in plan["next_evidence_needed"])

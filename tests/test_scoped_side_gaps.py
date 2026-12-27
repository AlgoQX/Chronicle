"""Independent healthy-input synthetic fixtures; optional evidence is scoped, never invented."""
import datetime as dt
import json
import shutil

import pytest

from chronicle_platform.runtime import Runtime
from chronicle_platform.scenarios import build
from investigator.evidence import verify_artifacts, verify_report
from investigator.graph import investigate
from monitor.alert import check_batch
from test_malformed_evidence import _fingerprint, _report, _source, DAY, PREV
from remediation import package


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for key in ("CHRONICLE_LLM_BASE_URL", "CHRONICLE_LLM_API_KEY", "CHRONICLE_LLM_MODEL", "CHRONICLE_PYTHON_REPLAY"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture(scope="module")
def novel_source(tmp_path_factory):
    root = tmp_path_factory.mktemp("scoped-side-source") / "runtime"
    truth = build(["novel_stg_filter"], 1, Runtime(root), {})
    (root / "ground_truth.json").unlink()
    sha = next(f["commit"] for f in truth["faults"] if f["fault"] == "novel_stg_filter")
    alert = check_batch(root, dt.date.fromisoformat(DAY))
    assert alert is not None
    return root, sha, alert


@pytest.mark.parametrize("fault,scope,reason", [
    ("empty_audit", "iam", "EmptySource"),
    ("missing_audit", "iam", "FileNotFoundError"),
    ("missing_refdata", "refdata", "FileNotFoundError"),
    ("old_day_bad_line", "landing", "JSONDecodeError"),
    ("old_day_no_manifest", "landing", "FileNotFoundError"),
    ("stray_dir_landing", "landing_layout", "UnexpectedLandingEntry"),
    ("extra_audit_field_missing", "iam", "MissingRequiredField"),
    ("link_in_repo", "repository_worktree", "SymlinkSource"),
    ("linked_old_day", "landing", "SymlinkSource"),
    ("linked_audit", "iam", "SymlinkSource"),
])
def test_independent_stage_cause_survives_scoped_gap(tmp_path, novel_source, fault, scope, reason):
    original, sha, alert = novel_source
    root = tmp_path / "rt"
    shutil.copytree(original, root, symlinks=True)
    old = root / "landing" / "2026-12-18"
    outside = tmp_path / "outside-sentinel"
    outside.write_text("SYNTHETIC_PRIVATE_SENTINEL_NEVER_RETRIEVED")
    audit = root / "iam" / "audit.jsonl"
    if fault == "empty_audit": audit.write_text("")
    elif fault == "missing_audit": audit.unlink()
    elif fault == "missing_refdata": shutil.rmtree(root / "refdata")
    elif fault == "old_day_bad_line":
        with next(old.glob("*/part-*.jsonl")).open("a") as f: f.write("{bad-json}\n")
    elif fault == "old_day_no_manifest": (old / "manifest.json").unlink()
    elif fault == "stray_dir_landing": (root / "landing/_tmp").mkdir()
    elif fault == "extra_audit_field_missing":
        with audit.open("a") as f: f.write(json.dumps({"actor": "unrelated fixture"}) + "\n")
    elif fault == "link_in_repo": (root / "pipeline_repo/ignored-link").symlink_to(outside)
    elif fault == "linked_old_day":
        shutil.rmtree(old); old.symlink_to(outside)
    elif fault == "linked_audit": audit.unlink(); audit.symlink_to(outside)
    before = _fingerprint(root)
    r = investigate(dict(alert), root, label=fault)
    assert r["verdict"] == "incident"
    causes = [c for c in r["root_causes"] if c.get("establishes_cause", True)]
    assert [(c["stage"], c["category"], c["commit"]) for c in causes] == [("stg_shipment_events", "code_change", sha)]
    assert causes[0]["proof"]["reproduced"] is True
    assert any(f["stage"] == "stg_shipment_events" and f["missing"] == 4971 for f in r["findings"])
    records = [g for e in r["evidence"] if e["tool"] == "snapshot_source_gaps" for g in e["result"]]
    gap = next(g for g in records if g["scope"] == scope and g["failure_type"] == reason)
    assert gap["completed"] is False and gap["source"]
    if scope == "landing": assert gap["batch_date"] == "2026-12-18"
    if fault in ("old_day_bad_line", "extra_audit_field_missing"): assert gap["line"] > 0
    assert any(gap["source"] in g["gap"] for g in r["evidence_gaps"])
    assert "SYNTHETIC_PRIVATE_SENTINEL_NEVER_RETRIEVED" not in json.dumps(r, default=str)
    assert _fingerprint(root) == before and outside.read_text() == "SYNTHETIC_PRIVATE_SENTINEL_NEVER_RETRIEVED"
    path = root / "reports" / f"{r['incident_id']}.json"
    persisted = json.loads(path.read_text())
    assert not verify_report(persisted, evidence_log=path.with_suffix(".evidence.jsonl")) and not verify_artifacts(persisted, root)
    review = package.build(path, root)
    assert package.verify(review, root) == review
    assert review["gate"]["execution_enabled"] is False


def test_scoped_gap_prevents_false_clear(tmp_path):
    _source(tmp_path, {PREV: 1, DAY: 3})
    (tmp_path / "iam/audit.jsonl").write_text("")
    r, review = _report(tmp_path, "insufficient_evidence")
    assert not r["root_causes"] and not review["recommendations"]


@pytest.mark.parametrize("category,scope", [("permission_revoked", "iam"),
                                             ("transient_network", "iam"),
                                             ("retry_replay_bug", "iam"),
                                             ("unknown_pin_dropped", "refdata"),
                                             ("unknown_pin_dropped", "landing")])
@pytest.mark.parametrize("failure", ["EmptySource", "MissingRequiredField"])
def test_missing_evidence_cannot_establish_dependent_cause(category, scope, failure):
    from investigator import engine
    from investigator.evidence import EvidenceStore

    class TB:
        store = EvidenceStore()
        def snapshot_source_gaps(self):
            return [{"scope": scope, "source": "synthetic", "failure_type": failure, "completed": False}]
        def call(self, name, **args):
            assert name == "snapshot_source_gaps"
            row = self.store.record(name, args, "", self.snapshot_source_gaps(), "fixture gap")
            return row.id, row.result

    tb = TB()
    h = {"category": category, "cites": []}
    checks = engine.critic(tb, h, {}, {"profile": {}}, DAY)
    assert len(checks) == 1 and checks[0]["check"] == "asiddha" and checks[0]["result"] == "fail"
    assert tb.store.verify(checks[0]["evidence"]) and checks[0]["evidence"] in h["cites"]

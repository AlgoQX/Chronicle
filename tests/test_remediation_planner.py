"""Level 2 proposals use sealed evidence and never turn observations into changes."""
import copy
import json
from pathlib import Path
import unittest

from investigator.evidence import EvidenceStore, seal
from remediation.planner import recommend

ROOT = Path(__file__).resolve().parents[1]


def sample(name, *, current=False):
    # Mutation-oriented tests use a stable historical evidence envelope, while
    # the public examples contract remains a test of the current release.
    base = ROOT / "examples" if current else ROOT / "tests" / "fixtures" / "archived_examples"
    return json.loads(next((base / name / "reports").glob("*.json")).read_text())


def reseal(report):
    """Synthetic-only helper; never modify the checked-in example."""
    original = report.pop("evidence")
    store = EvidenceStore()
    for e in original:
        store.record(e["tool"], e["args"], e["query"], e["result"], e["summary"])
    return seal(report, store)


def permission_report():
    s = EvidenceStore()
    evidence = [
        s.record("reconcile", {}, "", {"missing": 10}, "10 missing").id,
        s.record("profile", {}, "", {"regions": [{"region": "west", "total": 10, "missing": 10}]}, "west missing").id,
        s.record("iam_audit", {}, "", [{"removed": ["landing/west/"]}], "grant removed").id,
        s.record("logs", {}, "", {"lines": [{"event": "list_failed", "fields": {"prefix": "landing/west/", "error": "AccessDenied"}}]}, "access denied").id,
    ]
    cause = dict(id="ING-H1", category="permission_revoked", stage="ingest", role="cause",
                 establishes_cause=True, source="engine", supporting=evidence, proof={"reproduced": False},
                 critic=[{"check": "asiddha", "result": "pass", "evidence": evidence[0]},
                         {"check": "viruddha", "result": "pass", "evidence": evidence[1]}])
    return seal(dict(incident_id="INC-PERMISSION", verdict="incident", root_causes=[cause]), s)


class PlannerTests(unittest.TestCase):
    def test_checked_in_sealed_examples(self):
        for scenario, expected in (("novel_stg", ["code_revision"]), ("hero", ["investigation_only"]),
                                   ("diwali", []), ("no_trail_decoy", [])):
            with self.subTest(scenario=scenario):
                report = sample(scenario, current=True)
                before = copy.deepcopy(report)
                plan = recommend(report)
                self.assertTrue(plan["integrity_verified"])
                self.assertEqual(plan["report_sha256"], report["envelope"]["sha256"])
                self.assertEqual([r["change_type"] for r in plan["recommendations"]], expected)
                self.assertEqual(report, before)
                self.assertEqual(plan, recommend(report))
                for rec in plan["recommendations"]:
                    self.assertEqual(rec["id"], "REM-" + rec["cause_id"])
                    self.assertTrue(set(rec["evidence_ids"]) <= {e["id"] for e in report["evidence"]})
                    self.assertTrue(rec["risk"]["reason"] and rec["rollback_plan"] and rec["validation_plan"])
                if not expected:
                    self.assertTrue(plan["next_evidence_needed"])

    def test_hero_discrepancy_only_retry_is_targeted_but_not_approved(self):
        report = sample("hero")
        rec = recommend(report)["recommendations"][0]
        self.assertEqual(rec["change_type"], "investigation_only")
        self.assertIn("failed-chunk offset", rec["proposed_action"])
        self.assertIn("idempotent retry", " ".join(rec["validation_plan"]))
        self.assertIn("Block deployment approval", " ".join(rec["validation_plan"]))
        self.assertIn("exact batch snapshot", " ".join(rec["rollback_plan"]))
        self.assertIn("no Python replay was established", " ".join(rec["limitations"]))
        report["root_causes"][0]["commit"] = "0" * 40
        generic = recommend(reseal(report))["recommendations"][0]
        self.assertEqual(generic["change_type"], "investigation_only")
        self.assertNotIn("failed-chunk offset", generic["proposed_action"])

    def test_tamper_and_missing_seal_fail_closed(self):
        report = sample("novel_stg")
        report["root_causes"][0]["category"] = "retry_replay_bug"
        self.assertFalse(recommend(report)["integrity_verified"])
        self.assertEqual(recommend(report)["recommendations"], [])
        self.assertEqual(recommend({"incident_id": "X", "verdict": "incident"})["recommendations"], [])
        self.assertEqual(recommend(None)["recommendations"], [])

    def test_duplicate_corroboration_and_rejected_cause(self):
        report = sample("novel_stg")
        base = report["root_causes"][0]
        dup = dict(base, id="STG-H2")
        obs = dict(base, id="STG-H3", role="corroboration", establishes_cause=False)
        bad = dict(base, id="STG-H4", category="retry_replay_bug",
                   critic=base["critic"] + [{"check": "viruddha", "result": "fail"}])
        report["root_causes"] += [dup, obs, bad]
        plan = recommend(reseal(report))
        self.assertTrue(plan["integrity_verified"])
        self.assertEqual([r["cause_id"] for r in plan["recommendations"]], [base["id"]])

    def test_model_must_have_actual_positive_proof(self):
        report = sample("hero")
        report["root_causes"][0]["source"] = "model"
        self.assertEqual(recommend(reseal(report))["recommendations"], [])
        report = sample("novel_stg")
        report["root_causes"][0]["source"] = "model"
        self.assertEqual(recommend(reseal(report))["recommendations"][0]["change_type"], "code_revision")
        report = sample("novel_stg")
        report["root_causes"][0]["proof"]["faulty_result"]["lost"] = 0
        self.assertEqual(recommend(reseal(report))["recommendations"][0]["change_type"], "investigation_only")

    def test_permission_correlation_required(self):
        report = permission_report()
        rec = recommend(report)["recommendations"][0]
        self.assertEqual(rec["change_type"], "access_policy")
        self.assertIn("narrowly scoped", rec["proposed_action"])
        report["root_causes"][0]["supporting"].remove("ev-0003")
        self.assertEqual(recommend(reseal(report))["recommendations"][0]["change_type"], "investigation_only")

    def test_permission_unrelated_removed_prefix_does_not_suppress_or_expand_scope(self):
        report = permission_report()
        report["evidence"][2]["result"].append({"removed": ["landing/north/"]})
        rec = recommend(reseal(report))["recommendations"][0]
        self.assertEqual(rec["change_type"], "access_policy")
        self.assertIn("landing/west/", rec["affected_scope"])
        self.assertNotIn("landing/north/", rec["affected_scope"])
        self.assertNotIn("landing/north/", rec["proposed_action"])

    def test_permission_requires_integer_missing_count(self):
        for missing in (True, 1.0, "1"):
            with self.subTest(missing=missing):
                report = permission_report()
                report["evidence"][1]["result"]["regions"][0].update(total=1, missing=missing)
                rec = recommend(reseal(report))["recommendations"][0]
                self.assertEqual(rec["change_type"], "investigation_only")
        report = permission_report()
        report["evidence"][1]["result"]["regions"][0].update(total=1, missing=1)
        self.assertEqual(recommend(reseal(report))["recommendations"][0]["change_type"], "access_policy")

    def test_counterfactual_only_reference_data_review(self):
        report = sample("novel_stg")
        c = report["root_causes"][0]
        c["category"] = "unknown_pin_dropped"
        c["proof"]["replay_mode"] = "counterfactual_input"
        self.assertEqual(recommend(reseal(report))["recommendations"][0]["change_type"], "reference_data")
        report = sample("novel_stg")
        report["root_causes"][0]["proof"]["replay_mode"] = "counterfactual_input"
        self.assertEqual(recommend(reseal(report))["recommendations"][0]["change_type"], "investigation_only")

    def test_operational_without_cause_does_not_propose_change(self):
        report = seal({"incident_id": "INC-OPS", "verdict": "incident",
                       "operational": [{"kind": "pipeline_run_failed"}], "root_causes": []}, EvidenceStore())
        plan = recommend(report)
        self.assertEqual(plan["recommendations"], [])
        self.assertTrue(any("failed task output" in s for s in plan["next_evidence_needed"]))

    def test_false_alarm_or_insufficient_never_proposes_change(self):
        for verdict in ("false_alarm", "insufficient_evidence"):
            report = sample("novel_stg")
            report["verdict"] = verdict
            self.assertEqual(recommend(reseal(report))["recommendations"], [])

    def test_malformed_sealed_cause_does_not_crash(self):
        report = sample("novel_stg")
        report["root_causes"][0]["proof"]["sql_evidence"] = []
        plan = recommend(reseal(report))
        self.assertEqual(plan["recommendations"][0]["change_type"], "investigation_only")


if __name__ == "__main__":
    unittest.main()

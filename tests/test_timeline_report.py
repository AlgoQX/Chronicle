"""Pure evidence timeline and legacy renderer regressions (no model/network)."""
import unittest

from investigator.evidence import EvidenceStore, seal, verify_report
from investigator.timeline import affected_dates, build_timeline
from scripts.render_report import render


DAY = "2026-12-20"
SHA = "a" * 40


class TimelineTests(unittest.TestCase):
    def test_typed_deduplicated_no_fabricated_timezone(self):
        store = EvidenceStore()
        alert = store.record("alert_received", {}, "", {"batch_date": DAY, "name": "test"}, "intake")
        run = {"batch_date": DAY, "run_id": "run-x", "status": "success", "git_sha": SHA,
               "started_at": "2026-12-20 19:00:00", "finished_at": "2026-12-20T19:01:00+00:00"}
        r1 = store.record("runs", {}, "", [run], "runs")
        r2 = store.record("runs", {}, "", [run], "duplicate")
        git = store.record("git_changes", {}, "", {"commits": [{"sha": SHA,
                           "date": "2026-12-20T14:10:00+05:30", "committer_date": "invalid"}]}, "changes")
        iam = store.record("iam_audit", {}, "", [{"ts": "2026-12-20T08:41:00Z",
                           "action": "SetIamPolicy", "resource": "bucket", "source_commit": "aaaa"}], "audit")
        log = store.record("logs", {"run_id": "run-x"}, "", {"lines": [
            {"ts": "2026-12-20T19:00:10+00:00", "level": "warning", "event": "retry"}]}, "logs")
        store.record("logs", {"run_id": "unrelated"}, "", {"lines": [
            {"ts": "2026-12-20T19:00:10+00:00", "level": "warning", "event": "retry"}]}, "unrelated")
        store.record("runs", {}, "", [{"batch_date": DAY, "run_id": []}, {"batch_date": DAY, "run_id": None}], "bad rows")
        rows = build_timeline(store.items.values(), DAY)
        by_kind = {x["kind"]: x for x in rows}
        self.assertEqual(len(rows), 8)
        self.assertEqual(by_kind["run_started"]["time_basis"], "timezone_unknown")
        self.assertEqual(by_kind["run_started"]["timestamp"], "2026-12-20T19:00:00")
        self.assertEqual(by_kind["run_started"]["evidence"], [r1.id, r2.id])
        self.assertEqual(by_kind["git_author_time"]["timestamp"], "2026-12-20T08:40:00+00:00")
        self.assertEqual(by_kind["git_author_time"]["evidence"], [git.id])
        self.assertIn("not deployment time", by_kind["git_author_time"]["observation"])
        self.assertEqual(by_kind["git_committer_time"]["time_basis"], "unavailable")
        self.assertIsNone(by_kind["git_committer_time"]["timestamp"])
        self.assertEqual(by_kind["iam_policy_change"]["evidence"], [iam.id])
        self.assertEqual(by_kind["run_log"]["evidence"], [log.id])
        self.assertEqual(by_kind["alert_received"]["evidence"], [alert.id])
        self.assertIsNone(by_kind["alert_occurrence"]["timestamp"])
        self.assertEqual(rows[-1]["time_basis"], "unavailable")

    def test_observed_dates_only_and_citation_verification(self):
        s = EvidenceStore()
        row = {"violated": True, "missing": 3}
        prev = s.record("reconcile", {"boundary": "stg", "batch_date": "2026-12-19"}, "", row, "observed")
        curr = s.record("reconcile", {"boundary": "stg", "batch_date": DAY}, "", row, "observed")
        s.record("reconcile", {"boundary": "unrelated", "batch_date": "2026-12-18"}, "", row, "other")
        dates = affected_dates(s.items.values(), [{"boundary": "raw -> stg", "stage": "stg", "evidence": [curr.id]}], [], DAY)
        self.assertEqual(dates, [{"batch_date": "2026-12-19", "evidence": [prev.id]},
                                 {"batch_date": DAY, "evidence": [curr.id]}])
        legacy = {"incident_id": "INC-test", "alert": {"name": "test"}, "verdict": "incident",
                  "summary": "legacy", "root_causes": []}
        self.assertNotIn("Timeline", render(legacy))
        for field in ("timeline", "affected_dates", "causal_chain", "evidence_gaps"):
            report = seal({**legacy, field: [{"evidence": ["ev-9999"]}]}, s)
            self.assertTrue(any("ev-9999" in problem for problem in verify_report(report)), field)

    def test_historical_rejection_ambiguity_is_gap_not_inferred_loss(self):
        s = EvidenceStore()
        old = s.record("reconcile", {"boundary": "stg", "batch_date": "2026-12-19"}, "",
                       {"violated": True, "rejection_ambiguous": True, "missing": 0}, "ambiguous")
        curr = s.record("reconcile", {"boundary": "stg", "batch_date": DAY}, "",
                        {"violated": True, "missing": 1}, "observed")
        s.record("reconcile", {"boundary": "unrelated", "batch_date": "2026-12-18"}, "",
                 {"violated": True, "rejection_ambiguous": True}, "unrelated")
        dates = affected_dates(s.items.values(), [{"stage": "stg", "evidence": [curr.id]}], [], DAY)
        self.assertEqual([d["batch_date"] for d in dates], ["2026-12-19", DAY])
        self.assertEqual(dates[0]["evidence"], [old.id])
        self.assertIn("data loss is not inferred", dates[0]["observations"][0])
        self.assertNotIn("observations", dates[1])
        report = {"incident_id": "INC-test", "alert": {"name": "test"}, "verdict": "incident",
                  "summary": "new", "root_causes": [], "affected_dates": dates}
        self.assertIn("ambiguous rejection multiplicity; data loss is not inferred", render(report))
        self.assertFalse(verify_report(seal(report, s)))

    def test_render_optional_sections(self):
        s = EvidenceStore()
        ev = s.record("runs", {}, "", [], "runs")
        report = {"incident_id": "INC-test", "alert": {"name": "test"}, "verdict": "incident",
                  "summary": "new", "root_causes": [],
                  "timeline": [{"timestamp": None, "kind": "alert_occurrence", "time_basis": "unavailable",
                                "evidence": [ev.id]}],
                  "affected_dates": [{"batch_date": DAY, "evidence": [ev.id]}],
                  "causal_chain": [{"stage": "stg", "claim": "observed", "evidence": [ev.id]}]}
        out = render(report)
        self.assertIn("Timeline", out)
        self.assertIn("Time unavailable", out)
        self.assertIn("Affected dates", out)
        self.assertIn("Causal chain", out)
        self.assertIn(ev.id, out)

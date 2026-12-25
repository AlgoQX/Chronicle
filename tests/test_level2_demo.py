"""Regression coverage for the user-facing Level 2 handoff; no inference calls."""
from __future__ import annotations

from contextlib import redirect_stdout
import io
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from remediation import approval, package
from scripts import judge, level2_demo
from scripts.level2_handoff import STOP, build_handoff, print_handoff

ROOT = Path(__file__).resolve().parents[1]


class HandoffTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)

    def copied_example(self, name):
        source = self.base / name
        shutil.copytree(ROOT / "examples" / name, source)
        report, = (source / "reports").glob("*.json")
        return source, report

    def test_real_hero_package_verified_render_and_no_decision(self):
        root, report = self.copied_example("hero")
        before = judge._tree_digest(root)
        output = self.base / "review"
        review = build_handoff(report, root, output)
        self.assertEqual(review, package.verify(package.parse(package.read_file(output / "package.json")), root))
        self.assertEqual(package.read_file(output / "review.md"), package.markdown(review).encode("utf-8"))
        self.assertEqual(review["gate"], {"human_decision_required": True, "execution_enabled": False})
        self.assertEqual({p.name for p in output.iterdir()}, {"review.md", "package.json"})
        self.assertEqual(before, judge._tree_digest(root))
        with self.assertRaises(ValueError):
            approval.decide(review, root, review["sha256"], "approve", "Synthetic QA", "Not validated")
        text = io.StringIO()
        with redirect_stdout(text):
            print_handoff(review, output)
        self.assertIn("Recommendation", text.getvalue())
        self.assertIn(str(output / "review.md"), text.getvalue())
        self.assertIn(STOP, text.getvalue())
        with self.assertRaises(FileExistsError):
            build_handoff(report, root, output)

    def test_new_output_and_source_cannot_alias(self):
        root, report = self.copied_example("novel_stg")
        with self.assertRaisesRegex(ValueError, "outside"):
            build_handoff(report, root, root / "absolutely-not")
        alias = self.base / "alias"
        alias.symlink_to(root, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "Symlinks"):
            build_handoff(report, root, alias / "review")
        self.assertFalse((root / "absolutely-not").exists())

    def test_tampered_report_does_not_write_review(self):
        root, report = self.copied_example("hero")
        doc = json.loads(report.read_bytes())
        doc["summary"] = "Modified summary"
        report.write_text(json.dumps(doc))
        output = self.base / "review"
        with self.assertRaises(ValueError):
            build_handoff(report, root, output)
        self.assertFalse(output.exists())

    def test_snapshot_produces_a_package_in_private_copy(self):
        root, report = self.copied_example("novel_stg")
        before = judge._tree_digest(root)
        parent = self.base / "judge"
        data = json.loads(report.read_text())
        output = io.StringIO()
        # Exercise the real copy, package construction and artifact verification.
        # The investigation itself is the sealed fixture, not a fabricated result.
        with patch.object(judge, "JUDGE", parent), patch.object(judge, "check_batch", return_value=data["alert"]), \
                patch.object(judge, "investigate", return_value=data) as investigation, \
                patch.object(judge, "show"), redirect_stdout(output):
            self.assertEqual(judge.run_snapshot(root, "2026-12-20", None), 0)
        work, = parent.iterdir()
        self.assertEqual(investigation.call_args.kwargs["runtime_root"], work / "platform")
        review = package.parse(package.read_file(work / "review" / "package.json"))
        self.assertEqual(package.verify(review, work / "platform"), review)
        self.assertFalse(review["gate"]["execution_enabled"])
        self.assertEqual(before, judge._tree_digest(root))
        self.assertIn(STOP, output.getvalue())

    def test_snapshot_checks_source_even_when_no_alert(self):
        root = self.base / "source"
        root.mkdir()
        file = root / "sample"
        file.write_text("initial")
        parent = self.base / "judge"
        before = judge._tree_digest(root)
        out = io.StringIO()
        with patch.object(judge, "JUDGE", parent), patch.object(judge, "check_batch", return_value=None), \
                redirect_stdout(out):
            self.assertEqual(judge.run_snapshot(root, "2026-12-20", None), 0)
        work, = parent.iterdir()
        self.assertFalse((work / "review").exists())
        self.assertEqual(before, judge._tree_digest(root))
        self.assertIn("Source runtime unchanged", out.getvalue())
        self.assertNotIn(STOP, out.getvalue())

        def mutate(_platform, _date):
            file.write_text("modified")
            return None
        with patch.object(judge, "JUDGE", parent), patch.object(judge, "check_batch", side_effect=mutate):
            self.assertEqual(judge.run_snapshot(root, "2026-12-20", None), 2)

    def test_snapshot_rejects_output_inside_source_and_symlink(self):
        root = self.base / "source"
        root.mkdir()
        (root / "sample").write_text("initial")
        with patch.object(judge, "JUDGE", root / "output"):
            self.assertEqual(judge.run_snapshot(root, "2026-12-20", None), 2)
        self.assertFalse((root / "output").exists())
        (root / "link").symlink_to(root / "sample")
        with patch.object(judge, "JUDGE", self.base / "judge"):
            self.assertEqual(judge.run_snapshot(root, "2026-12-20", None), 2)

    def test_demo_checks_source_after_failed_investigation(self):
        def fixture(_scenario, seed, runtime, investigate):
            self.assertFalse(investigate)
            runtime.root.mkdir()
            (runtime.root / "ground_truth.json").write_text("{}")
            return {"alert": {"name": "test"}, "truth": {}}
        parent = self.base / "demos"
        with patch.object(level2_demo, "run_scenario", side_effect=fixture), \
                patch.object(level2_demo, "inputs_fingerprint", side_effect=["before", "after"]), \
                patch.object(level2_demo, "investigate", side_effect=RuntimeError("Synthetic failure")):
            with self.assertRaisesRegex(ValueError, "inventory changed"):
                level2_demo.run_demo("hero", 1, parent)
        work, = parent.iterdir()
        self.assertFalse((work / "review").exists())
        self.assertFalse((work / "demo_summary.json").exists())

    def test_new_judge_run_cannot_pass_reveal_without_required_package(self):
        root, report = self.copied_example("hero")
        judge_parent = self.base / "judge"
        run = judge_parent / "run-test"
        run.mkdir(parents=True)
        shutil.move(root, run / "platform")
        report_path = run / "platform" / report.relative_to(root)
        (run / "sealed").mkdir()
        oracle = run / "sealed" / "oracle.json"
        oracle.write_text("{}")
        doc = json.loads(report_path.read_text())
        meta = {"report": str(report_path.relative_to(run)), "report_sha256": judge._sha(report_path),
                "envelope_sha256": doc["envelope"]["sha256"], "review_required": True,
                "oracle_sha256": hashlib.sha256(oracle.read_bytes()).hexdigest(),
                "inputs_sha256": "fixture-input-fingerprint"}
        (run / "run.json").write_text(json.dumps(meta))
        text = io.StringIO()
        with patch.object(judge, "JUDGE", judge_parent), \
                patch("blind_benchmark.inputs_fingerprint", return_value="fixture-input-fingerprint"), \
                redirect_stdout(text):
            self.assertEqual(judge.reveal("run-test"), 2)
        self.assertIn("Level 2 handoff did not verify", text.getvalue())
        self.assertIn("Not scored", text.getvalue())

    def test_demo_offline_environment_disables_preconfigured_model_and_replay(self):
        with patch.dict(os.environ, {
            "CHRONICLE_LLM_BASE_URL": "https://example.invalid/v1",
            "CHRONICLE_LLM_API_KEY": "test-do-not-send",
            "CHRONICLE_LLM_MODEL": "example",
            "CHRONICLE_PYTHON_REPLAY": "sandbox",
            "UNRELATED_SETTING": "retained",
        }):
            level2_demo.offline_environment()
            self.assertNotIn("CHRONICLE_LLM_BASE_URL", os.environ)
            self.assertNotIn("CHRONICLE_LLM_API_KEY", os.environ)
            self.assertNotIn("CHRONICLE_LLM_MODEL", os.environ)
            self.assertNotIn("CHRONICLE_PYTHON_REPLAY", os.environ)
            self.assertEqual(os.environ["UNRELATED_SETTING"], "retained")
            self.assertEqual(os.environ["DO_NOT_TRACK"], "1")


if __name__ == "__main__":
    unittest.main()

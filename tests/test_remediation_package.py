import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from investigator.evidence import EvidenceStore, seal
from remediation import approval, package


class PackageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.report = self.root / "sample.json"
        self.log = self.root / "sample.evidence.jsonl"
        self.store = EvidenceStore(self.log)
        self.store.record("inspection", {}, "", {"observed": 1}, "Synthetic")
        self.save("insufficient_evidence")

    def save(self, verdict):
        self.report.write_text(json.dumps(seal({
            "incident_id": "sample", "verdict": verdict, "root_causes": [],
        }, self.store)))

    def test_deterministic_and_no_unsupported_approval(self):
        first = package.build(self.report, self.root)
        self.assertEqual(first, package.build(self.report, self.root))
        self.assertEqual(first["status"], "insufficient_evidence")
        self.assertEqual(package.verify(first, self.root), first)
        with self.assertRaises(ValueError):
            approval.decide(first, self.root, first["sha256"], "approve", "Reviewer", "No evidence")
        record = approval.decide(first, self.root, first["sha256"], "reject", "Reviewer", "No evidence")
        self.assertFalse(record["execution_enabled"])
        self.assertEqual(record["actor_verification"], "self_declared")
        with self.assertRaises(ValueError):
            approval.decide(first, self.root, "0" * 64, "reject", "Reviewer", "Wrong package")

    def test_forged_log_symlink_and_package_tampering(self):
        review = package.build(self.report, self.root)
        forged = copy.deepcopy(review)
        forged["gate"]["execution_enabled"] = True
        forged["sha256"] = package.digest({k: v for k, v in forged.items() if k != "sha256"})
        with self.assertRaises(ValueError):
            package.verify(forged, self.root)
        original = self.log.read_bytes()
        self.log.write_bytes(original.replace(b"Synthetic", b"Changed"))
        with self.assertRaises(ValueError):
            package.build(self.report, self.root)
        self.log.unlink()
        (self.root / "alternate.jsonl").write_bytes(original)
        self.log.symlink_to("alternate.jsonl")
        with self.assertRaises(ValueError):
            package.build(self.report, self.root)

    def test_approval_requires_validated_unchanged_source(self):
        proposal = {key: "synthetic" for key in package.FIELDS}
        proposal["evidence_ids"] = ["ev-0001"]
        with patch("remediation.planner.recommend", return_value={"recommendations": [proposal]}), \
             patch("remediation.validation.validate_recommendation") as validation:
            for status, unchanged, allowed in [("blocked", True, False), ("validated", False, False),
                                                ("validated", True, True)]:
                validation.return_value = {"status": status, "source_unchanged": unchanged}
                review = package.build(self.report, self.root)
                self.assertIn("AWAITING HUMAN REVIEW", package.markdown(review))
                if allowed:
                    decision = approval.decide(review, self.root, review["sha256"], "approve", "A", "Synthetic")
                    self.assertFalse(decision["execution_enabled"])
                else:
                    with self.assertRaises(ValueError):
                        approval.decide(review, self.root, review["sha256"], "approve", "A", "Synthetic")

    def test_output_cannot_overwrite(self):
        directory = package.output_directory(self.root / "new")
        output = directory / "decision.json"
        package.write_new(output, b"first")
        with self.assertRaises(FileExistsError):
            package.write_new(output, b"replacement")
        self.assertEqual(output.read_bytes(), b"first")

    def test_malformed_sealed_proof_is_rejected(self):
        self.report.write_text(json.dumps(seal({
            "incident_id": "sample", "verdict": "incident",
            "root_causes": [{"id": "cause", "proof": ["invalid"]}],
        }, self.store)))
        with self.assertRaisesRegex(ValueError, "proof shape"):
            package.load_report(self.report, self.root)

    def test_secure_read_refuses_symlink_component(self):
        original = self.root / "original"
        original.mkdir()
        (original / "report.json").write_bytes(b"synthetic")
        alternate = self.root / "alias"
        alternate.symlink_to(original, target_is_directory=True)
        self.assertEqual(package.read_file(original / "report.json"), b"synthetic")
        with self.assertRaises(ValueError):
            package.read_file(alternate / "report.json")

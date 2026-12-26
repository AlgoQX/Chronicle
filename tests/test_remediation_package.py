import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from investigator.evidence import EvidenceStore, seal
from remediation import approval, package, context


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
        # Synthetic evidence is sealed before deriving the candidate; only the
        # replay outcome is mocked to test approval policy independently.
        faulty, parent, filename = "a"*40, "b"*40, "model.sql"
        change = self.store.record("git_changes", {}, "", {"commits": [{"sha": faulty,
            "parent_sha": parent, "parents": [parent], "files": [filename]}]}, "Synthetic change").id
        for revision, source in ((faulty, "select 1 where false\n"), (parent, "select 1\n")):
            self.store.record("git_show", {"sha": revision, "path": filename}, "",
                              {"sha": revision, "path": filename, "content": source}, "Synthetic file")
        self.save("incident")
        source = json.loads(self.report.read_text())
        known = {e["id"]:e for e in source["evidence"]}
        candidate = context.revision_context({"commit":faulty, "supporting":[change]},known)
        self.assertEqual(candidate["status"], "available")
        proposal = {key: "synthetic" for key in package.FIELDS}
        proposal["change_type"] = "code_revision"
        proposal["evidence_ids"] = candidate["evidence_ids"]
        with patch("remediation.planner.recommend", return_value={"recommendations": [proposal]}), \
             patch("remediation.validation.validate_recommendation") as validation:
            for status, unchanged, exact, allowed in [("blocked", True, True, False),
                ("validated", False, True, False), ("validated", True, False, False),
                ("validated", True, True, True)]:
                proposal["revision_candidate"] = candidate if exact else {"status":"unavailable","diffs":[]}
                validation.return_value = {"status": status, "source_unchanged": unchanged}
                review = package.build(self.report, self.root)
                self.assertEqual(review["recommendations"][0]["approval_eligibility"]["eligible"], allowed)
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

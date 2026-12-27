"""Evidence-bound human review packages. Hashes are integrity checks, not signatures."""
from __future__ import annotations

import errno
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile

from investigator.evidence import verify_artifacts, verify_report

MAX_BYTES = 20 * 1024 * 1024
FIELDS = ("id", "cause_id", "category", "stage", "evidence_ids", "proposed_action",
          "change_type", "affected_scope", "risk", "impact", "validation_plan",
          "rollback_plan", "limitations", "diagnosis", "revision_candidate", "affected_batches", "access_review")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def checked_path(path):
    path = Path(os.path.abspath(path))
    for component in (path, *path.parents):
        if component.is_symlink():
            raise ValueError("Symlinks are not allowed")
    return path


def read_file(path):
    path = Path(os.path.abspath(path))
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(path.anchor, directory_flags)
    try:
        for component in path.parts[1:-1]:
            child = os.open(component, directory_flags, dir_fd=parent)
            os.close(parent)
            parent = child
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENOTDIR):
            raise ValueError("File path contains an unsafe component") from error
        raise
    finally:
        os.close(parent)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Expected a regular file")
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("File exceeds size limit")
    return raw


def parse(raw):
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError("Duplicate JSON key")
            obj[key] = value
        return obj
    return json.loads(raw, object_pairs_hook=unique)


def load_report(report_path, root):
    root = checked_path(root)
    report_path = checked_path(report_path)
    if not root.is_dir() or not report_path.is_relative_to(root) or report_path.suffix != ".json":
        raise ValueError("Report must be a JSON file inside the proof root")
    log = report_path.with_suffix(".evidence.jsonl")
    before = read_file(log)
    raw = read_file(report_path)
    report = parse(raw)
    if not isinstance(report, dict):
        raise ValueError("Expected a report object")
    causes = report.get("root_causes", [])
    if not isinstance(causes, list) or any(
        not isinstance(cause, dict)
        or (cause.get("proof") is not None and not isinstance(cause["proof"], dict))
        for cause in causes
    ):
        raise ValueError("Invalid sealed report cause or proof shape")
    records = [parse(line) for line in before.decode("utf-8").splitlines() if line.strip()]
    if verify_report(report) or canonical(records) != canonical(report["evidence"]) or verify_artifacts(report, root):
        raise ValueError("Source report, evidence log, or proof artifacts failed verification")
    return report, {
        "report": report_path.relative_to(root).as_posix(),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "envelope_sha256": report["envelope"]["sha256"],
        "evidence_head": report["envelope"]["evidence_head"],
        "evidence_log_sha256": hashlib.sha256(before).hexdigest(),
    }


def approval_eligibility(item):
    """Validation of a witness and review readiness are distinct gates."""
    validation = item.get("validation")
    if (not isinstance(validation, dict) or validation.get("status") != "validated"
            or validation.get("source_unchanged") is not True):
        return {"eligible": False, "reason": "A validated actionable witness and unchanged source are required."}
    candidate = item.get("revision_candidate")
    if (item.get("change_type") != "code_revision" or not isinstance(candidate, dict)
            or candidate.get("status") != "available" or not candidate.get("diffs")
            or not candidate.get("faulty_commit") or not candidate.get("parent_commit")):
        return {"eligible": False, "reason": "An exact reviewed faulty-to-parent diff from sealed Git evidence is required; rebuild from a new report if evidence is missing."}
    return {"eligible": True, "reason": "Validated witness, unchanged source and exact reviewed diff; approval remains advisory and self-declared."}


def build(report_path, root):
    from .planner import recommend
    from .validation import validate_recommendation

    report, source = load_report(report_path, root)
    plan = recommend(report)
    known = {record["id"] for record in report["evidence"]}
    items = []
    for recommendation in plan["recommendations"]:
        item = {field: recommendation[field] for field in FIELDS}
        if not item["evidence_ids"] or any(ref not in known for ref in item["evidence_ids"]):
            raise ValueError("Recommendation references missing evidence")
        item["validation"] = validate_recommendation(report, recommendation, checked_path(root))
        item["approval_eligibility"] = approval_eligibility(item)
        items.append(item)
    if len({item["id"] for item in items}) != len(items):
        raise ValueError("Duplicate recommendation id")
    package = {
        "schema": 2, "source": source, "recommendations": items,
        "status": "awaiting_human_review" if items else "no_change",
        "gate": {"human_decision_required": True, "execution_enabled": False},
        "next_evidence_needed": plan.get("next_evidence_needed", []),
        "limitations": ["Offline hashes prove consistency, not source authenticity or human identity.",
                        "This package never executes changes."],
    }
    if not items and plan.get("verdict") != "false_alarm":
        package["status"] = "insufficient_evidence"
    if load_report(report_path, root)[1] != source:
        raise ValueError("Source changed while the package was being built")
    return {**package, "sha256": digest(package)}


def verify(package, root):
    if not isinstance(package, dict):
        raise ValueError("Expected a package object")
    if package.get("schema") != 2:
        raise ValueError("Review package uses an earlier policy; rebuild from the original sealed report and review the new hash")
    body = {key: value for key, value in package.items() if key != "sha256"}
    if package.get("sha256") != digest(body):
        raise ValueError("Approval package seal mismatch")
    source = body["source"]["report"]
    rel = Path(source)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError("Package report path escapes the proof root")
    expected = build(checked_path(root) / rel, root)
    if canonical(expected) != canonical(package):
        raise ValueError("Package no longer matches the verified source and policy")
    return package


def markdown(package):
    lines = ["# Chronicle remediation review", "", f"Status: {package['status'].replace('_', ' ').upper()}",
             f"Package SHA-256: `{package['sha256']}`",
             f"Report envelope SHA-256: `{package['source']['envelope_sha256']}`",
             "", "Human decision required. This package cannot execute any change.", ""]
    for item in package["recommendations"]:
        lines.extend([f"## {item['id']}", ""])
        # Put the cited diagnosis, exact revision/diff, action and decision
        # eligibility first; preserve every sealed field and safe indentation.
        first = ("diagnosis", "revision_candidate", "proposed_action", "approval_eligibility")
        for key in (*first, *(k for k in FIELDS[1:] if k not in first), "validation"):
            # Indented text prevents strings from becoming Markdown instructions/HTML.
            value = item[key]
            lines.extend([f"**{key.replace('_', ' ').title()}**", ""])
            if key == "revision_candidate" and isinstance(value, dict):
                # Show real multiline diff rather than a JSON-escaped one-line string.
                # Indent every row so untrusted file text cannot become Markdown.
                metadata = {k: v for k, v in value.items() if k != "diffs"}
                lines.extend("    " + row for row in json.dumps(metadata, ensure_ascii=False, indent=2, sort_keys=True).splitlines())
                for candidate in value.get("diffs", []):
                    lines.extend(["", "    For review, not applied:"])
                    details = {k: v for k, v in candidate.items() if k != "unified_diff"}
                    lines.extend("    " + row for row in json.dumps(details, ensure_ascii=False, indent=2, sort_keys=True).splitlines())
                    lines.extend("    " + row for row in candidate["unified_diff"].splitlines())
                lines.append("")
            else:
                lines.extend([*("    " + row for row in json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True).splitlines()), ""])
    if package["next_evidence_needed"]:
        lines.extend(["## Next evidence needed", "", *("    " + item for item in package["next_evidence_needed"]), ""])
    lines.extend(["## Limitations", "", *("- " + line for line in package["limitations"])])
    return "\n".join(lines) + "\n"


def output_directory(path):
    path = checked_path(path)
    path.mkdir(mode=0o700)
    return path


def write_new(path, data):
    path = checked_path(path)
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path, follow_symlinks=False)
    finally:
        os.unlink(temporary)

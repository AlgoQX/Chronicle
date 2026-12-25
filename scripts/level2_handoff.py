"""Shared, verified Level 2 artifact handoff. This code never records a decision."""

from __future__ import annotations

import json
from pathlib import Path
from remediation import package

STOP = "Stopped at human approval. Nothing was applied."


def build_handoff(report_path: Path, source_root: Path, output: Path) -> dict:
    """Read verified evidence, write a separate proposal, and verify the persisted JSON.

    Every invocation needs a new output directory. No approval or execution occurs,
    including when the proposal's isolated validation succeeds.
    """
    root = package.checked_path(source_root)
    output = package.checked_path(output)
    if output.is_relative_to(root):
        raise ValueError("Review output must be outside the evidence root")
    review = package.build(report_path, root)
    if review.get("gate") != {"human_decision_required": True, "execution_enabled": False}:
        raise ValueError("Unsafe remediation gate")
    output = package.output_directory(output)
    package.write_new(output / "package.json", package.canonical(review) + b"\n")
    persisted = package.parse(package.read_file(output / "package.json"))
    if package.verify(persisted, root) != review:
        raise ValueError("Persisted package does not match its verified source")
    # Render from the actual persisted canonical object: the human-readable
    # view must match the downloadable JSON even when input key order differs.
    package.write_new(output / "review.md", package.markdown(persisted).encode("utf-8"))
    if package.read_file(output / "review.md") != package.markdown(persisted).encode("utf-8"):
        raise ValueError("Persisted Markdown does not match the verified package")
    return persisted


def print_handoff(review: dict, output: Path) -> None:
    """Print the actual sealed package, not a scenario-specific canned summary."""
    print(f"Level 2 status: {review['status']}")
    for item in review["recommendations"]:
        # JSON quoting escapes terminal control characters in retrieved evidence.
        action = json.dumps(item["proposed_action"], ensure_ascii=True)
        print(f"  Recommendation {item['id']}: {action}")
        validation = item["validation"]
        print(f"  Validation: {validation['status']}; source unchanged: {validation.get('source_unchanged')}")
    if not review["recommendations"]:
        print("  No actionable recommendation in the verified evidence.")
        for gap in review.get("next_evidence_needed", []):
            print(f"  Evidence needed: {json.dumps(gap, ensure_ascii=True)}")
    print(f"Package: {output / 'package.json'}")
    print(f"Human-readable review: {output / 'review.md'}")
    print(f"Verified package SHA-256: {review['sha256']}")
    print(STOP)

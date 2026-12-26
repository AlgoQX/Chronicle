"""A separate, explicitly attributed human review record, never an executor."""
from datetime import datetime, timezone

from .package import approval_eligibility, digest, verify

DECISIONS = ("approve", "reject", "request_changes")


def decide(package, root, expected_sha256, decision, actor, reason):
    if decision not in DECISIONS:
        raise ValueError("Choose an explicit decision")
    if not all(isinstance(value, str) and 0 < len(value.strip()) <= limit
               for value, limit in ((actor, 200), (reason, 4000))):
        raise ValueError("Actor and reason are required")
    if not isinstance(package, dict) or package.get("sha256") != expected_sha256:
        raise ValueError("Decision must bind the exact reviewed package hash")
    verify(package, root)
    if decision == "approve" and (
        package["status"] != "awaiting_human_review"
        or not package["recommendations"]
        or any(approval_eligibility(item)["eligible"] is not True for item in package["recommendations"])
    ):
        raise ValueError("Approval requires a validated actionable package with unchanged source and exact sealed reviewed revision diff")
    record = {
        "schema": 1, "package_sha256": expected_sha256, "decision": decision,
        "actor": actor.strip(), "reason": reason.strip(),
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "actor_verification": "self_declared", "execution_enabled": False,
    }
    return {**record, "sha256": digest(record)}

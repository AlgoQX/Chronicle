"""Deterministic remediation recommendations from a sealed incident report.

This module has no platform adapter, model, subprocess, or execution path. A
recommendation is a proposal for human review, never permission to mutate data.
Envelope verification is tamper evidence, not proof of an authenticated origin.
"""
from __future__ import annotations

import re

from investigator.evidence import verify_report

_ID = re.compile(r"[A-Za-z0-9_-]{1,100}\Z")
_COUNTS = ("lost", "duplicated", "partial", "extra")
_HARD = {"asiddha", "kalatita", "savyabhicara", "viruddha"}
_OPERATIONS = {
    "pipeline_run_missing": "Obtain the scheduler run record and task-level logs for the alerted batch.",
    "pipeline_run_failed": "Obtain the failed task output and deployed revision; reproduce the failure in isolation.",
    "empty_batch": "Reconcile the upstream source delivery and require a verified nonempty manifest before considering a rerun.",
    "volume_drop": "Confirm source-side delivery totals and compare the same time window before proposing a repair.",
    "source_count_mismatch": "Reconcile the source manifest with delivered record identities and source acknowledgements.",
    "run_record_mismatch": "Reconcile recorded run counts against independently retained landing data.",
    "contradictory_terminal_state": "Resolve run status versus terminal task logs; confirm an explicit recovery or failure.",
}


def _valid_id(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _list(value):
    return value if isinstance(value, list) else []


def _ids(values, known):
    return list(dict.fromkeys(v for v in values if isinstance(v, str) and v in known))


def _check_pass(cause, check):
    return any(isinstance(c, dict) and c.get("check") == check and c.get("result") == "pass"
               for c in _list(cause.get("critic")))


def _clean_counts(value):
    return (isinstance(value, dict) and all(type(value.get(k)) is int and value[k] >= 0 for k in _COUNTS))


def _positive_replay(cause, known):
    p = cause.get("proof")
    if not isinstance(p, dict) or p.get("kind") != "causal_replay" or p.get("reproduced") is not True:
        return False
    expected, faulty, control = (p.get(k) for k in ("expected_defect", "faulty_result", "control_result"))
    if not all(_clean_counts(v) for v in (expected, faulty, control)):
        return False
    if (not any(expected[k] for k in _COUNTS) or any(expected[k] != faulty[k] for k in _COUNTS)
            or any(control[k] for k in _COUNTS)):
        return False
    # The sealed artifact manifest must agree with the retrieved artifact hash evidence.
    # This is not a filesystem verification; the subsequent validation step verifies local bytes.
    art = known.get(p.get("artifact_evidence")) if isinstance(p.get("artifact_evidence"), str) else None
    manifest = p.get("artifacts")
    return (isinstance(art, dict) and art.get("tool") == "artifact_hashes"
            and isinstance(manifest, dict) and bool(manifest) and art.get("result") == manifest
            and isinstance(p.get("sql_evidence"), str) and p["sql_evidence"] in known
            and p.get("replay_mode") in ("identical_inputs", "counterfactual_input"))


def _permission_evidence(cause, known):
    """Return only the prefixes corroborated by all three independent evidence types."""
    evs = [known[i] for i in _ids(_list(cause.get("supporting")), known)]
    by_tool = {e["tool"]: e.get("result") for e in evs if isinstance(e.get("tool"), str)}
    audit = _list(by_tool.get("iam_audit"))
    logs = by_tool.get("logs")
    profile = by_tool.get("profile")
    if not (isinstance(logs, dict) and isinstance(profile, dict) and _check_pass(cause, "viruddha")):
        return ()
    # Require the same removed prefix to appear in AccessDenied telemetry and the
    # independently reconciled region to be entirely missing.
    removed = {p for a in audit if isinstance(a, dict) for p in _list(a.get("removed"))
               if isinstance(p, str) and re.fullmatch(r"landing/[A-Za-z0-9_-]+/", p)}
    denied = {l["fields"].get("prefix") for l in _list(logs.get("lines")) if isinstance(l, dict)
              and l.get("event") == "list_failed" and isinstance(l.get("fields"), dict)
              and isinstance(l["fields"].get("prefix"), str)
              and "AccessDenied" in str(l["fields"].get("error", ""))}
    missing = {"landing/" + r["region"] + "/" for r in _list(profile.get("regions"))
               if isinstance(r, dict) and isinstance(r.get("region"), str)
               and type(r.get("total")) is int and r["total"] > 0
               and type(r.get("missing")) is int and r["missing"] == r["total"]}
    return tuple(sorted(removed & denied & missing))


def _proposal(cause, known):
    category, stage = cause["category"], cause["stage"]
    proof = cause.get("proof") if isinstance(cause.get("proof"), dict) else {}
    replay = _positive_replay(cause, known)
    limitations = ["Human approval is required; nothing is applied.",
                   "The report seal checks integrity, not source authenticity; independently verify production provenance."]
    if replay:
        limitations.append("Replay is limited to its captured evidence and does not prove live production rollout safety.")
    else:
        limitations.append("No validated causal replay is available; do not deploy a change from discrepancy alone.")
    evidence_ids = _ids(_list(cause.get("supporting")) +
                        [proof.get(k) for k in ("sql_evidence", "sample_evidence", "artifact_evidence")], known)
    rec = {
        "id": "REM-" + cause["id"], "cause_id": cause["id"], "category": category, "stage": stage,
        "evidence_ids": evidence_ids,
        "proposed_action": "Gather independently corroborating causal evidence and reproduce the defect in an isolated copy before selecting a repair.",
        "change_type": "investigation_only",
        "affected_scope": f"Reported stage {stage}; confirmed incident batch only until broader blast radius is assessed.",
        "risk": {"level": "low", "reason": "Read-only evidence gathering; no production change is proposed."},
        "impact": "No production impact from this recommendation; the defect remains unresolved.",
        "validation_plan": ["Confirm source report provenance and artifact integrity.",
                            "Acquire missing evidence and compare the failed batch with a healthy control in isolation."],
        "rollback_plan": ["No production change to roll back; discard the isolated investigation copy."],
        "limitations": limitations,
    }
    # A model-derived claim must meet the same positive proof requirement, including for IAM.
    if cause.get("source") == "model" and not replay:
        return rec
    if replay and proof.get("replay_mode") == "identical_inputs" and category in (
            "code_change", "retry_replay_bug", "tz_partition"):
        specific = {
            "code_change": "Review a scoped restoration of the parent/control SQL behavior at the affected stage.",
            "retry_replay_bug": "Review a scoped restoration of the parent/control retry behavior so the failed chunk is replayed exactly once.",
            "tz_partition": "Review a scoped restoration of the parent/control partition logic using the intended business timezone.",
        }[category]
        rec.update(proposed_action=specific + " Prepare a candidate revision; do not blindly revert unrelated changes.",
                   change_type="code_revision",
                   risk={"level": "high", "reason": "A stage revision can change downstream data semantics; an isolated replay is not a deployment test."},
                   impact="Expected to remove the reproduced discrepancy within the tested scope; downstream and historical effects remain to be measured.",
                   validation_plan=["Verify the retained proof bundle and original report before testing.",
                                    "Compare candidate parent/control behavior with the faulty version against the same masked inputs.",
                                    "Require zero missing, duplicate, partial and extra identities for the repaired contract; check downstream contracts and unaffected control batches.",
                                    "Review schema compatibility, performance and replay/backfill idempotency before human rollout approval."],
                   rollback_plan=["Retain the exact current revision and a restorable affected-batch snapshot before any separate approved change.",
                                  "If validation fails, discard the candidate. If a later independently approved rollout regresses, restore the retained targeted revision and affected snapshot through the operator's rollback process."])
    elif replay and category == "unknown_pin_dropped" and proof.get("replay_mode") == "counterfactual_input":
        rec.update(proposed_action="Verify the missing PIN keys against an authoritative reference source; review a scoped reference-data correction or explicit quarantine policy.",
                   change_type="reference_data",
                   risk={"level": "high", "reason": "Incorrect reference rows can misroute shipments or hide invalid inputs."},
                   impact="May account for events rejected by stale reference data; the counterfactual does not establish a production reference-data revision.",
                   validation_plan=["Verify authoritative reference provenance, key uniqueness and effective dates.",
                                    "Validate the candidate in isolation against known and unknown keys; all events must be accounted for without duplicate joins.",
                                    "Retest downstream shipment and rejection contracts before requesting approval."],
                   rollback_plan=["Retain the previous reference version and affected snapshot.",
                                  "Discard the candidate on validation failure; restore the retained version and snapshot if a separately approved rollout regresses."],
                   limitations=limitations + ["The control used counterfactual inputs; it is not evidence of a tested reference-data patch."])
    elif (category == "retry_replay_bug" and cause.get("source") == "engine"
          and not replay and _check_pass(cause, "viruddha") and _check_pass(cause, "kalatita")
          and isinstance(cause.get("commit"), str) and re.fullmatch(r"[a-f0-9]{40,64}", cause["commit"])
          and any(isinstance(e.get("result"), dict)
                  and any(isinstance(c, dict) and c.get("sha") == cause["commit"]
                          and "ingest.py" in _list(c.get("files"))
                          for c in _list(e["result"].get("commits")))
                  for e in (known[i] for i in evidence_ids) if e.get("tool") == "git_changes")):
        # A well-supported retry diagnosis without a causal replay is a targeted investigation,
        # not a validated code change. Preserve the proof gate and isolation requirements.
        rec.update(
            proposed_action="Investigate restoring failed-chunk offset semantics at the evidenced retry change; prepare a candidate only for review in isolation, so retries replay the failed chunk exactly once.",
            impact="The candidate might eliminate missing and duplicated identities caused by wrong-offset retry; this has not been reproduced or validated.",
            validation_plan=["Verify the implicated revision and retained evidence; preserve the exact affected batch and baseline revision.",
                             "Only in a safe approved isolated copy, compare the candidate and prior behavior on identical masked inputs and a recorded retry failure.",
                             "Require zero missing, duplicate, partial and extra identities, verify idempotent retry and healthy controls, then obtain independent review.",
                             "Block deployment approval until causal reproduction and candidate validation succeed."],
            rollback_plan=["Preserve the original revision and exact batch snapshot before any isolated candidate experiment.",
                           "Discard the candidate and isolated copy if validation fails; no production rollback is needed.",
                           "If a separately validated and approved future rollout regresses, the operator must restore the retained revision and affected snapshot using the approved rollback process."],
            limitations=limitations + ["The executable retry proof is unavailable or discrepancy-only; no Python replay was established."])
    elif category == "permission_revoked" and cause.get("source") == "engine" and (prefixes := _permission_evidence(cause, known)):
        scope = ", ".join(prefixes)
        rec.update(proposed_action=f"Ask the access owner to review restoration of the narrowly scoped prior read grant for the independently corroborated denied prefix(es): {scope}; never broaden privileges.",
                   affected_scope=f"Reported stage {stage}, confirmed incident batch and only the corroborated prefix(es): {scope}.",
                   change_type="access_policy",
                   risk={"level": "high", "reason": "Changing IAM affects access boundaries and requires the data owner and security reviewer."},
                   impact="May restore access to the evidenced missing region; other regions or stages are not guaranteed to recover.",
                   validation_plan=["Verify the denied prefix, intended principal, current and previous policy with the access owner.",
                                    "Review least-privilege policy diff and use a read-only access check in an isolated equivalent environment.",
                                    "Confirm affected identities reconcile and unrelated prefixes remain inaccessible before separately approving any repair."],
                   rollback_plan=["Retain the existing policy revision before considering an approved change.",
                                  "Discard the unapproved proposal on failure; if a separately approved grant regresses, restore the retained narrowly scoped policy through the authorized access owner."],
                   limitations=limitations + ["IAM change correlation is corroborated, but IAM state was not causally replayed."])
    return rec


def recommend(report: dict) -> dict:
    """Return stable, evidence-linked, human-review-only recommendations; fail closed."""
    result = {"incident_id": None, "verdict": None, "recommendations": [], "next_evidence_needed": [],
              "report_sha256": None, "integrity_verified": False}
    if not isinstance(report, dict):
        result["next_evidence_needed"].append("Supply a sealed incident report.")
        return result
    if _valid_id(report.get("incident_id")):
        result["incident_id"] = report["incident_id"]
    if report.get("verdict") in ("incident", "false_alarm", "insufficient_evidence"):
        result["verdict"] = report["verdict"]
    try:
        problems = verify_report(report)
    except (TypeError, ValueError, AttributeError, KeyError, OverflowError, RecursionError):
        problems = ["Invalid report structure"]
    if problems or not result["incident_id"] or not result["verdict"]:
        result["next_evidence_needed"].append("Verify and supply an intact sealed report from a trusted origin; no recommendations are made.")
        return result
    result["report_sha256"] = report["envelope"]["sha256"]
    result["integrity_verified"] = True
    known = {e["id"]: e for e in report["evidence"]}
    if result["verdict"] == "false_alarm":
        result["next_evidence_needed"].append("No change is recommended. Continue monitoring; collect new evidence if the anomaly persists or contracts fail.")
        return result
    for op in _list(report.get("operational")):
        if isinstance(op, dict) and isinstance(op.get("kind"), str):
            next_step = _OPERATIONS.get(op["kind"], "Review the operational finding and collect independent execution evidence.")
            if next_step not in result["next_evidence_needed"]:
                result["next_evidence_needed"].append(next_step)
    if result["verdict"] != "incident":
        result["next_evidence_needed"].append("Resolve report evidence gaps and independently reproduce a specific cause before proposing a change.")
        return result
    seen_ids, seen_causes = set(), set()
    for cause in _list(report.get("root_causes")):
        if not isinstance(cause, dict) or cause.get("establishes_cause") is not True or cause.get("role") != "cause":
            continue
        if not all(_valid_id(cause.get(k)) for k in ("id", "category", "stage")):
            continue
        if cause.get("source") not in ("engine", "model") or not _ids(_list(cause.get("supporting")), known):
            continue
        if not _check_pass(cause, "asiddha") or any(isinstance(c, dict) and isinstance(c.get("check"), str) and c["check"] in _HARD
                and c.get("result") == "fail" for c in _list(cause.get("critic"))):
            continue
        # Duplicate/corroborating entries never generate another remediation.
        commit = cause.get("commit") if isinstance(cause.get("commit"), str) else None
        identity = (cause["stage"], cause["category"], commit)
        if cause["id"] in seen_ids or identity in seen_causes:
            continue
        if cause.get("source") == "model" and not _positive_replay(cause, known):
            continue
        seen_ids.add(cause["id"])
        seen_causes.add(identity)
        result["recommendations"].append(_proposal(cause, known))
    if not result["recommendations"]:
        result["next_evidence_needed"].append("No supported establishing cause is eligible; corroborate a specific cause before selecting a remedy.")
    elif any(r["change_type"] == "investigation_only" for r in result["recommendations"]):
        result["next_evidence_needed"].append("Complete evidence collection and isolated causal replay for investigation-only recommendations.")
    return result

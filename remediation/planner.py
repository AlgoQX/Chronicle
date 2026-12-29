"""Deterministic remediation recommendations from a sealed incident report.

This module has no platform adapter, model, subprocess, or execution path. A
recommendation is a proposal for human review, never permission to mutate data.
Envelope verification is tamper evidence, not proof of an authenticated origin.
"""
from __future__ import annotations

import re
import math

from investigator.evidence import verify_report
from . import context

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


def _permission_evidence(report, cause, known):
    """Corroborate each prefix; never overwrite failing logs with a healthy run."""
    evs = context.references(cause, known)
    profiles = [e for e in evs if e.get("tool") == "profile" and isinstance(e.get("result"), dict)]
    logs = [e for e in evs if e.get("tool") == "logs" and isinstance(e.get("result"), dict)]
    audits = [e for e in evs if e.get("tool") == "iam_audit"]
    if not profiles or not logs or not audits or not _check_pass(cause, "viruddha"):
        return (), [], []
    alert = report.get("alert")
    batch = context.day(alert.get("batch_date")) if isinstance(alert, dict) else None
    if batch:
        runs = [(r, e["id"]) for e in known.values() if e.get("tool") == "runs"
                for r in _list(e.get("result")) if isinstance(r, dict)
                and r.get("batch_date") == batch and isinstance(r.get("run_id"), str)]
        run_ids = {r["run_id"] for r, _ in runs}
        if len(run_ids) != 1:
            return (), [], []
        profiles = [e for e in profiles if context.args(e).get("batch_date") == batch
                    and context.args(e).get("boundary") == cause.get("stage")]
        logs = [e for e in logs if context.args(e).get("run_id") in run_ids]
        run_refs = [i for _, i in runs]
    else:
        # Legacy reports may omit alert/run metadata. Only unambiguous single
        # cited observations can support a review-only, narrowly scoped lead.
        if len(profiles) != 1 or len(logs) != 1:
            return (), [], []
        run_refs = []
    removed = {}
    for e in audits:
        for a in _list(e.get("result")):
            if not isinstance(a, dict):
                continue
            for prefix in _list(a.get("removed")):
                if isinstance(prefix, str) and re.fullmatch(r"landing/[A-Za-z0-9_-]+/", prefix):
                    removed.setdefault(prefix, []).append((e["id"], a))
    denied = {}
    for e in logs:
        for l in _list(e["result"].get("lines")):
            fields = l.get("fields") if isinstance(l, dict) else None
            if (isinstance(fields, dict) and l.get("event") == "list_failed"
                    and isinstance(fields.get("prefix"), str) and "AccessDenied" in str(fields.get("error", ""))):
                denied.setdefault(fields["prefix"], []).append((e["id"], fields))
    missing = {}
    for e in profiles:
        for r in _list(e["result"].get("regions")):
            if (isinstance(r, dict) and isinstance(r.get("region"), str)
                    and type(r.get("total")) is int and r["total"] > 0
                    and type(r.get("missing")) is int and r["missing"] == r["total"]):
                missing.setdefault("landing/"+r["region"]+"/", []).append(e["id"])
    prefixes, refs, grants = [], [], []
    for prefix in sorted(removed.keys() & denied.keys() & missing.keys()):
        pairs = []
        for a_id, a in removed[prefix]:
            for l_id, f in denied[prefix]:
                principal, resource = a.get("principal"), a.get("resource")
                error = str(f.get("error", ""))
                role = None
                if batch:
                    # A failed-batch log must independently corroborate not just
                    # a prefix but the principal, resource and named read role.
                    if (not isinstance(principal, str) or not re.fullmatch(r"[A-Za-z0-9_.@-]{1,200}", principal)
                            or a.get("action") != "SetIamPolicy" or resource != "landing_bucket"):
                        continue
                    source_commit = a.get("source_commit")
                    if context.sha(cause.get("commit")) and (not isinstance(source_commit, str)
                            or not re.fullmatch(r"[0-9a-f]{7,40}", source_commit)
                            or not cause["commit"].startswith(source_commit)):
                        continue
                    match = re.search(r"AccessDenied:\s*"+re.escape(principal)+r" lacks ([A-Za-z0-9_.-]+) on "+re.escape(prefix)+r"(?:\s|$)", error)
                    if not match or match.group(1) != "objectViewer":
                        continue
                    role = match.group(1)
                pairs.append({"prefix": prefix, "principal": principal if isinstance(principal, str) else None,
                              "resource": resource if isinstance(resource, str) else None,
                              "role_from_denial": role, "evidence_ids": [a_id, l_id] + missing[prefix]})
        signatures = {(q["principal"], q["resource"], q["role_from_denial"]) for q in pairs}
        if pairs and len(signatures) == 1:
            prefixes.append(prefix)
            grant = dict(pairs[0])
            grant["evidence_ids"] = list(dict.fromkeys(i for q in pairs for i in q["evidence_ids"]))
            grants.append(grant)
            refs.extend(grant["evidence_ids"])
    return tuple(prefixes), list(dict.fromkeys(refs + run_refs)) if prefixes else [], grants


def _proposal(cause, known, report, build=None):
    category, stage = cause["category"], build["stage"] if build else cause["stage"]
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
    scoped = ([build["file"]] if build else ["infra/iam.tf"] if category == "permission_revoked"
              else ["ingest.py"] if category == "retry_replay_bug"
              else [f"dbt/models/{stage}.sql"] if category in ("code_change", "tz_partition") else None)
    revision = context.revision_context(cause, known, scoped_files=scoped)
    if category == "permission_revoked":
        revision["limitations"].append("The exact file reversal is context only; the proposal covers exclusively the independently corroborated grant, not unrelated changes.")
    batches = context.affected_batches(report, cause, known, stage, operational=bool(build))
    limitations.append("Affected batch dates describe observed violations of this stage; historical cause attribution and unobserved dates are not established.")
    evidence_ids = _ids(evidence_ids + revision["evidence_ids"] +
                        [i for b in batches for i in b["evidence_ids"]] +
                        (build["evidence_ids"] if build else []), known)
    rec = {
        "diagnosis": {"statement": cause.get("statement") if isinstance(cause.get("statement"), str) else None,
                      "confidence": cause.get("confidence") if type(cause.get("confidence")) in (int, float) and 0 <= cause["confidence"] <= 1 and math.isfinite(cause["confidence"]) else None,
                      "confidence_explanation": cause.get("confidence_explanation") if isinstance(cause.get("confidence_explanation"), str) else None,
                      "cause_id": cause["id"], "commit": revision["faulty_commit"],
                      "files": revision["changed_files"]},
        "revision_candidate": revision, "affected_batches": batches, "access_review": [],
        "id": "REM-" + cause["id"], "cause_id": cause["id"], "category": category, "stage": stage,
        "evidence_ids": evidence_ids,
        "proposed_action": "Gather independently corroborating causal evidence and reproduce the defect in an isolated copy before selecting a repair.",
        "change_type": "investigation_only",
        "affected_scope": (f"Reported stage {stage}; observed affected batch dates are listed separately. "
                           "Historical cause attribution and unobserved dates are not established." if batches else
                           f"Reported stage {stage}; confirmed incident batch only until broader blast radius is assessed."),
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
    if build:
        rec.update(proposed_action=f"Review restoring the prior behavior of {build['file']} at the recorded parent revision; remove only the evidenced unsupported column {build['identifier']} or obtain an independently validated schema migration.",
                   change_type="operational_restore",
                   risk={"level": "high", "reason": "Restoring a model may affect downstream schemas; a failed build has not been reproduced."},
                   impact="May restore the failed dbt build; no recovery or downstream result has been validated.",
                   validation_plan=["Confirm the failed run, model, column and exact cited revision; confirm all dependent schema contracts.",
                                    "Prepare a scoped candidate only in an isolated copy. Re-run the failing dbt model and downstream tests; compare unaffected and affected batches.",
                                    "Do not approve until independently validated; preserve schema and data compatibility."],
                   rollback_plan=["Retain the exact pre-change revision and affected batch snapshot; discard the isolated candidate if the build or contracts fail.",
                                  "No live rollback has been performed. A separately authorized rollout must have a tested operator restoration plan."],
                   limitations=limitations + ["The build failure was correlated with the error and change record, not replayed."])
    elif replay and proof.get("replay_mode") == "identical_inputs" and category in (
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
    elif category == "permission_revoked" and cause.get("source") == "engine" and (permission := _permission_evidence(report, cause, known))[0]:
        prefixes, permission_refs, grants = permission
        rec["access_review"] = grants
        rec["evidence_ids"] = _ids(rec["evidence_ids"] + permission_refs, known)
        scope = ", ".join(prefixes)
        detail = "; ".join(f"{g['principal']} / {g['resource']} / {g['role_from_denial']} / {g['prefix']}"
                           for g in grants if g["principal"] and g["resource"] and g["role_from_denial"])
        rec.update(proposed_action=f"Ask the access owner to review restoration of the narrowly scoped prior read grant for the independently corroborated denied prefix(es): {scope}; never broaden privileges."
                   + (f" Observed denied grant: {detail}." if detail else " Principal and role need independent verification."),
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


def _operational_steps(report, known, verified_builds=()):
    """Do not request evidence already retrieved for the exact failed run.

    A verified build context here is from an establishing accepted engine
    cause, with the matching failure output and deployed revision. The
    operational finding must cite both matching records; unrelated or missing
    records keep the original evidence request.
    """
    steps = []
    for op in _list(report.get("operational")):
        if not isinstance(op, dict) or not isinstance(op.get("kind"), str):
            continue
        kind = op["kind"]
        step = _OPERATIONS.get(kind, "Review the operational finding and collect independent execution evidence.")
        refs = set(_ids(_list(op.get("evidence")), known))
        if kind == "pipeline_run_failed" and any(
                {known[i].get("tool") for i in refs.intersection(build["evidence_ids"])} >= {"runs", "sql"}
                for build in verified_builds):
            step = ("Use the captured failed task output and recorded deployed revision; reproduce the failure "
                    "in isolation and verify downstream contracts.")
        if step not in steps:
            steps.append(step)
    return steps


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
    if result["verdict"] != "incident":
        result["next_evidence_needed"].extend(_operational_steps(report, known))
        result["next_evidence_needed"].append("Resolve report evidence gaps and independently reproduce a specific cause before proposing a change.")
        return result
    seen_ids, seen_causes = set(), set()
    verified_builds = []
    for cause in _list(report.get("root_causes")):
        if not isinstance(cause, dict) or cause.get("establishes_cause") is not True or cause.get("role") != "cause":
            continue
        if not all(_valid_id(cause.get(k)) for k in ("id", "category")):
            continue
        build = context.build_failure(report, cause, known) if cause.get("category") == "build_break" else None
        if (cause.get("category") == "build_break" and not build) or (not build and not _valid_id(cause.get("stage"))):
            continue
        if cause.get("source") not in ("engine", "model") or not _ids(_list(cause.get("supporting")), known):
            continue
        if not _check_pass(cause, "asiddha") or any(isinstance(c, dict) and isinstance(c.get("check"), str) and c["check"] in _HARD
                and c.get("result") == "fail" for c in _list(cause.get("critic"))):
            continue
        # Duplicate/corroborating entries never generate another remediation.
        commit = cause.get("commit") if isinstance(cause.get("commit"), str) else None
        identity = (build["stage"] if build else cause["stage"], cause["category"], commit)
        if cause["id"] in seen_ids or identity in seen_causes:
            continue
        if cause.get("source") == "model" and not _positive_replay(cause, known):
            continue
        seen_ids.add(cause["id"])
        seen_causes.add(identity)
        result["recommendations"].append(_proposal(cause, known, report, build))
        if build:
            verified_builds.append(build)
    result["next_evidence_needed"].extend(_operational_steps(report, known, verified_builds))
    if not result["recommendations"]:
        result["next_evidence_needed"].append("No supported establishing cause is eligible; corroborate a specific cause before selecting a remedy.")
    elif any(r["change_type"] == "investigation_only" for r in result["recommendations"]):
        result["next_evidence_needed"].append("Complete evidence collection and isolated causal replay for investigation-only recommendations.")
    return result

"""Evidence-linked observations, not inferred event/deployment times."""
from __future__ import annotations

import datetime as dt
import json
import re


_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})?\Z")
_SHA = re.compile(r"[0-9a-f]{40}\Z")


def _rows(value):
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _day(value):
    if not isinstance(value, str) or not _DATE.fullmatch(value):
        return None
    try:
        return dt.date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def _text(value):
    # Already masked evidence, not model prose. Do not copy arbitrary nested
    # data into a short event label.
    return value if isinstance(value, str) and 0 < len(value) <= 256 else None


def _time(value):
    """Keep unknown timezone distinct; never attach UTC to a naive source."""
    if not isinstance(value, str) or not _TIMESTAMP.fullmatch(value):
        return None, "unavailable"
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return parsed.isoformat(), "timezone_unknown"
        return parsed.astimezone(dt.timezone.utc).isoformat(), "explicit_offset"
    except (ValueError, OverflowError):
        return None, "unavailable"


def build_timeline(records, batch_date):
    """Use masked typed tool results and their evidence IDs, not free text.

    UTC-normalized offset-aware observations are sorted together, then naive
    source timestamps, then unavailable times. These groups do not imply a
    chronology across unknown timezones. Git metadata is not deployment time.
    """
    records = list(records)
    events = {}
    run_ids = {
        row["run_id"] for rec in records if rec.tool == "runs"
        for row in _rows(rec.result) if row.get("batch_date") == batch_date
        and _text(row.get("run_id"))
    }

    def add(kind, timestamp, rec, **details):
        stamp, basis = _time(timestamp)
        event = {"kind": kind, "timestamp": stamp, "time_basis": basis,
                 **{k: v for k, v in details.items() if v is not None}}
        key = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        existing = events.setdefault(key, {**event, "evidence": []})
        if rec.id not in existing["evidence"]:
            existing["evidence"].append(rec.id)

    for rec in records:
        if rec.tool == "alert_received" and isinstance(rec.result, dict):
            if rec.result.get("batch_date") != batch_date:
                continue
            add("alert_received", rec.ts, rec, alert_name=_text(rec.result.get("name")),
                observation="investigator intake, not alert occurrence")
            add("alert_occurrence", rec.result.get("event_timestamp"), rec,
                alert_name=_text(rec.result.get("name")),
                observation="source alert occurrence time, if supplied")
        elif rec.tool == "runs":
            for row in _rows(rec.result):
                if row.get("batch_date") != batch_date or not isinstance(row.get("run_id"), str) or row["run_id"] not in run_ids:
                    continue
                for field, kind in (("started_at", "run_started"), ("finished_at", "run_finished")):
                    add(kind, row.get(field), rec, run_id=row["run_id"],
                        recorded_status=_text(row.get("status")), git_sha=_text(row.get("git_sha")))
        elif rec.tool == "git_changes" and isinstance(rec.result, dict):
            for row in _rows(rec.result.get("commits")):
                sha = row.get("sha")
                if not isinstance(sha, str) or not _SHA.fullmatch(sha):
                    continue
                for field, kind in (("date", "git_author_time"), ("committer_date", "git_committer_time")):
                    if field in row:
                        add(kind, row.get(field), rec, commit=sha,
                            observation="Git metadata, not deployment time")
        elif rec.tool == "iam_audit":
            for row in _rows(rec.result):
                add("iam_policy_change", row.get("ts"), rec,
                    action=_text(row.get("action")), resource=_text(row.get("resource")),
                    source_commit=_text(row.get("source_commit")),
                    observation="recorded IAM audit change, not proof of cause")
        elif rec.tool == "logs" and isinstance(rec.result, dict):
            run_id = rec.args.get("run_id")
            if not isinstance(run_id, str) or run_id not in run_ids:
                continue
            for row in _rows(rec.result.get("lines")):
                if row.get("level") not in ("warning", "error", "critical", "fatal") and row.get("event") not in (
                        "run_started", "retry", "dbt_run", "run_complete", "run_failed"):
                    continue
                add("run_log", row.get("ts"), rec, run_id=run_id,
                    event=_text(row.get("event")), stage=_text(row.get("stage")),
                    level=_text(row.get("level")))
        elif rec.tool == "refdata_versions":
            for row in _rows(rec.result):
                add("reference_version_loaded", row.get("loaded_at"), rec,
                    dataset=_text(row.get("dataset")), version=_text(row.get("version")))
    order = {"explicit_offset": 0, "timezone_unknown": 1, "unavailable": 2}
    return sorted(events.values(), key=lambda event: (
        order[event["time_basis"]], event["timestamp"] or "", event["kind"],
        json.dumps(event, sort_keys=True, ensure_ascii=False)))


def affected_dates(records, findings, issues, batch_date):
    """Observed dates for reported boundaries, not retrospective causal claims."""
    found, observations = {}, {}
    # The displayed boundary is an arrow label, but tool arguments use
    # the declared contract name (stage in the reported finding).
    stages = {f.get("stage") or f.get("boundary") for f in findings
              if isinstance(f, dict) and _text(f.get("stage") or f.get("boundary"))}

    def add(day, refs, ambiguous=False):
        if not _day(day):
            return
        for ref in refs:
            if isinstance(ref, str) and ref not in found.setdefault(day, []):
                found[day].append(ref)
        if ambiguous and day in found:
            observations[day] = ["ambiguous rejection multiplicity; data loss is not inferred from this gap"]

    for f in findings:
        if isinstance(f, dict):
            add(batch_date, f.get("evidence") or [], f.get("rejection_ambiguous") is True)
    for issue in issues:
        if isinstance(issue, dict) and issue.get("kind") in (
                "empty_batch", "volume_drop", "source_count_mismatch", "pipeline_run_failed"):
            add(batch_date, issue.get("evidence") or [])
    for rec in records:
        if rec.tool != "reconcile" or not isinstance(rec.args.get("boundary"), str) or rec.args["boundary"] not in stages or not isinstance(rec.result, dict):
            continue
        result = rec.result
        ambiguous = result.get("rejection_ambiguous") is True
        if result.get("violated") is True and (ambiguous or any(
                type(result.get(k)) is int and result[k] > 0 for k in (
                    "missing", "duplicated", "partial", "extra", "upstream_null_ids",
                    "upstream_blank_ids", "downstream_null_ids", "downstream_blank_ids", "invalid_identity_rows"))):
            add(rec.args.get("batch_date"), [rec.id], ambiguous)
    return [{"batch_date": day, "evidence": found[day],
             **({"observations": observations[day]} if day in observations else {})} for day in sorted(found)]

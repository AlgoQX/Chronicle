"""Deterministic investigation engine: reconciliation, localisation, correlation, hypotheses,
the Nyaya critic and confidence scoring. The model (if any) only plans extra tool calls, proposes
extra hypotheses and writes the narrative; every verdict here comes from executed checks.
"""
from __future__ import annotations

import datetime as dt
import difflib
import json
import re
from typing import Any

import yaml
import duckdb

from .tools import Toolbox, ToolError

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

CATEGORY_LABELS = {
    "retry_replay_bug": "Retry path replays the wrong chunk",
    "tz_partition": "Partition date computed in UTC instead of IST",
    "unknown_pin_dropped": "Unknown PIN codes silently dropped by an inner join",
    "permission_revoked": "Read grant removed from the ingestion account",
    "transient_network": "Transient write errors",
    "source_under_delivery": "Source delivered fewer events than its manifest",
    "post_ingest_mutation": "Rows changed after ingest, outside the pipeline",
    "code_change": "Code change in the stage",
    "festive_volume": "Festive traffic spike",
    "other": "Other (model-proposed)",
}

# critic checks: Nyaya hetvabhasa (fallacies of the reason)
CHECKS = {
    "asiddha": "Unproved: every cited piece of evidence was retrieved and shows the claimed signal",
    "kalatita": "Mistimed: the cause happened after the last healthy run and before the failure",
    "savyabhicara": "Inconclusive: the same signal does not also appear in healthy runs",
    "viruddha": "Contradicted: no evidence opposes what the hypothesis predicts",
    "satpratipaksha": "Counterbalanced: no rival explanation has equal support",
}
HARD = {"asiddha", "kalatita", "savyabhicara", "viruddha"}



MAX_OFFSET = 50_000_000


def retry_offsets(line: dict) -> tuple[int, int] | None:
    """(failed_offset, replayed_offset) of a retry log line, or None if the line is malformed: both must
    be non-negative integers (not bools) below MAX_OFFSET. Malformed telemetry is an evidence gap, never
    a reason to crash or to discard well-formed rival lines."""
    f = line.get("fields") if isinstance(line, dict) else None
    if not isinstance(f, dict):
        return None
    vals = (f.get("failed_offset"), f.get("replayed_offset"))
    if all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v < MAX_OFFSET for v in vals):
        return vals  # type: ignore[return-value]
    return None

def parse_ts(s: str) -> dt.datetime:
    s = str(s).replace("Z", "+00:00")
    t = dt.datetime.fromisoformat(s)
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


# --------------------------------------------------------------------------- reconcile / localise
_BOUNDARY_ERRORS = (ToolError, duckdb.Error, yaml.YAMLError, ValueError, TypeError, KeyError, AttributeError)


def _boundary_gap(tb: Toolbox, boundary: str, batch_date: str, error_type: str) -> dict:
    """Seal absence separately from observed rows; no exception payload/PII."""
    ev = tb.store.record("contract_evidence_gap", {"boundary": boundary, "batch_date": batch_date},
                         "", {"boundary": boundary, "batch_date": batch_date, "failure_type": error_type},
                         "Boundary reconciliation unavailable")
    return {"gap": f"Boundary {ev.result['boundary']} on {ev.result['batch_date']} could not be reconciled ({ev.result['failure_type']}); "
                   "no identity counts inferred", "evidence": ev.id}


def reconcile_all(tb: Toolbox, batch_date: str, sha: str | None = None, dataset: str | None = None) -> dict:
    ev_c, contracts = tb.call("contracts", sha=sha)
    recon, gaps = {}, []
    for c in contracts:
        try:
            ev, row = tb.call("reconcile", boundary=c["name"], batch_date=batch_date)
            recon[c["name"]] = {"evidence": ev, **row}
        except _BOUNDARY_ERRORS as exc:
            gaps.append(_boundary_gap(tb, c["name"], batch_date, type(exc).__name__))
    lineage = [c["name"] for c in tb.lineage(dataset)] if dataset else [c["name"] for c in contracts]
    return {"contracts": contracts, "contracts_evidence": ev_c, "recon": recon, "lineage": lineage, "gaps": gaps}


def localise(contracts: list[dict], recon: dict, lineage: list[str] | None = None) -> list[dict]:
    """Every violated boundary is a finding. On the alerting dataset's lineage, the most upstream
    violation is the first violated contract; violations elsewhere in the DAG are independent."""
    lineage = lineage or [c["name"] for c in contracts]
    findings, first = [], True
    for c in sorted(contracts, key=lambda c: (c["name"] not in lineage, c["depth"], c["name"])):
        r = recon.get(c["name"])
        if r is None:
            # We can locate observed later discrepancies, but cannot claim
            # they are the first on a lineage with an unchecked predecessor.
            if c["name"] in lineage:
                first = False
            continue
        if r["violated"]:
            on = c["name"] in lineage
            findings.append({"boundary": r["boundary"], "stage": c["stage"], "missing": r["missing"],
                             "duplicated": r["duplicated"], "extra": r["extra"], "partial": r["partial"],
                             **{k: r.get(k, 0) for k in ("upstream_null_ids", "upstream_blank_ids", "downstream_null_ids", "downstream_blank_ids", "invalid_identity_rows",
                                                            "rejection_null_ids", "rejection_blank_ids", "rejection_rogue_ids", "rejection_over_ids",
                                                            "rejection_partial_ids", "rejection_ambiguous")},
                             "upstream_rows": r["upstream_rows"], "downstream_rows": r["downstream_rows"],
                             "first_violated": first and on, "on_alert_lineage": on, "depth": c["depth"],
                             "evidence": [r["evidence"]], "contract": c})
            first = first and not on
    return findings


def healthy_baseline(tb: Toolbox, contracts: list[dict], batch_date: str, runs: list[dict]) -> dict:
    """Reconcile the same boundaries on earlier batches; the latest fully clean one is the healthy run."""
    healthy, checked, gaps = [], [], []
    for r in runs:
        if r["batch_date"] >= batch_date:
            continue
        clean, evs = bool(contracts), []
        # A damaged older landing day is not an observed empty batch.
        if any(g.get("scope") == "landing" and g.get("batch_date") == r["batch_date"]
               for g in getattr(tb, "snapshot_source_gaps", lambda: [])()):
            gap = _boundary_gap(tb, "historical landing", r["batch_date"], "IncompleteLandingSource")
            gaps.append(gap)
            checked.append({"run": r, "clean": False, "evidence": [gap["evidence"]]})
            continue
        for c in contracts:
            try:
                ev, row = tb.call("reconcile", boundary=c["name"], batch_date=r["batch_date"])
                evs.append(ev)
                clean &= not row["violated"]
            except _BOUNDARY_ERRORS as exc:
                clean = False
                gap = _boundary_gap(tb, c["name"], r["batch_date"], type(exc).__name__)
                gaps.append(gap)
                evs.append(gap["evidence"])
        checked.append({"run": r, "clean": clean, "evidence": evs})
        if clean:
            healthy.append(r)
    previous = [r for r in runs if r["batch_date"] < batch_date]
    return {"healthy_runs": healthy, "checked": checked, "gaps": gaps,
            "last_healthy": healthy[-1] if healthy else None,
            "previous_run": previous[-1] if previous else None}


# --------------------------------------------------------------------------- operational triage
_FAIL_EVENTS = {"run_failed", "failed", "aborted", "ingest_failed", "stage_failed", "write_failed"}


def _is_failure(l: dict) -> bool:
    return (str(l.get("level") or "").lower() in ("error", "critical", "fatal") or l.get("event") in _FAIL_EVENTS
            or (l.get("event") == "dbt_run" and isinstance(l.get("fields"), dict) and l["fields"].get("success") is False))


def _is_success(l: dict) -> bool:
    ev = str(l.get("event") or "").lower()
    if _is_failure(l):
        return False
    if ev == "dbt_run":
        f = l.get("fields") if isinstance(l.get("fields"), dict) else l
        return f.get("success") is not False
    return ev.endswith("_complete") or ev.endswith("_succeeded") or ev in ("succeeded", "success", "recovered", "run_complete")


def _flat(l: dict) -> dict:
    f = l.get("fields") if isinstance(l.get("fields"), dict) else {}
    return {**f, **{k: v for k, v in l.items() if k != "fields"}, "fields": f}


def _failure_lines(lines: list) -> tuple[list[dict], list[dict]]:
    """(unrecovered, recovered) failure lines, in log order. A failure is recovered only by an explicit
    success line later in the log for the same stage; anything else stays unrecovered."""
    rows = [_flat(l) for l in lines if isinstance(l, dict)]
    unrec, rec = [], []
    for i, l in enumerate(rows):
        if not _is_failure(l):
            continue
        later = [m for m in rows[i + 1:] if m.get("stage") == l.get("stage") and _is_success(m)]
        (rec if later and l.get("stage") is not None else unrec).append(l)
    return unrec, rec


def _build_error_witness(output: str) -> tuple[str, str] | None:
    """Only the concrete dbt model + missing-column binder error is diagnostic."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", output)
    models = set(re.findall(r"\bin model ([A-Za-z_][A-Za-z0-9_]*) \(models/\1\.sql\)", text))
    ids = set(re.findall(r'Binder Error: Referenced column "([A-Za-z_][A-Za-z0-9_]*)" not found', text))
    if len(models) != 1 or len(ids) != 1:
        return None
    return next(iter(models)), next(iter(ids))


def _exact_build_addition(commit: dict, path: str, identifier: str, before: str, after: str, batch_date: str) -> bool:
    """Require the same bare identifier addition in the retrieved diff and files."""
    file_diff = next((part for part in commit["diff"].split("diff --git ")
                      if part.startswith(f"a/{path} b/{path}\n")), "")
    line_pattern = r"\s*" + re.escape(identifier) + r"\s*,?\s*"
    added = [line[1:] for line in file_diff.splitlines()
             if line.startswith("+") and not line.startswith("+++")]
    changed = [line[2:] for line in difflib.ndiff(before.splitlines(), after.splitlines())
               if line.startswith("+ ")]
    if not (any(re.fullmatch(line_pattern, line) for line in added)
            and any(re.fullmatch(line_pattern, line) for line in changed)):
        return False
    # The textual addition could be inside a multiline comment or string.
    # Parse only (no execution) the supported rendered model and require an
    # actual new bare projection column in its sole top-level SELECT.
    import sqlglot
    from sqlglot import exp
    from .proof import render_model
    try:
        def projected(text):
            trees = sqlglot.parse(render_model(text, batch_date), read="duckdb")
            if len(trees) != 1 or not isinstance(trees[0], exp.Select):
                return None
            return sum(isinstance(node, exp.Column) and not node.table and node.name == identifier
                       for node in trees[0].expressions)
        return projected(before) == 0 and projected(after) == 1
    except (sqlglot.errors.ParseError, ValueError, TypeError, AttributeError):
        return False


def _unchanged_build_model(before: str, after: str, batch_date: str) -> bool:
    """Conservative equivalence: only inert leading SQL comment edits.

    Preserve exact executable SQL and dbt config. Do not erase comments
    inside a string, macro, or actual SQL expression. Never accept a changed
    relation/column expression or a modified template merely because the
    missing identifier still appears somewhere in the deployed source.
    """
    if before == after:
        return True
    def strip_prefix_comments(text):
        lines = text.splitlines(keepends=True)
        prefix = []
        if lines and re.fullmatch(r"\s*\{\{\s*config\([^\n]*\)\s*\}\}\s*", lines[0]):
            prefix.append(lines.pop(0))
        while lines and lines[0].lstrip().startswith("--"):
            line = lines.pop(0)
            # SQL comments are not a license to execute Jinja template text.
            if any(marker in line for marker in ("{{", "{%", "{#", "}}", "%}", "#}")):
                return None
        return "".join(prefix + lines)
    a,b=strip_prefix_comments(before),strip_prefix_comments(after)
    if a is None or b is None or a!=b:
        return False
    import sqlglot
    from sqlglot import exp
    from .proof import render_model
    try:
        trees_a=sqlglot.parse(render_model(before,batch_date),read="duckdb")
        trees_b=sqlglot.parse(render_model(after,batch_date),read="duckdb")
        return (len(trees_a)==len(trees_b)==1 and isinstance(trees_a[0],exp.Select)
                and isinstance(trees_b[0],exp.Select)
                and trees_a[0].sql(dialect="duckdb",comments=False)==trees_b[0].sql(dialect="duckdb",comments=False))
    except (sqlglot.errors.ParseError,ValueError,TypeError,AttributeError):
        return False


def _continuous_deployed_model(tb, commits, faulty_sha, deployed_sha, path, faulty_content, batch_date):
    """Check each exact descendant in the bounded linear parent chain.

    Endpoints alone cannot distinguish an uninterrupted fault from removal
    and later reintroduction. Missing revision, merge or unrelated semantic
    changes fail closed; each attempted read remains cited.
    """
    refs=[]
    by_sha={c.get("sha"):c for c in commits}
    if len(by_sha)!=len(commits):
        return False,refs
    seen=set();cursor=deployed_sha
    while cursor!=faulty_sha:
        if cursor in seen or len(seen)>=200 or cursor not in by_sha:
            return False,refs
        seen.add(cursor); entry=by_sha[cursor]; parents=entry.get("parents")
        if not isinstance(parents,list) or len(parents)!=1 or entry.get("parent_sha")!=parents[0]:
            return False,refs
        try:
            ev,model=tb.call("git_show",sha=cursor,path=path)
            refs.append(ev)
            if model.get("sha")!=cursor or model.get("path")!=path or not _unchanged_build_model(faulty_content,model["content"],batch_date):
                return False,refs
        except (ToolError,OSError,ValueError,KeyError,TypeError,AttributeError):
            return False,refs
        cursor=parents[0]
    return True,refs


def operational_checks(tb: Toolbox, batch_date: str, runs: list[dict], runs_ev: str, base: dict,
                       alert: dict | None = None) -> dict:
    issues, gaps = [], []
    if getattr(tb, "snapshot_source_gaps", lambda: [])():
        gap_ev, records = tb.call("snapshot_source_gaps")
        for item in records:
            location = item["source"] + (f" line {item['line']}" if item["line"] is not None else "")
            gaps.append({"gap": f"Incomplete source {location} ({item['failure_type']}, batch {item['batch_date']}); "
                                "this is unavailable evidence, not proof of absence.", "evidence": gap_ev})
    run = next((r for r in runs if r["batch_date"] == batch_date), None)
    land_ev, rows = tb.call("sql", query=(
        f"select (select count(*) from landing.events where batch_date = DATE '{batch_date}') as landed, "
        f"(select total_events from landing.manifests where batch_date = DATE '{batch_date}') as manifest_total"))
    landed, manifest_total = rows[0]["landed"], rows[0]["manifest_total"]
    if run is None:
        issues.append({"kind": "pipeline_run_missing", "evidence": [runs_ev],
                       "statement": f"No pipeline run is recorded for {batch_date} [{runs_ev}], so its data can't be checked."})
        gaps.append({"gap": f"no pipeline run or run log for {batch_date}", "evidence": runs_ev})
    elif run["status"] != "success":
        err_ev, err = tb.call("sql", query=f"select output from obs.dbt_failures where batch_date = '{batch_date}'")
        out = (err[0]["output"] or "") if err else ""
        m = re.search(r"(Binder Error|Parser Error|Catalog Error|Runtime Error)[^\n]*\n?[^\n]*", out)
        excerpt = m.group(0).strip()[:300] if m else (out.strip().splitlines()[-1][:300] if out.strip() else "no error output captured")
        issue = {"kind": "pipeline_run_failed", "evidence": [runs_ev, err_ev],
                 "statement": f"The pipeline run {run['run_id']} for {batch_date} failed [{runs_ev}]: {excerpt} [{err_ev}]."}
        lh = base.get("last_healthy")
        if lh:
            ch_ev, ch = tb.call("git_changes", since=lh["git_sha"], until=run["git_sha"], paths=None)
            idents = set(re.findall(r'"([A-Za-z_][A-Za-z0-9_]*)"', excerpt)) | set(re.findall(r"column \W?([A-Za-z_][A-Za-z0-9_]*)", excerpt))
            binder = _build_error_witness(out) if len(err) == 1 else None
            if binder:
                # Avoid matching unrelated identifiers appearing elsewhere in
                # the dbt output (for example candidate binding suggestions).
                idents = {binder[1]}
            leads = []
            for cm in ch["commits"]:
                added = "\n".join(l[1:] for l in cm["diff"].splitlines() if l.startswith("+") and not l.startswith("+++"))
                hits = sorted(i for i in idents if re.search(rf"\b{re.escape(i)}\b", added))
                leads.append({"commit": cm["sha"], "subject": cm["subject"], "files": cm["files"], "matches_error": hits,
                              "parent_sha": cm.get("parent_sha") if len(cm.get("parents", [])) == 1 else None})
            issue["leads"] = []
            matched = [l for l in leads if l["matches_error"]]
            for l in matched if len(matched) == 1 else []:
                # An exact source comparison is a witness for the proposed edit,
                # not proof that the build succeeds. Only inspect a unique SQL file
                # already returned by bounded, validated Git history.
                diff_cites, stage, file_path = [], None, None
                established, deployment_refs = False, []
                files = [f for f in l["files"] if re.fullmatch(r"dbt/models/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.sql", f)]
                if len(files) == 1 and l.get("parent_sha"):
                    try:
                        after_ev, after = tb.call("git_show", sha=l["commit"], path=files[0])
                        before_ev, before = tb.call("git_show", sha=l["parent_sha"], path=files[0])
                        if (after.get("sha") != l["commit"] or before.get("sha") != l["parent_sha"]
                                or after.get("path") != files[0] or before.get("path") != files[0]):
                            raise ToolError("source revision witness mismatch")
                        changed = [line[2:] for line in difflib.ndiff(before["content"].splitlines(), after["content"].splitlines())
                                   if line.startswith("+ ") and not line[2:].lstrip().startswith(("--", "/*", "*"))]
                        if all(any(re.search(rf"\b{re.escape(i)}\b", line) for line in changed) for i in l["matches_error"]):
                            diff_cites, file_path = [before_ev, after_ev], files[0]
                            stage = file_path.rsplit("/", 1)[-1].removesuffix(".sql")
                            cm = next(c for c in ch["commits"] if c["sha"] == l["commit"])
                            exact_failed = (run.get("status") == "failed" and
                                            sum(r["batch_date"] == batch_date for r in runs) == 1)
                            exact_parent = (cm.get("parents") == [l["parent_sha"]] and l["parent_sha"] != l["commit"])
                            strict = (binder is not None and stage == binder[0] and
                                      file_path == f"dbt/models/{binder[0]}.sql" and
                                      exact_failed and exact_parent and
                                      ch.get("deployment_relation") == "forward" and
                                      _exact_build_addition(cm, file_path, binder[1], before["content"], after["content"], batch_date))
                            if strict:
                                if l["commit"] == run["git_sha"]:
                                    established = True
                                else:
                                    # Verify reachability and every intervening
                                    # model revision; immutable code except inert
                                    # leading comments, never just an endpoint match.
                                    ancestry_ev, ancestry = tb.call("git_ancestor", ancestor=l["commit"], deployed=run["git_sha"])
                                    deployment_refs = [ancestry_ev]
                                    if (ancestry.get("ancestor") == l["commit"] and
                                            ancestry.get("deployed") == run["git_sha"] and ancestry.get("reachable") is True):
                                        established, chain_refs = _continuous_deployed_model(tb,ch["commits"],l["commit"],run["git_sha"],file_path,after["content"],batch_date)
                                        deployment_refs.extend(chain_refs)
                    except (ToolError, OSError, ValueError, KeyError, TypeError):
                        # The prior error/diff correlation remains an unvalidated lead.
                        pass
                issue["leads"].append({
                    "id": "OPS-H1", "category": "build_break", "stage": stage, "finding": None,
                    "source_file": file_path,
                    "establishes_cause": established,
                    "statement": (f"Captured dbt binder error identifies missing column {binder[1]} in model {binder[0]}; "
                                  f"the exact deployed model contains the column added by commit {l['commit'][:8]}. "
                                  "This is an evidence-linked build diagnosis, not an executed repair."
                                  if established else
                                  f"Possible contribution from commit {l['commit'][:8]} ('{l['subject']}'): "
                                  f"the changed identifier {', '.join(l['matches_error'])} correlates with captured error text. "
                                  "The exact deployed build cause is not established."),
                    "cites": [runs_ev, err_ev, ch_ev, *diff_cites, *deployment_refs], "critic": [
                        _check("asiddha", "pass" if established else "n/a",
                               "captured failed run, concrete binder model/column error and exact source revision agree"
                               if established else "the complete exact deployed build witness is unavailable", err_ev),
                        _check("viruddha", "pass" if established else "n/a",
                               "unique matching commit and deployed file corroborate the exact identifier addition"
                               if established else "the correlation alone cannot exclude rival causes", ch_ev)],
                    "proof": {"reproduced": False, "sql": None, "detail": "", "limitations": [
                        "Matched by the identifier named in the dbt error; the build was not re-run.",
                        "Exact model source before/after is cited for review." if diff_cites else
                        "Exact model source before/after is unavailable; do not infer an edit target."]},
                    "confidence": None, "commit": l["commit"]})
            issue["commits_since_healthy"] = leads
        issues.append(issue)
    if manifest_total is None:
        gaps.append({"gap": f"required landing/{batch_date}/manifest.json observation is absent; a zero-row query alone cannot establish source delivery",
                     "evidence": land_ev})
    if run is not None and not landed and manifest_total is not None:
        issues.append({"kind": "empty_batch", "evidence": [land_ev],
                       "statement": f"The {batch_date} batch landed 0 events (manifest total: {manifest_total}) [{land_ev}]."})
    # Alert labels/observations are claims; independently verify the volume
    # threshold from the source records copied into the snapshot.
    alert_name = (alert or {}).get("name")
    trailing = [r["rows_landed"] for r in runs if r["batch_date"] < batch_date
                and type(r.get("rows_landed")) is int and r["rows_landed"] >= 0]
    avg = sum(trailing) / len(trailing) if trailing else 0
    volume = {"landed": landed, "trailing_average": avg, "evidence": [land_ev, runs_ev],
              "spike_verified": bool(run and avg > 0 and manifest_total == landed and landed > 2.0 * avg),
              "drop_verified": bool(run and avg > 0 and manifest_total == landed and landed < 0.2 * avg)}
    if alert_name == "volume_drop" and volume["drop_verified"]:
        issues.append({"kind": "volume_drop", "evidence": [land_ev, runs_ev],
                       "statement": (f"The source delivered {landed} events for {batch_date} against a recent average of "
                                     f"{avg:.0f} [{land_ev}] [{runs_ev}]. The independently verified shortfall "
                                     f"is upstream of the pipeline, not a false alarm.")})
    # the source's own control total must agree with what actually landed, and with what the run recorded
    if manifest_total is not None and landed is not None and landed and manifest_total != landed:
        issues.append({"kind": "source_count_mismatch", "evidence": [land_ev],
                       "statement": (f"The {batch_date} landing manifest declares {manifest_total} events but {landed} "
                                     f"landed [{land_ev}]. Every landed event may reconcile downstream, but the source "
                                     f"delivery itself is incomplete or inconsistent, so this can't be cleared.")})
    if run is not None and landed and run.get("rows_landed") is not None and run["rows_landed"] != landed:
        issues.append({"kind": "run_record_mismatch", "evidence": [runs_ev, land_ev],
                       "statement": (f"Run {run['run_id']} recorded {run['rows_landed']} landed rows, but {landed} "
                                     f"events are in the landing zone [{runs_ev}] [{land_ev}]. The run record and the "
                                     f"data disagree.")})
    if run is not None:
        lg_ev, lg = tb.call("logs", run_id=run["run_id"])
        if not lg["log_lines_total"]:
            gaps.append({"gap": f"no log lines for {run['run_id']}", "evidence": lg_ev})
        # a run recorded as successful whose own log ends in an unrecovered failure is contradictory telemetry;
        # a failure followed, in the same stage, by an explicit later success is recovered and only noted
        lines = lg.get("lines", [])
        if lg.get("malformed_log_lines"):
            gaps.append({"gap": f"snapshot contains {lg['malformed_log_lines']} malformed run-log line(s); "
                                 "terminal status cannot be verified", "evidence": lg_ev})
            for item in lg.get("log_source_gaps", []):
                gaps.append({"gap": f"Incomplete run log {item['source']} line {item['line']} ({item['failure_type']}); "
                                     "valid lines remain observations, missing lines are not evidence of absence.", "evidence": lg_ev})
        if lg["log_lines_total"] > len(lines):
            gaps.append({"gap": f"run log for {run['run_id']} is incomplete: retrieved {len(lines)} of "
                         f"{lg['log_lines_total']} lines; terminal status cannot be verified", "evidence": lg_ev})
            terminal, recovered = [], []
        elif lg.get("malformed_log_lines"):
            terminal, recovered = [], []
        else:
            terminal, recovered = _failure_lines(lines)
        if terminal and run["status"] == "success":
            issues.append({"kind": "contradictory_terminal_state", "evidence": [runs_ev, lg_ev],
                           "statement": (f"Run {run['run_id']} is recorded as successful [{runs_ev}], but its log has "
                                         f"{len(terminal)} failure line(s) with no later success in the same stage, e.g. "
                                         f"'{terminal[0].get('event')}' in stage {terminal[0].get('stage')} [{lg_ev}]. The "
                                         f"telemetry contradicts itself, so the batch can't be cleared.")})
        if recovered:
            gaps.append({"gap": (f"{len(recovered)} failure line(s) in {run['run_id']} were followed by a later success in "
                                 f"the same stage (recovered, not counted as a failure)"), "evidence": lg_ev,
                         "informational": True})
    if not base.get("last_healthy"):
        gaps.append({"gap": "no fully reconciled run in the previous 7 days to compare against", "evidence": runs_ev})
    if manifest_total is None:
        gaps.append({"gap": f"no landing manifest for {batch_date}", "evidence": land_ev})
    return {"issues": issues, "gaps": gaps, "volume": volume}


# --------------------------------------------------------------------------- correlate
def correlate(tb: Toolbox, finding: dict, batch_date: str, runs_ev: str, runs: list[dict], base: dict) -> dict:
    c = finding["contract"]
    ctx: dict[str, Any] = {}
    ctx["profile_ev"], ctx["profile"] = tb.call("profile", boundary=c["name"], batch_date=batch_date)
    faulty = next(r for r in runs if r["batch_date"] == batch_date)
    ctx["faulty_run"] = faulty
    lh = base["last_healthy"]
    ctx["last_healthy"] = lh
    ctx["healthy_runs"] = base["healthy_runs"]
    ctx["runs_ev"] = runs_ev
    # No run reconciles when a view rewrites history; then diff against the previous run's recorded sha.
    ref = lh or base.get("previous_run")
    ctx["baseline_run"], ctx["baseline_is_healthy"] = ref, lh is not None
    since = ref["git_sha"] if ref else faulty["git_sha"]
    ctx["changes_ev"], ch = tb.call("git_changes", since=since, until=faulty["git_sha"], paths=c["files"])
    ctx["commits"] = ch["commits"]
    if c["stage"] == "ingest":
        ctx["logs_ev"], lg = tb.call("logs", run_id=faulty["run_id"], levels=["warning", "error"])
        ctx["logs"] = lg
        ctx["healthy_logs"] = []
        for r in base["healthy_runs"]:
            ev, hl = tb.call("logs", run_id=r["run_id"], levels=["warning", "error"])
            ctx["healthy_logs"].append({"run": r, "evidence": ev, **hl})
        start = ref["started_at"] if ref else faulty["started_at"]
        ctx["iam_ev"], ctx["iam"] = tb.call("iam_audit", start=start + "+00:00" if "+" not in start else start,
                                            end=faulty["started_at"] + "+00:00")
        sql = (f"select count(*) as landed, (select total_events from landing.manifests where batch_date = DATE '{batch_date}') "
               f"as manifest_total from landing.events where batch_date = DATE '{batch_date}'")
        ctx["landing_ev"], rows = tb.call("sql", query=sql)
        ctx["landing"] = rows[0]
        ctx["ingested_now_ev"], rows = tb.call(
            "sql", query=f"select count(*) as rows_now from raw.ingested_events where batch_date = DATE '{batch_date}'")
        ctx["rows_now"] = rows[0]["rows_now"]
    if "unknown_reference_key" in ctx["profile"]["flags"] or c["stage"] == "int_shipment_events_valid":
        ctx["refdata_ev"], ctx["refdata"] = tb.call("refdata_versions")
    return ctx


# --------------------------------------------------------------------------- hypotheses
def _diff_category(commit: dict) -> str:
    d = "\n".join(l for l in commit["diff"].lower().splitlines()
                  if (l.startswith("+") or l.startswith("-")) and not l.startswith(("+++", "---")))
    files = " ".join(commit["files"])
    if "iam.tf" in files:
        return "permission_revoked"
    if "transientwriteerror" in d or "retry" in d or "resume" in d:
        return "retry_replay_bug"
    if ".sql" in files and ("interval" in d or "as date" in d):
        return "tz_partition"
    return "code_change"


def generate_hypotheses(finding: dict, ctx: dict) -> list[dict]:
    hyps: list[dict] = []
    base_cites = [finding["evidence"][0], ctx["profile_ev"]]
    flags = ctx["profile"]["flags"]
    stage = finding["stage"]

    def add(category, statement, cites, **extra):
        hyps.append({"category": category, "stage": stage, "statement": statement,
                     "cites": list(dict.fromkeys(cites)), "source": extra.pop("source", "engine"), **extra})

    for cm in ctx["commits"]:
        cat = _diff_category(cm)
        add(cat, f"Commit {cm['sha'][:8]} by {cm['author']} ('{cm['subject']}') changed {', '.join(cm['files'])} "
                 f"and introduced the {stage} contract violation ({CATEGORY_LABELS[cat].lower()}).",
            base_cites + [ctx["changes_ev"]], commit=cm["sha"], cause_time=cm["date"], files=cm["files"])

    if stage == "ingest":
        retries = [l for l in ctx["logs"]["lines"] if l.get("event") == "retry"]
        if retries:
            add("transient_network", f"{len(retries)} transient write error(s) during {ctx['faulty_run']['run_id']} "
                                     f"lost the events of the failed chunk.",
                base_cites + [ctx["logs_ev"], ctx["runs_ev"]], cause_time=retries[0]["ts"])
        denied = [l for l in ctx["logs"]["lines"] if l.get("event") == "list_failed"]
        removed = [r for r in ctx["iam"] if r["removed"]]
        if (denied or removed) and not any(h["category"] == "permission_revoked" for h in hyps):
            add("permission_revoked", "The ingestion account lost read access to part of the landing bucket.",
                base_cites + [ctx["logs_ev"], ctx["iam_ev"]],
                cause_time=removed[0]["ts"] if removed else denied[0]["ts"])
        for h in hyps:
            if h["category"] == "permission_revoked":
                h["cites"] = list(dict.fromkeys(h["cites"] + [ctx["logs_ev"], ctx["iam_ev"]]))
                if removed:
                    h["cause_time"] = removed[0]["ts"]
                    h["removed_prefixes"] = removed[0]["removed"]
            if h["category"] == "retry_replay_bug":
                h["cites"] = list(dict.fromkeys(h["cites"] + [ctx["logs_ev"]]))
        if finding["missing"]:
            add("source_under_delivery", "The source system delivered fewer events than its control manifest.",
                base_cites + [ctx["landing_ev"]])
        if ctx["rows_now"] != ctx["faulty_run"]["rows_ingested"]:
            add("post_ingest_mutation",
                f"The pipeline recorded {ctx['faulty_run']['rows_ingested']} rows ingested, but raw.ingested_events now "
                f"holds {ctx['rows_now']}: rows changed after the run, outside the pipeline.",
                base_cites + [ctx["runs_ev"], ctx["ingested_now_ev"]], establishes_cause=False)

    if "unknown_reference_key" in flags:
        ref = ctx.get("refdata") or []
        loaded = ref[-1]["loaded_at"] if ref else "unknown"
        add("unknown_pin_dropped",
            f"All {finding['missing']} lost events have well-formed destination PINs that are absent from ref.pincodes "
            f"(last loaded {loaded}). int_shipment_events_valid inner-joins the PIN table, so they are dropped "
            f"instead of being rejected.", base_cites + [ctx.get("refdata_ev", ctx["profile_ev"])],
            cause_time=None)
    if "time_window_00_0530_ist" in flags and not any(h["category"] == "tz_partition" for h in hyps):
        add("tz_partition", "Events between 00:00 and 05:30 IST are lost: a UTC/IST date mismatch.", base_cites)
    for i, h in enumerate(hyps, 1):
        h["id"] = f"{finding['stage'][:3].upper()}-H{i}"
    return hyps


# --------------------------------------------------------------------------- behaviour-neutral changes
def _normalise(path: str, text: str):
    """A form of the file that ignores comments, docstrings and layout."""
    import ast
    if text is None:
        return None
    low = path.lower()
    if low.endswith((".md", ".txt", ".rst")):
        return "<docs>"
    if low.endswith(".py"):
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return text
        for node in ast.walk(tree):
            body = getattr(node, "body", None)
            if isinstance(body, list) and body and isinstance(body[0], ast.Expr) and \
                    isinstance(getattr(body[0], "value", None), ast.Constant) and isinstance(body[0].value.value, str):
                node.body = body[1:] or [ast.Pass()]
        return ast.dump(tree, include_attributes=False)
    if low.endswith((".yml", ".yaml")):
        try:
            return json.dumps(yaml.safe_load(text), sort_keys=True, default=str)
        except yaml.YAMLError:
            return text
    if low.endswith(".sql"):
        text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
        text = re.sub(r"--[^\n]*", " ", text)
    elif low.endswith((".tf", ".toml", ".cfg", ".ini", ".sh")):
        text = re.sub(r"#[^\n]*", " ", text)
    return " ".join(text.split())


def behaviour_change(tb: Toolbox, commit: str, files: list[str]) -> tuple[bool, list[str], list[str]]:
    """Does the commit change behaviour in any of its files? Returns (changed, changed_files, evidence ids)."""
    parent = tb.git_parent(commit)
    changed, evs = [], []
    for f in files:
        versions = []
        for sha in (commit, parent):
            try:
                ev, res = tb.call("git_show", sha=sha, path=f)
                evs.append(ev)
                versions.append(res["content"])
            except Exception:  # noqa: BLE001  (file added or deleted in this commit)
                versions.append(None)
        if _normalise(f, versions[0]) != _normalise(f, versions[1]):
            changed.append(f)
    return bool(changed), changed, evs


# --------------------------------------------------------------------------- critic
def _check(name, result, detail, evidence=None):
    return {"check": name, "name": CHECKS[name].split(":")[0], "result": result, "detail": detail, "evidence": evidence}


def critic(tb: Toolbox, h: dict, finding: dict, ctx: dict, batch_date: str) -> list[dict]:
    store = tb.store
    out = []
    cat = h["category"]
    prof = ctx["profile"]

    # Missing side evidence cannot establish absence or a cause that depends on
    # it. Independent staging/code witnesses do not depend on these sources.
    # Both retry mechanisms interpret offsets in the readable landing stream.
    # Without complete IAM observations, an apparent match cannot exclude a
    # changed grant shifting that stream; do not infer unrestricted access.
    dependencies = {"permission_revoked": {"iam"}, "transient_network": {"iam"},
                    "retry_replay_bug": {"iam"}, "unknown_pin_dropped": {"refdata", "landing"}}
    scopes = dependencies.get(cat, set())
    if scopes and any(g["scope"] in scopes for g in getattr(tb, "snapshot_source_gaps", lambda: [])()):
        gap_ev, records = tb.call("snapshot_source_gaps")
        h["cites"] = list(dict.fromkeys(h["cites"] + [gap_ev]))
        return [_check("asiddha", "fail", "required source observations are incomplete for this hypothesis", gap_ev)]

    # 1. asiddha: citations retrieved, intact, and showing the signal
    ok, bad = store.validate_citations(h["cites"])
    signal_ok = True
    if h.get("commit"):
        signal_ok = any(c["sha"] == h["commit"] for c in store.get(ctx["changes_ev"]).result["commits"])
    if not h["cites"] or bad or not signal_ok:
        out.append(_check("asiddha", "fail", f"cites evidence not in the store or not showing the signal: {bad or h['cites']}"))
    else:
        out.append(_check("asiddha", "pass", f"all {len(ok)} cited evidence records exist and verify by hash", ok[0]))

    # a commit that changes no behaviour (comments, docstrings, layout, docs) can't be a cause
    if h.get("commit"):
        changed, files, evs = behaviour_change(tb, h["commit"], h.get("files") or [])
        h["behaviour_files"] = files
        if not changed:
            out.append(_check("viruddha", "fail", f"commit {h['commit'][:8]} changes no behaviour: only comments, "
                                                  f"docstrings, layout or docs differ in {', '.join(h.get('files') or [])}",
                              evs[0] if evs else None))
            return out

    # 2. kalatita: timeline
    faulty_start = parse_ts(ctx["faulty_run"]["started_at"])
    lh = ctx.get("baseline_run") or ctx["last_healthy"]
    healthy_start = parse_ts(lh["started_at"]) if lh else None
    if h.get("commit"):
        # Author/committer timestamps can predate a merge or point into the
        # future. Recorded deployed SHAs are stronger evidence of presence.
        commit = h["commit"]
        ev_f, present = tb.call("git_ancestor", ancestor=commit, deployed=ctx["faulty_run"]["git_sha"])
        ev_b, before = (tb.call("git_ancestor", ancestor=commit, deployed=lh["git_sha"])
                        if lh else (None, {"reachable": None}))
        h["cites"] = list(dict.fromkeys(h["cites"] + [ev_f] + ([ev_b] if ev_b else [])))
        if present["reachable"] is False or before["reachable"] is True:
            res = "fail"
            detail = "candidate commit was absent from the failing deployment or already reachable from the baseline deployment"
        elif present["reachable"] is True and before["reachable"] is False:
            res = "pass"
            baseline = "last healthy run" if ctx.get("baseline_is_healthy", True) else "previous recorded run (not verified healthy)"
            detail = (f"commit {commit[:8]} is reachable from failing run {ctx['faulty_run']['run_id']} and absent from "
                      f"{baseline} {lh['run_id']}; deployment SHAs establish the observed window, not author timestamps")
        else:
            res, detail = "n/a", "no conclusive ancestry comparison for the recorded deployment window"
        out.append(_check("kalatita", res, detail, ev_f))
    elif h.get("cause_time"):
        t = parse_ts(h["cause_time"])
        if cat == "transient_network":
            fin = parse_ts(ctx["faulty_run"]["finished_at"])
            res = "pass" if faulty_start <= t <= fin + dt.timedelta(minutes=1) else "fail"
            detail = f"first retry at {t.astimezone(IST):%Y-%m-%d %H:%M IST}, during the faulty run"
        elif t >= faulty_start:
            res, detail = "fail", f"cause at {t.astimezone(IST):%Y-%m-%d %H:%M IST} is after the failing run started"
        elif healthy_start and t <= healthy_start:
            res, detail = "fail", (f"cause at {t.astimezone(IST):%Y-%m-%d %H:%M IST} predates the last healthy run "
                                   f"({healthy_start.astimezone(IST):%Y-%m-%d %H:%M IST})")
        else:
            res = "pass"
            detail = (f"cause at {t.astimezone(IST):%Y-%m-%d %H:%M IST}, after the last healthy run "
                      f"({healthy_start.astimezone(IST):%H:%M IST %b %d}) and before the failing run "
                      f"({faulty_start.astimezone(IST):%H:%M IST %b %d})" if healthy_start else "before the failing run")
        out.append(_check("kalatita", res, detail, ctx.get("changes_ev") if h.get("commit") else ctx.get("logs_ev", ctx["runs_ev"])))
    elif cat == "unknown_pin_dropped":
        ev, rows = tb.call("sql", query=(
            "select batch_date, count(*) filter (where regexp_full_match(dest_pin, '[1-9][0-9]{5}') and dest_pin not in "
            "(select pincode from ref.pincodes)) as unknown_pins from landing.events group by 1 order by 1"))
        first = [r for r in rows if r["unknown_pins"]]
        res = "pass" if first and str(first[0]["batch_date"]) == batch_date else "fail"
        out.append(_check("kalatita", res, f"unknown PINs first appear on {first[0]['batch_date'] if first else 'never'}; "
                                            f"reference data loaded long before", ev))
    else:
        out.append(_check("kalatita", "n/a", "no timestamped cause to place on the timeline"))

    # 3. savyabhicara: same signal on healthy runs?
    if not ctx.get("baseline_is_healthy", True) and cat in ("retry_replay_bug", "transient_network", "permission_revoked",
                                                            "post_ingest_mutation"):
        out.append(_check("savyabhicara", "n/a", "no healthy run in the lookback window to compare the signal against"))
    elif cat == "retry_replay_bug" or cat == "transient_network":
        healthy_retries = [(l, hl["run"]["run_id"]) for hl in ctx.get("healthy_logs", []) for l in hl["lines"] if l.get("event") == "retry"]
        mism = [l for l, _ in healthy_retries if (o := retry_offsets(l)) and o[0] != o[1]]
        evs = [hl["evidence"] for hl in ctx.get("healthy_logs", [])]
        if cat == "transient_network":
            if healthy_retries:
                out.append(_check("savyabhicara", "fail", f"healthy runs also had {len(healthy_retries)} transient retries "
                                                          f"and lost nothing ({', '.join(sorted({r for _, r in healthy_retries}))})", evs[0] if evs else None))
            else:
                out.append(_check("savyabhicara", "pass", "no retries in healthy runs", evs[0] if evs else None))
        else:
            if mism:
                out.append(_check("savyabhicara", "fail", "healthy runs also replayed a different offset", evs[0]))
            else:
                out.append(_check("savyabhicara", "pass",
                                  f"healthy runs retried {len(healthy_retries)} time(s), always replaying the failed offset; "
                                  f"only the failing run replayed a different offset", evs[0] if evs else None))
    elif cat == "unknown_pin_dropped":
        ev, rows = tb.call("sql", query=(
            f"select count(*) as unknown_pins_on_healthy_days from landing.events where batch_date < DATE '{batch_date}' "
            f"and regexp_full_match(dest_pin, '[1-9][0-9]{{5}}') and dest_pin not in (select pincode from ref.pincodes)"))
        n = rows[0]["unknown_pins_on_healthy_days"]
        out.append(_check("savyabhicara", "pass" if n == 0 else "fail",
                          f"{n} unknown-PIN events on healthy days", ev))
    elif cat == "permission_revoked":
        denied = sum(1 for hl in ctx.get("healthy_logs", []) for l in hl["lines"] if l.get("event") == "list_failed")
        out.append(_check("savyabhicara", "pass" if denied == 0 else "fail",
                          f"{denied} AccessDenied warnings in healthy runs", ctx["healthy_logs"][0]["evidence"] if ctx.get("healthy_logs") else None))
    elif cat == "code_change" and not h.get("commit"):
        out.append(_check("savyabhicara", "n/a", "no specific change to compare against healthy runs"))
    elif cat in ("tz_partition", "code_change"):
        if h.get("commit"):
            healthy = ctx.get("healthy_runs", [])
            comparisons = [tb.call("git_ancestor", ancestor=h["commit"], deployed=r["git_sha"]) for r in healthy]
            h["cites"] = list(dict.fromkeys(h["cites"] + [ev for ev, _ in comparisons]))
            statuses = [v["reachable"] for _, v in comparisons]
            if True in statuses:
                result, detail = "fail", "candidate commit was reachable from at least one reconciled healthy deployment"
            elif healthy and all(v is False for v in statuses):
                result, detail = "pass", f"candidate commit absent from all {len(healthy)} reconciled healthy deployed SHAs"
            else:
                result, detail = "n/a", "no fully reconciled healthy deployment with conclusive ancestry to compare"
            evidence = next((ev for ev, v in comparisons if v["reachable"] is True), comparisons[0][0] if comparisons else ctx["runs_ev"])
            out.append(_check("savyabhicara", result, detail, evidence))
        else:
            ev, rows = tb.call("sql", query=(
                f"select batch_date, count(*) filter (where hour(event_ts + interval 330 minute) * 60 + minute(event_ts + interval 330 minute) < 330) "
                f"as night_events from main.int_shipment_events_valid where batch_date < DATE '{batch_date}' group by 1 order by 1"))
            out.append(_check("savyabhicara", "fail" if any(r["night_events"] for r in rows) else "pass",
                              "healthy days also had 00:00-05:30 events and lost none, so the time window alone "
                              "doesn't explain the loss; no code change was found", ev))
    elif cat == "post_ingest_mutation":
        bad_runs = [r for r in ctx.get("healthy_logs", []) if r["run"]["rows_ingested"] != r["run"]["rows_landed"]]
        out.append(_check("savyabhicara", "pass" if not bad_runs else "fail",
                          "healthy runs kept exactly the rows the pipeline recorded", ctx["runs_ev"]))
    else:
        out.append(_check("savyabhicara", "n/a", "no signal to compare against healthy runs"))

    # 4. viruddha: does anything oppose the hypothesis' prediction?
    if cat == "retry_replay_bug":
        cfg = yaml.safe_load(tb.call("git_show", sha=h["commit"], path="config.yaml")[1]["content"])
        size = cfg["ingest"]["chunk_size"]
        retry_lines = [l for l in ctx["logs"]["lines"] if isinstance(l, dict) and l.get("event") == "retry"]
        malformed = [l for l in retry_lines if retry_offsets(l) is None]
        retries = [l for l in retry_lines if (o := retry_offsets(l)) and o[0] != o[1]]
        if malformed:
            h.setdefault("evidence_gaps", []).append(f"{len(malformed)} retry log line(s) with missing or invalid offsets "
                                                     f"were ignored")
        if not retries:
            out.append(_check("viruddha", "fail", "no well-formed retry replayed a different offset in the failing run"
                              + (f" ({len(malformed)} malformed retry line(s) ignored)" if malformed else ""), ctx["logs_ev"]))
        else:
            # every logged mismatched retry is a candidate; a logger can write a line that describes something
            # that never happened, so the data decides which (if any) retry actually lost and duplicated rows
            b = finding["contract"]
            tried = []
            for line in retries:
                fo, ro = retry_offsets(line)
                sql = (f"with dn as (select event_id, count(*) n from {b['downstream']} where batch_date = DATE '{batch_date}' group by 1), "
                       f"l as (select event_id, ingest_offset from landing.events where batch_date = DATE '{batch_date}') "
                       f"select count(*) filter (where l.ingest_offset between {fo} and {fo + size - 1} and dn.event_id is null) as lost_in_failed_chunk, "
                       f"count(*) filter (where l.ingest_offset between {fo} and {fo + size - 1}) as failed_chunk_size, "
                       f"count(*) filter (where l.ingest_offset between {ro} and {ro + size - 1} and dn.n = 2) as duplicated_in_replayed_chunk, "
                       f"count(*) filter (where l.ingest_offset between {ro} and {ro + size - 1}) as replayed_chunk_size, "
                       f"count(*) filter (where dn.n > 1) as duplicated_total "
                       f"from l left join dn using (event_id)")
                ev, rows = tb.call("sql", query=sql)
                r = rows[0]
                good = (r["lost_in_failed_chunk"] == r["failed_chunk_size"] > 0
                        and r["duplicated_in_replayed_chunk"] == r["replayed_chunk_size"] == r["duplicated_total"])
                tried.append((good, fo, ro, r, ev))
                if good:
                    break
            good, fo, ro, r, ev = next((t for t in tried if t[0]), tried[0])
            h["replay"] = {"failed_offset": fo, "replayed_offset": ro, "chunk_size": size}
            h["explains"] = r["lost_in_failed_chunk"]
            detail = (f"predicted: the failed chunk (offsets {fo}-{fo + size - 1}) is lost and the replayed chunk ({ro}-{ro + size - 1}) "
                      f"is duplicated. Observed: {r['lost_in_failed_chunk']}/{r['failed_chunk_size']} lost, "
                      f"{r['duplicated_in_replayed_chunk']}/{r['replayed_chunk_size']} duplicated, {r['duplicated_total']} duplicates in total")
            others = [t for t in tried if t[1] != fo or t[2] != ro]
            if others and good:
                detail += ("; other logged retr" + ("y" if len(others) == 1 else "ies") + " at offset(s) "
                           + ", ".join(str(t[1]) for t in others) + " are not borne out by the data (nothing lost or duplicated there)")
            if malformed:
                detail += f"; {len(malformed)} malformed retry line(s) ignored"
            out.append(_check("viruddha", "pass" if good else "fail", detail, ev))
    elif cat == "transient_network":
        # A retry is an attempt to recover a write, not evidence that the attempt lost data.
        # The run counter is independent of the logger; a fabricated log cannot prove a failure.
        lines = ctx["logs"]["lines"]
        run = ctx["faulty_run"]
        recorded = run.get("retries")
        retries = [l for l in lines if isinstance(l, dict) and l.get("event") == "retry"
                   and l.get("stage") == "ingest"]
        matching = [l for l in retries if (o := retry_offsets(l)) and o[0] == o[1]]
        if finding["duplicated"] or finding["extra"] or finding["partial"]:
            out.append(_check("viruddha", "fail", "A plain lost write cannot explain duplicates, extras or partial loss",
                              finding["evidence"][0]))
        elif not isinstance(recorded, int) or isinstance(recorded, bool) or recorded <= 0:
            out.append(_check("viruddha", "fail", "The independent run record does not corroborate any retry",
                              ctx["runs_ev"]))
        elif len(retries) != recorded:
            out.append(_check("viruddha", "fail", "Retry log count disagrees with the run record; retry evidence is incomplete",
                              ctx["logs_ev"]))
        elif not matching:
            out.append(_check("viruddha", "fail", "No well-formed retry of the same write offset was observed",
                              ctx["logs_ev"]))
        elif run.get("status") == "success":
            out.append(_check("viruddha", "fail", "A successful run and retry warning do not establish an unrecovered lost write",
                              ctx["runs_ev"]))
        elif any(l.get("event") == "list_failed" for l in lines) or any(r.get("removed") for r in ctx.get("iam", [])):
            # The write offset is relative to the readable stream; missing grants change that stream.
            out.append(_check("viruddha", "fail", "Access restrictions make retry offsets ambiguous; no independent identity mapping is proven",
                              ctx["logs_ev"]))
        else:
            failed = [_flat(l) for l in lines if isinstance(l, dict) and l.get("stage") == "ingest"
                      and l.get("event") == "write_failed" and _is_failure(l)]
            candidates = []
            for l in matching:
                fo, _ = retry_offsets(l)
                size = l["fields"].get("rows")
                if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= MAX_OFFSET - fo:
                    continue
                if not any(f.get("failed_offset") == fo and f.get("rows") == size for f in failed):
                    continue
                # Without access restrictions the recorded input offset maps to landing identity.
                b = finding["contract"]
                ev, rows = tb.call("sql", query=(
                    f"with dn as (select event_id from {b['downstream']} where batch_date = DATE '{batch_date}') "
                    f"select count(*) as chunk_rows, count(*) filter (where dn.event_id is null) as lost_rows "
                    f"from landing.events l left join dn using(event_id) where l.batch_date = DATE '{batch_date}' "
                    f"and l.ingest_offset between {fo} and {fo + size - 1}"))
                r = rows[0]
                if r["chunk_rows"] == r["lost_rows"] == size == finding["missing"]:
                    candidates.append((fo, size, ev))
            if candidates:
                fo, size, ev = candidates[0]
                h["explains"] = size
                out.append(_check("viruddha", "pass", f"Run metadata, an explicit failed write and the exact missing chunk "
                                  f"at offsets {fo}-{fo + size - 1} agree", ev))
            else:
                out.append(_check("viruddha", "fail", "No independently corroborated failed write matches the missing identities",
                                  ctx["logs_ev"]))
    elif cat == "tz_partition":
        m, b = prof["missing"], prof["upstream_baseline"]
        good = bool(m["n_before_0530_ist"]) and m["n_before_0530_ist"] == b["n_before_0530_ist"]
        h["explains"] = m["n_before_0530_ist"]
        out.append(_check("viruddha", "pass" if good else "fail",
                          f"predicted: every event before 05:30 IST is lost. The batch had {b['n_before_0530_ist']} such events and "
                          f"{m['n_before_0530_ist']} of them are lost ({m['n']} lost in total)", ctx["profile_ev"]))
    elif cat == "unknown_pin_dropped":
        m, b = prof["missing"], prof["upstream_baseline"]
        good = bool(m["n_unknown_pin"]) and m["n_unknown_pin"] == b["n_unknown_pin"]
        h["explains"] = m["n_unknown_pin"]
        out.append(_check("viruddha", "pass" if good else "fail",
                          f"predicted: every event with an unknown PIN is lost. The batch had {b['n_unknown_pin']} and "
                          f"{m['n_unknown_pin']} of them are lost ({m['n']} lost in total)", ctx["profile_ev"]))
    elif cat == "permission_revoked":
        whole = [r["region"] for r in prof["regions"] if r["missing"] and r["missing"] == r["total"]]
        removed = [p.split("/")[1] for p in h.get("removed_prefixes", [])]
        good = bool(whole) and (set(removed) <= set(whole) if removed else True) and bool(removed or whole)
        h["explains"] = sum(r["total"] for r in prof["regions"] if r["region"] in (removed or whole))
        out.append(_check("viruddha", "pass" if good else "fail",
                          f"predicted: every event of the de-granted region(s) {removed or 'unknown'} is lost. Regions lost in full: "
                          f"{whole or 'none'}", ctx["profile_ev"]))
    elif cat == "source_under_delivery":
        land = ctx["landing"]
        good = land["landed"] < land["manifest_total"]
        out.append(_check("viruddha", "pass" if good else "fail",
                          f"landing zone holds {land['landed']} events and the manifest says {land['manifest_total']}", ctx["landing_ev"]))
    elif cat == "post_ingest_mutation":
        out.append(_check("viruddha", "pass", "nothing contradicts the row-count change", ctx["ingested_now_ev"]))
    elif cat == "code_change":
        out.append(_check("viruddha", "n/a", "the change has no specific prediction to test"))
    else:
        out.append(_check("viruddha", "n/a", "no executable prediction for this claim"))
    return out


def counterbalance(hyps: list[dict], finding: dict | None = None) -> None:
    """satpratipaksha: compare surviving rivals for the same finding.

    Two hypotheses that each explain a disjoint part of the loss (their explained counts add up to
    no more than what was lost) are complementary causes, not rivals."""
    alive = [h for h in hyps if not h.get("rejected")
             and (h.get("source") != "model" or (
                 h.get("establishes_cause", True) and (h.get("proof") or {}).get("reproduced") is True))]
    for h in alive:
        h["_score"] = sum(c["result"] == "pass" for c in h["critic"]) + 2 * bool(h.get("proof", {}).get("reproduced"))
    for h in hyps:
        if h.get("rejected"):
            h["critic"].append(_check("satpratipaksha", "n/a", "already rejected"))
            continue
        if h not in alive:
            h["critic"].append(_check("satpratipaksha", "n/a", "model lead without causal replay cannot rival established evidence"))
            continue
        missing = (finding or {}).get("missing", 0)
        rivals = [r for r in alive if r is not h and r["category"] != h["category"]
                  and not (h.get("explains") and r.get("explains") and h["explains"] + r["explains"] <= missing)]
        stronger = [r for r in rivals if r["_score"] >= h["_score"]]
        if stronger:
            h["critic"].append(_check("satpratipaksha", "fail", "rival with equal or stronger support: " +
                                      ", ".join(f"{r['id']} ({r['category']})" for r in stronger)))
        else:
            h["critic"].append(_check("satpratipaksha", "pass", "no surviving rival explains this finding as well"
                                      if rivals or len(hyps) > 1 else "no rival explanation survived the checks"))


# categories that describe what happened to the data, not why: never a cause, whoever proposes them
OBSERVATION_CATEGORIES = frozenset({"post_ingest_mutation"})


def proposal_establishes_cause(category: str, engine_hyps: list[dict], finding_idx: int) -> bool:
    """A model proposal can't claim more than CHRONICLE's own hypothesis of the same kind: observation
    categories, and any category the engine itself flagged as not establishing cause for this finding,
    stay observations."""
    if category in OBSERVATION_CATEGORIES:
        return False
    return not any(h.get("category") == category and h.get("finding", finding_idx) == finding_idx
                   and h.get("establishes_cause") is False and h.get("source") != "model" for h in engine_hyps)


def confidence(h: dict) -> float:
    """Computed from executed checks: passes and a reproduced proof raise it, failures lower it.
    The model's own confidence is never an input."""
    S = sum(c["result"] == "pass" for c in h["critic"])
    C = sum(c["result"] == "fail" for c in h["critic"])
    P = 1 if h.get("proof", {}).get("reproduced") else 0
    score = (S + 2 * P) / (S + 2 * P + 2 * C + 1)
    if not P:
        score = min(score, 0.75)
        if h.get("category") in ("code_change", "other"):
            # a change with no specific prediction and no reproduction is only a lead
            score = min(score, 0.4)
    if h.get("establishes_cause") is False:
        score = min(score, 0.4)
    return round(score, 2)


def explain_confidence(h: dict) -> str:
    """Plain-language account of how the confidence number was computed from executed checks."""
    passed = [c["name"] for c in h.get("critic", []) if c["result"] == "pass"]
    failed = [c["name"] for c in h.get("critic", []) if c["result"] == "fail"]
    na = [c["name"] for c in h.get("critic", []) if c["result"] == "n/a"]
    p = h.get("proof") or {}
    P = 1 if p.get("reproduced") else 0
    S, C = len(passed), len(failed)
    parts = [f"{S} check(s) passed ({', '.join(passed) or 'none'})"]
    if failed:
        parts.append(f"{C} failed ({', '.join(failed)})")
    if na:
        parts.append(f"{len(na)} not applicable ({', '.join(na)})")
    if P:
        parts.append("a sandboxed replay reproduced the exact defect with a healthy control")
    elif p.get("kind") == "discrepancy_only":
        parts.append("no causal replay was possible, so it is capped at 0.75")
    else:
        parts.append("nothing reproduced it, so it is capped at 0.75")
    if not P and h.get("category") in ("code_change", "other"):
        parts.append("a generic change with no prediction and no replay is capped at 0.40 (a lead, not a cause)")
    if h.get("establishes_cause") is False:
        parts.append("it describes what happened, not why, so it is capped at 0.40")
    return (f"(S + 2P) / (S + 2P + 2C + 1) with S={S}, C={C}, P={P}: " + "; ".join(parts) +
            ". The model's own confidence is never an input.")

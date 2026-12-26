"""Derive review context solely from the already sealed, masked report."""
from __future__ import annotations

from datetime import date
import difflib
import hashlib
import re

_SHA = re.compile(r"[0-9a-f]{40}\Z")
_PATH = re.compile(r"[A-Za-z0-9_./-]{1,240}\Z")
_STAGE = re.compile(r"[A-Za-z0-9_-]{1,100}\Z")
_MAX_TEXT = 128 * 1024
_MAX_DIFF_TOTAL = 512 * 1024


def rows(value):
    return value if isinstance(value, list) else []


def day(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return value if parsed.isoformat() == value else None


def sha(value):
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def path(value):
    return (isinstance(value, str) and _PATH.fullmatch(value) is not None
            and all(part not in ("", ".", "..") for part in value.split("/")))


def args(record):
    return record.get("args") if isinstance(record.get("args"), dict) else {}


def references(cause, known):
    return [known[i] for i in rows(cause.get("supporting")) if isinstance(i, str) and i in known]


def commit_record(cause, known):
    """Use a cited Git record, not prose or inferred parent ordering."""
    commit = cause.get("commit")
    if not sha(commit):
        return None, []
    matches = [(item, e["id"]) for e in references(cause, known)
               if e.get("tool") == "git_changes" and isinstance(e.get("result"), dict)
               for item in rows(e["result"].get("commits"))
               if isinstance(item, dict) and item.get("sha") == commit]
    if not matches:
        return None, []
    first = matches[0][0]
    if any(item != first for item, _ in matches):
        return None, []
    return first, list(dict.fromkeys(i for _, i in matches))


def exact_parent(record):
    if not isinstance(record, dict) or not sha(record.get("parent_sha")):
        return None
    p = record["parent_sha"]
    return p if record.get("parents") == [p] and p != record.get("sha") else None


def _content(known, revision, filename):
    hits = []
    for e in known.values():
        if e.get("tool") != "git_show":
            continue
        a, r = args(e), e.get("result")
        if a.get("sha") != revision or a.get("path") != filename:
            continue
        if (not isinstance(r, dict) or r.get("sha") != revision or r.get("path") != filename
                or not isinstance(r.get("content"), str) or len(r["content"].encode()) > _MAX_TEXT):
            return None, []
        hits.append((r["content"], e["id"]))
    if not hits or any(v != hits[0][0] for v, _ in hits):
        return None, []
    return hits[0][0], list(dict.fromkeys(i for _, i in hits))


def revision_context(cause, known, *, scoped_files=None):
    commit, refs = commit_record(cause, known)
    revision = cause.get("commit") if sha(cause.get("commit")) else None
    files = sorted(set(f for f in rows(commit.get("files")) if path(f))) if commit else []
    selected = files if scoped_files is None else sorted(set(files) & set(scoped_files))
    parent = exact_parent(commit)
    result = {"status": "unavailable", "purpose": "for review, not applied",
              "faulty_commit": revision, "parent_commit": parent, "changed_files": files,
              "review_files": selected, "evidence_ids": refs, "diffs": [],
              "limitations": ["Diffs use sealed masked file contents, not an authenticated production checkout; do not apply them blindly."]}
    if not commit or not parent or not selected:
        result["limitations"].append("A cited commit, sole recorded parent or scoped file is missing; no exact candidate diff can be reconstructed.")
        return result
    remaining = _MAX_DIFF_TOTAL
    for filename in selected:
        old, old_refs = _content(known, revision, filename)
        new, new_refs = _content(known, parent, filename)
        if old is None or new is None:
            result["limitations"].append(f"Faulty or parent git_show content unavailable or ambiguous for {filename}.")
            continue
        # Keep line terminators and represent absent final newline explicitly.
        lines = difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True),
                                     fromfile="a/"+filename, tofile="b/"+filename, n=3)
        diff = "".join(line if line.endswith("\n") else line+"\n\\ No newline at end of file\n" for line in lines)
        size = len(diff.encode())
        if not diff or size > min(_MAX_TEXT, remaining):
            result["limitations"].append(f"No bounded nonempty diff is available for {filename}.")
            continue
        remaining -= size
        evidence_ids = list(dict.fromkeys(old_refs + new_refs))
        result["evidence_ids"] = list(dict.fromkeys(result["evidence_ids"] + evidence_ids))
        result["diffs"].append({"path": filename, "faulty_git_show": old_refs, "parent_git_show": new_refs,
                                "faulty_content_sha256": hashlib.sha256(old.encode()).hexdigest(),
                                "parent_content_sha256": hashlib.sha256(new.encode()).hexdigest(),
                                "diff_sha256": hashlib.sha256(diff.encode()).hexdigest(), "unified_diff": diff})
    if result["diffs"]:
        result["status"] = "available" if len(result["diffs"]) == len(selected) else "partial"
    return result


def affected_batches(report, cause, known, stage, *, operational=False):
    """Observed violations, not unproven retroactive causal attribution."""
    found = {}
    for e in known.values():
        a, r = args(e), e.get("result")
        if (not operational and e.get("tool") == "reconcile" and a.get("boundary") == stage
                and day(a.get("batch_date")) and isinstance(r, dict) and r.get("violated") is True):
            counts = {k: r[k] for k in ("missing","duplicated","partial","extra")
                      if type(r.get(k)) is int and r[k] >= 0}
            if not any(counts.values()):
                continue
            d = a["batch_date"]
            entry = found.setdefault(d, {"batch_date": d, "observation": "contract_violation",
                                         "counts": counts, "evidence_ids": []})
            if counts != entry.get("counts"):
                entry.pop("counts", None)
                entry["observation"] = "conflicting_contract_counts"
            entry["evidence_ids"].append(e["id"])
        if operational and e.get("tool") == "runs" and isinstance(r, list):
            alert = report.get("alert")
            incident_day = day(alert.get("batch_date")) if isinstance(alert, dict) else None
            for run in r:
                if isinstance(run, dict) and day(run.get("batch_date")) == incident_day and incident_day and run.get("status") == "failed":
                    entry = found.setdefault(incident_day, {"batch_date": incident_day, "observation": "failed_pipeline_run",
                                                           "evidence_ids": []})
                    entry["evidence_ids"].append(e["id"])
    return [found[d] for d in sorted(found)]


def build_failure(report, cause, known):
    """Conservative matching of the exact dbt model, identifier and failed revision."""
    if cause.get("category") != "build_break" or cause.get("source") != "engine":
        return None
    commit, commit_refs = commit_record(cause, known)
    if not commit or not exact_parent(commit):
        return None
    alert = report.get("alert")
    batch = day(alert.get("batch_date")) if isinstance(alert, dict) else None
    if not batch:
        return None
    runs = [(run, e) for e in known.values() if e.get("tool") == "runs"
            for run in rows(e.get("result")) if isinstance(run, dict)
            and run.get("batch_date") == batch and run.get("status") == "failed" and sha(run.get("git_sha"))]
    if not runs or len({run["git_sha"] for run, _ in runs}) != 1:
        return None
    failing = runs[0][0]["git_sha"]
    if not any(args(known[i]).get("until") == failing for i in commit_refs):
        return None
    if commit.get("sha") != failing and any(known[i]["result"].get("deployment_relation") != "forward" for i in commit_refs):
        return None
    candidates = []
    for e in references(cause, known):
        q = args(e).get("query", "")
        if (e.get("tool") != "sql" or not isinstance(q, str)
                or not re.fullmatch(r"select output from obs\.dbt_failures where batch_date\s*=\s*(?:DATE\s+)?'"+batch+r"'",q,re.I)):
            continue
        for row in rows(e.get("result")):
            output = row.get("output") if isinstance(row, dict) else None
            if not isinstance(output, str):
                continue
            output = re.sub(r"\x1b\[[0-9;]*m","",output)
            for model in set(re.findall(r"\bin model ([A-Za-z_][A-Za-z0-9_]*) \(models/\1\.sql\)", output)):
                for identifier in set(re.findall(r'Binder Error: Referenced column "([A-Za-z_][A-Za-z0-9_]*)" not found', output)):
                    filename = f"dbt/models/{model}.sql"
                    if (filename not in rows(commit.get("files")) or
                            cause.get("source_file", filename) != filename):
                        continue
                    stage = cause.get("stage")
                    if stage is not None and stage != model:
                        continue
                    diff = commit.get("diff")
                    if not isinstance(diff, str):
                        continue
                    file_diff = next((part for part in diff.split("diff --git ")
                                      if part.startswith(f"a/{filename} b/{filename}\n")), "")
                    additions = [line[1:] for line in file_diff.splitlines()
                                 if line.startswith("+") and not line.startswith("+++")]
                    if not any(re.fullmatch(r"\s*"+re.escape(identifier)+r"\s*,?\s*", line) for line in additions):
                        continue
                    candidates.append((model, filename, identifier, e["id"]))
    if len({x[:3] for x in candidates}) != 1:
        return None
    model, filename, identifier, _ = candidates[0]
    return {"stage": model, "file": filename, "identifier": identifier,
            "evidence_ids": list(dict.fromkeys(commit_refs + [e["id"] for _, e in runs] + [x[3] for x in candidates]))}

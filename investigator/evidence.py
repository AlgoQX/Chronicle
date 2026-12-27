"""Evidence store. Every tool call is recorded with an id, the query, a timestamp and a hash.

Claims are validated against the store in code: a claim that cites an id that isn't here is
rejected, whoever wrote it (the deterministic engine or the model).

Tamper evidence
---------------
* Hash chain. Each record carries ``prev``, the sha256 of the record before it ("0" * 64 for the
  first), and its own ``sha256`` covers id, tool, args, query, result, ts, summary and prev,
  serialised as canonical JSON (``sort_keys=True, separators=(",", ":")``, non-JSON values via
  ``str``). Editing, deleting, inserting or reordering a record breaks its own hash or the next
  record's link.
* Envelope. ``seal(report, store)`` puts every record (result included, so the report can be
  verified offline) into ``report["evidence"]`` and adds::

      report["envelope"] = {"algorithm": "sha256",
                            "evidence_head": <sha256 of the last record>,
                            "sha256": <sha256 of canonical {"evidence": [...], "report": body}>}

  where ``body`` is the report without its "evidence" and "envelope" keys. Changing any finding,
  number, citation or sentence of the report after sealing changes the envelope hash.
* ``verify_report(report)`` recomputes all of it and checks that every cited evidence id exists.
  ``scripts/verify_report.py`` is the command-line wrapper.

Masking happens before hashing: ``record()`` masks its inputs and ``seal()`` masks the report body,
so the hashes are over masked data and the verifier never re-masks. (``mask`` is idempotent, so a
caller that masks the report again after sealing doesn't invalidate it.)

This is tamper *evidence*, not a signature: someone who rewrites the whole report and recomputes
every hash consistently isn't caught by the report alone. ``verify_report(report, evidence_log=...)``
also cross-checks the separately written evidence log (``reports/<incident>.evidence.jsonl``).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .masking import mask

GENESIS = "0" * 64
HASHED_FIELDS = ("id", "tool", "args", "query", "result", "ts", "summary", "prev")
EV_ID = re.compile(r"\bev-\d{4,}\b")


@dataclass
class Evidence:
    id: str
    tool: str
    args: dict
    query: str
    ts: str
    sha256: str
    summary: str
    result: Any = field(repr=False, default=None)
    prev: str = GENESIS


# ---------------- canonical hashing ----------------

def _plain(value: Any) -> Any:
    """The JSON value json.dumps(value, default=str) would produce, as Python data.

    Normalising first (dict keys to strings the way json does, tuples to lists, anything else via
    str) makes the hash identical before and after the report is written to disk and read back.
    """
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        return str.__str__(value)
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return float(value)
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if isinstance(k, str):
                key = str.__str__(k)
            elif k is None or isinstance(k, (bool, int, float)):
                key = json.dumps(k)
            else:
                key = str(k)
            out[key] = _plain(v)
        return out
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return str(value)


def canonical_json(value: Any) -> str:
    return json.dumps(_plain(value), sort_keys=True, separators=(",", ":"), default=str)


def _sha(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


def record_sha256(rec: Evidence | dict) -> str:
    """sha256 of one evidence record over HASHED_FIELDS (a missing field hashes as null)."""
    if isinstance(rec, Evidence):
        return _sha({k: getattr(rec, k) for k in HASHED_FIELDS})
    return _sha({k: rec.get(k) for k in HASHED_FIELDS})


def _envelope_sha256(evidence: list[dict], report_body: dict) -> str:
    body = {k: v for k, v in report_body.items() if k not in ("evidence", "envelope")}
    return _sha({"evidence": evidence, "report": body})


# ---------------- the store ----------------

class EvidenceStore:
    def __init__(self, path: Path | None = None):
        self.items: dict[str, Evidence] = {}
        self.path = path

    def head(self) -> str:
        """sha256 of the last record, or GENESIS for an empty store."""
        return next(reversed(self.items.values())).sha256 if self.items else GENESIS

    def record(self, tool: str, args: dict, query: str, result: Any, summary: str) -> Evidence:
        result = mask(result)
        args = mask(args)
        summary = mask(summary)
        query = mask(query)
        ev_id = f"ev-{len(self.items) + 1:04d}"
        ts = dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")
        ev = Evidence(ev_id, tool, args, query, ts, "", summary, result, self.head())
        ev.sha256 = record_sha256({"id": ev_id, "tool": tool, "args": args, "query": query, "result": result,
                                   "ts": ts, "summary": summary, "prev": ev.prev})
        self.items[ev_id] = ev
        if self.path:
            with self.path.open("a") as f:
                f.write(json.dumps(asdict(ev), default=str) + "\n")
        return ev

    def __contains__(self, ev_id: str) -> bool:
        return ev_id in self.items

    def get(self, ev_id: str) -> Evidence:
        return self.items[ev_id]

    def verify(self, ev_id: str) -> bool:
        """Evidence must not have been altered after recording: recompute the record's hash and check
        both of its chain links (its prev, and the next record's prev)."""
        ev = self.items.get(ev_id)
        if ev is None:
            return False
        if record_sha256(ev) != ev.sha256:
            return False
        ids = list(self.items)
        i = ids.index(ev_id)
        if ev.prev != (self.items[ids[i - 1]].sha256 if i else GENESIS):
            return False
        if i + 1 < len(ids) and self.items[ids[i + 1]].prev != ev.sha256:
            return False
        return True

    def validate_citations(self, cited: list[str]) -> tuple[list[str], list[str]]:
        ok = [c for c in cited if c in self.items and self.verify(c)]
        bad = [c for c in cited if c not in ok]
        return ok, bad

    def public(self) -> list[dict]:
        """Every record with all its fields (result and prev included), in recording order."""
        return [asdict(e) for e in self.items.values()]

    def envelope_sha256(self, report_body: dict) -> str:
        """sha256 over canonical {"evidence": public(), "report": report_body}; the body's own
        "evidence" and "envelope" keys, if any, are left out."""
        return _envelope_sha256(self.public(), report_body)


# ---------------- sealing and verification ----------------

def seal(report: dict, store: EvidenceStore) -> dict:
    """Mask the report body, attach the full evidence and the envelope. Modifies ``report`` in place
    and returns it. Call it last, on the finished report, right before writing it out."""
    body = mask({k: v for k, v in report.items() if k not in ("evidence", "envelope")})
    report.clear()
    report.update(body)
    report["evidence"] = store.public()
    report["envelope"] = {"algorithm": "sha256", "evidence_head": store.head(),
                          "sha256": store.envelope_sha256(body)}
    return report


def _ids(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, (list, tuple)):
        return [v for v in value if isinstance(v, str) and v]
    return []


def cited_ids(report: dict) -> list[tuple[str, str]]:
    """(where, evidence id) for every citation in the report body."""
    out: list[tuple[str, str]] = []

    def add(where: str, value: Any):
        out.extend((where, i) for i in _ids(value))

    def critic(prefix: str, checks: Any):
        for j, c in enumerate(checks or []):
            if isinstance(c, dict):
                add(f"{prefix}.critic[{j}].evidence", c.get("evidence"))

    for key in ("summary", "narrative"):
        if isinstance(report.get(key), str):
            add(key, EV_ID.findall(report[key]))
    for i, f in enumerate(report.get("findings") or []):
        if isinstance(f, dict):
            add(f"findings[{i}].evidence", f.get("evidence"))
    for i, rc in enumerate(report.get("root_causes") or []):
        if not isinstance(rc, dict):
            continue
        name = f"root_causes[{i}]({rc.get('id')})"
        add(f"{name}.supporting", rc.get("supporting"))
        add(f"{name}.contradicting", rc.get("contradicting"))
        critic(name, rc.get("critic"))
        proof = rc.get("proof") or {}
        if isinstance(proof, dict):
            for key in ("sql_evidence", "sample_evidence", "artifact_evidence", "observed_evidence"):
                add(f"{name}.proof.{key}", proof.get(key))
    for field in ("timeline", "causal_chain", "affected_dates", "evidence_gaps", "operational"):
        rows = report.get(field)
        if isinstance(rows, list):
            for i, row in enumerate(rows):
                if isinstance(row, dict):
                    add(f"{field}[{i}].evidence", row.get("evidence"))
    for i, rh in enumerate(report.get("rejected_hypotheses") or []):
        if isinstance(rh, dict):
            critic(f"rejected_hypotheses[{i}]({rh.get('id')})", rh.get("critic"))
    return out


def _check_log(evidence: list[dict], log_path: Path) -> list[str]:
    log_path = Path(log_path)
    if not log_path.exists():
        return [f"evidence log {log_path.name} not found"]
    try:
        log = [json.loads(line) for line in log_path.read_text().splitlines() if line.strip()]
    except json.JSONDecodeError as e:
        return [f"evidence log {log_path.name} is not valid JSON lines: {e}"]
    problems = []
    if len(log) != len(evidence):
        problems.append(f"evidence log has {len(log)} records, the report has {len(evidence)}")
    prev = GENESIS
    for i, a in enumerate(log):
        rid = a.get("id", f"log[{i}]") if isinstance(a, dict) else f"log[{i}]"
        if not isinstance(a, dict):
            problems.append(f"evidence log line {i + 1} is not an object")
            continue
        # rehash the log's own payload: a stored sha256 field proves nothing about the content next to it
        if record_sha256(a) != a.get("sha256"):
            problems.append(f"{rid}: evidence log record does not match its own sha256 (log content altered)")
        if a.get("prev") != prev:
            problems.append(f"{rid}: evidence log chain broken (prev does not match the previous record)")
        prev = a.get("sha256")
    for i, (a, b) in enumerate(zip(log, evidence)):
        if not isinstance(a, dict) or not isinstance(b, dict):
            continue
        differing = [k for k in HASHED_FIELDS + ("sha256",) if a.get(k) != b.get(k)]
        if differing:
            problems.append(f"{b.get('id', f'evidence[{i}]')}: {', '.join(differing)} differ(s) from the evidence log")
    return problems


def verify_report(report: dict, evidence_log: str | Path | None = None) -> list[str]:
    """Return every problem found in a sealed report (an empty list means it verifies).

    Checks: each evidence record's hash, the hash chain and sequential ids; the envelope (evidence
    head and the hash over evidence + report body); that every evidence id cited anywhere in the
    report exists. Does not re-mask anything. With ``evidence_log``, also checks the report's
    records against that separately written log.
    """
    if not isinstance(report, dict):
        return ["report is not a JSON object"]
    problems: list[str] = []
    evidence = report.get("evidence")
    if not isinstance(evidence, list):
        problems.append("report has no evidence list")
        evidence = []

    env = report.get("envelope")
    if not isinstance(env, dict):
        # nothing to verify the records against; still report bad citations
        problems.append("report is not sealed: no envelope (written before evidence sealing, or the "
                        "envelope was removed)")
        known = {r.get("id") for r in evidence if isinstance(r, dict)}
        problems.extend(f"{where}: cites {ev_id}, which is not in the evidence"
                        for where, ev_id in cited_ids(report) if ev_id not in known)
        return problems

    known: set[str] = set()
    prev = GENESIS
    for i, rec in enumerate(evidence):
        if not isinstance(rec, dict):
            problems.append(f"evidence[{i}] is not an object")
            prev = None
            continue
        rid = rec.get("id", f"evidence[{i}]")
        missing = [k for k in HASHED_FIELDS + ("sha256",) if k not in rec]
        if missing:
            problems.append(f"{rid}: missing fields {', '.join(missing)}")
        expected_id = f"ev-{i + 1:04d}"
        if rid != expected_id:
            problems.append(f"evidence[{i}]: expected id {expected_id}, found {rid} "
                            "(records deleted, inserted or reordered)")
        if rid in known:
            problems.append(f"{rid}: duplicate evidence id")
        known.add(rid)
        if record_sha256(rec) != rec.get("sha256"):
            problems.append(f"{rid}: record hash mismatch (content changed after it was recorded)")
        if prev is not None and rec.get("prev") != prev:
            before = evidence[i - 1].get("id") if i and isinstance(evidence[i - 1], dict) else "the start"
            problems.append(f"{rid}: chain broken: prev does not match the hash of the preceding record ({before})")
        prev = rec.get("sha256")

    if env.get("algorithm") != "sha256":
        problems.append(f"envelope: unsupported algorithm {env.get('algorithm')!r}")
    head = evidence[-1].get("sha256") if evidence and isinstance(evidence[-1], dict) else GENESIS
    if env.get("evidence_head") != head:
        problems.append("envelope: evidence head does not match the last evidence record "
                        "(records removed, added or altered)")
    if env.get("sha256") != _envelope_sha256(evidence, report):
        problems.append("envelope: hash mismatch: the report body or its evidence changed after sealing")

    for where, ev_id in cited_ids(report):
        if ev_id not in known:
            problems.append(f"{where}: cites {ev_id}, which is not in the evidence")

    if evidence_log is not None:
        problems.extend(_check_log(evidence, Path(evidence_log)))
    return problems


__all__ = ["Evidence", "EvidenceStore", "GENESIS", "canonical_json", "cited_ids", "record_sha256",
           "seal", "verify_report"]


MAX_ARTIFACT_BYTES = 20 * 1024 * 1024


def verify_artifacts(report: dict, root: str | Path) -> list[str]:
    """Full-bundle check: every proof artifact a root cause names must sit inside ``root`` (no absolute
    paths, no '..', no symlinks anywhere on the path), be at most MAX_ARTIFACT_BYTES, and hash to the
    sha256 the report records; the artifact_hashes evidence record it cites must exist and hold exactly
    those hashes. A proof that claims a reproduction must carry artifacts and that evidence."""
    root = Path(root).resolve()
    problems: list[str] = []
    by_id = {r.get("id"): r for r in report.get("evidence") or [] if isinstance(r, dict)}
    for i, rc in enumerate(report.get("root_causes") or []):
        if not isinstance(rc, dict):
            continue
        name = f"root_causes[{i}]({rc.get('id')})"
        proof = rc.get("proof") or {}
        arts = proof.get("artifacts")
        if not arts:
            if proof.get("reproduced"):
                problems.append(f"{name}: claims a reproduction but lists no proof artifacts")
            continue
        if not isinstance(arts, dict):
            problems.append(f"{name}: proof artifacts are not a path-to-sha256 map")
            continue
        aev = proof.get("artifact_evidence")
        rec = by_id.get(aev)
        if rec is None:
            problems.append(f"{name}: proof artifact evidence {aev!r} is missing from the evidence")
        elif rec.get("tool") != "artifact_hashes" or rec.get("result") != arts:
            problems.append(f"{name}: evidence {aev} does not record exactly these artifact hashes")
        for rel, want in arts.items():
            where = f"{name}: artifact {rel}"
            rp = Path(str(rel))
            if rp.is_absolute() or ".." in rp.parts or not rp.parts:
                problems.append(f"{where}: path escapes the proof root")
                continue
            cur, link = root, False
            for part in rp.parts:
                cur = cur / part
                if cur.is_symlink():
                    link = True
                    break
            if link:
                problems.append(f"{where}: path contains a symlink")
                continue
            full = (root / rp)
            try:
                full.resolve().relative_to(root)
            except ValueError:
                problems.append(f"{where}: path escapes the proof root")
                continue
            if not full.is_file():
                problems.append(f"{where}: file not found")
                continue
            if full.stat().st_size > MAX_ARTIFACT_BYTES:
                problems.append(f"{where}: larger than {MAX_ARTIFACT_BYTES} bytes, not read")
                continue
            got = hashlib.sha256(full.read_bytes()).hexdigest()
            if got != want:
                problems.append(f"{where}: sha256 mismatch (file changed after the report was sealed)")
    return problems

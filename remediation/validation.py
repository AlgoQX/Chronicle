"""Offline Level 2 recommendation validation; never apply a change.

Only a narrow, row-local SQL rollback candidate is executable. Exported Python is
parsed as data, never imported or run. A successful result establishes the
identity contract on the sealed witness, not production safety or authorization.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
from pathlib import Path

from investigator import replay
from investigator.evidence import verify_artifacts, verify_report
from investigator.proof import render_model, replay_scope

_MAX_FILE = 20 * 1024 * 1024
_MAX_ROOT = 256 * 1024 * 1024
_MAX_FILES = 5000
_MAX_SAMPLE = 50000
_FIELDS = {"SAMPLE", "REFERENCE", "FAULTY_SQL", "CONTROL_SQL", "REJECT_SQL",
           "FILTERED", "CONTROL_PIN_FIX", "UPSTREAM_NAME", "CAST_TS", "OBSERVED", "BATCH_DATE"}
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,79}")
_SAFE_NODES = {
    "Select", "From", "Table", "Identifier", "Column", "Alias", "Where",
    "Literal", "Null", "Boolean", "Paren", "Not", "And", "Or", "EQ", "NEQ",
    "GT", "GTE", "LT", "LTE", "Like", "ILike", "In", "Between", "Is",
    "Coalesce", "Upper", "Lower", "StrToTime", "Strptime", "Cast", "TryCast",
    "DataType", "DataTypeParam", "Neg", "Add", "Sub", "Mul", "Div", "Mod",
    "Anonymous", "Star", "TimeToStr", "Interval", "Var",
}
_SAFE_FUNCTIONS = {"strptime", "try_strptime", "upper", "lower", "coalesce",
                   "strftime"}


def _inventory(root: Path) -> dict:
    """Bounded whole-root digest inventory, including paths; refuse symlinks."""
    if root.is_symlink() or not root.is_dir():
        raise ValueError("unsafe source")
    inventory = {}
    total = 0
    for i, p in enumerate(root.rglob("*")):
        if i >= _MAX_FILES or p.is_symlink():
            raise ValueError("source inventory unsupported")
        key = str(p.relative_to(root))
        if p.is_dir():
            inventory[key] = "directory"
            continue
        if not p.is_file():
            raise ValueError("unsupported source file")
        total += p.stat().st_size
        if total > _MAX_ROOT:
            raise ValueError("source inventory exceeds bound")
        h = hashlib.sha256()
        with p.open("rb") as f:
            while chunk := f.read(1024 * 1024):
                h.update(chunk)
        inventory[key] = h.hexdigest()
    return inventory


def _artifact(root: Path, proof: dict, field: str) -> bytes:
    rel = proof.get(field)
    if not isinstance(rel, str) or rel not in proof["artifacts"]:
        raise ValueError("unbound artifact")
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts or not p.parts:
        raise ValueError("invalid artifact path")
    resolved = root
    for part in p.parts:
        resolved /= part
        if resolved.is_symlink():
            raise ValueError("symlink artifact")
    if not resolved.is_file() or resolved.stat().st_size > _MAX_FILE:
        raise ValueError("unreadable or oversized artifact")
    data = resolved.read_bytes()
    if hashlib.sha256(data).hexdigest() != proof["artifacts"][rel]:
        raise ValueError("artifact changed")
    return data


def _literal_spec(data: bytes) -> dict:
    """Extract only fixed literal assignments from generated test source."""
    tree = ast.parse(data.decode("utf-8"))
    out = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Name) or target.id not in _FIELDS:
            continue
        name, v = target.id, node.value
        if name in out:
            raise ValueError("duplicate specification assignment")
        if name in {"UPSTREAM_NAME", "CAST_TS", "BATCH_DATE"}:
            if not isinstance(v, ast.Constant):
                raise ValueError("nonliteral specification")
            out[name] = v.value
            continue
        if name == "FILTERED":
            if not (isinstance(v, ast.Call) and isinstance(v.func, ast.Name)
                    and v.func.id == "set" and len(v.args) == 1 and not v.keywords):
                raise ValueError("nonliteral filter declaration")
            v = v.args[0]
        if not (isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute)
                and isinstance(v.func.value, ast.Name) and v.func.value.id == "json"
                and v.func.attr == "loads" and len(v.args) == 1 and not v.keywords
                and isinstance(v.args[0], ast.Constant) and isinstance(v.args[0].value, str)):
            raise ValueError("nonliteral SQL specification")
        out[name] = json.loads(v.args[0].value)
    if set(out) != _FIELDS:
        raise ValueError("missing SQL specification")
    return out


def _safe_sql(sql: str, table: str) -> bool:
    """Allow only one flat SELECT with bounded per-row scalar expression types."""
    import sqlglot
    from sqlglot import exp
    if not isinstance(sql, str) or len(sql) > 16000 or replay_scope(sql, table)[0] != "sample":
        return False
    try:
        trees = sqlglot.parse(sql, read="duckdb")
    except sqlglot.errors.ParseError:
        return False
    if len(trees) != 1 or not isinstance(trees[0], exp.Select):
        return False
    tree = trees[0]
    relations = list(tree.find_all(exp.Table))
    if (len(relations) != 1 or relations[0].name.lower() != table.lower()
            or relations[0].db or relations[0].catalog
            or not isinstance(relations[0].this, exp.Identifier)):
        return False
    nodes = list(tree.walk())
    if len(nodes) > 1000:
        return False
    for n in nodes:
        if type(n).__name__ not in _SAFE_NODES:
            return False
        # Only the fixed-unit, bounded integer minute offset used by the
        # timezone/fact-table witnesses. No computed intervals, other units,
        # spans, fractions, free Vars or arbitrary interval expressions.
        if isinstance(n, exp.Interval):
            value, unit = n.this, n.args.get("unit")
            if (set(n.args) - {"this", "unit", "fraction_in_string"}
                    or n.args.get("fraction_in_string") is not None
                    or not isinstance(n.parent, (exp.Add, exp.Sub))
                    or n.parent.expression is not n
                    or not isinstance(value, exp.Literal)
                    or not isinstance(value.this, str)
                    or not re.fullmatch(r"(?:0|[1-9][0-9]{0,3})", value.this)
                    or int(value.this) > 1440
                    or not isinstance(unit, exp.Var) or unit.args != {"this": "MINUTE"}):
                return False
        if isinstance(n, exp.Var) and (not isinstance(n.parent, exp.Interval)
                                      or n.parent.args.get("unit") is not n):
            return False
        if isinstance(n, exp.Anonymous) and n.name.lower() not in _SAFE_FUNCTIONS:
            return False
        if isinstance(n, exp.Literal) and len(str(n.this)) > 256:
            return False
    return True


def _sample_ok(spec: dict) -> bool:
    rows = spec["SAMPLE"]
    if (not isinstance(rows, list) or not 1 <= len(rows) <= _MAX_SAMPLE
            or not isinstance(spec["UPSTREAM_NAME"], str)
            or not _IDENT.fullmatch(spec["UPSTREAM_NAME"])
            or spec["UPSTREAM_NAME"].lower() in {"upstream_raw", "ref_pincodes"}
            or type(spec["CAST_TS"]) is not bool or spec["REFERENCE"] != []
            or spec["CONTROL_PIN_FIX"] != {} or spec["REJECT_SQL"] != ""
            or spec["FILTERED"] != []):
        return False
    if not isinstance(rows[0], dict):
        return False
    cols = set(rows[0])
    if not {"event_id", "event_ts", "batch_date", "weight_kg", "dest_pin"} <= cols:
        return False
    if not 1 <= len(cols) <= 40 or any(not _IDENT.fullmatch(c) for c in cols):
        return False
    for row in rows:
        if not isinstance(row, dict) or set(row) != cols:
            return False
        if not isinstance(row["event_id"], str) or not row["event_id"]:
            return False
        for v in row.values():
            if v is not None and (not isinstance(v, (str, int, float, bool)) or len(str(v)) > 1024):
                return False
    return True


def _check(result: dict, name: str, passed: bool, detail: str) -> None:
    result["checks"].append({"name": name, "status": "pass" if passed else "fail", "detail": detail})


def validate_recommendation(report: dict, recommendation: dict, root: Path) -> dict:
    """Verify sealed evidence and, when supported, test the exact parent SQL witness.

    The input root is only read. True source_unchanged means a bounded whole-root
    inventory matched before/after this validation; it does not authenticate an
    earlier state of an external platform. Neither status nor results authorize
    applying a recommendation.
    """
    result = {"status": "blocked", "method": "offline_evidence_review", "checks": [],
              "evidence_ids": [], "limitations": [
                  "No production changes are applied. Human approval remains required.",
                  "Sealed hashes establish consistency, not independently authenticated source provenance.",
              ], "source_unchanged": False}
    initial = None
    try:
        from .planner import recommend
        root = Path(root)
        initial = _inventory(root)
        if verify_report(report):
            _check(result, "report_integrity", False, "Report seal or cited evidence is invalid.")
            return result
        incident = report.get("incident_id")
        if not isinstance(incident, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", incident):
            raise ValueError("invalid incident ID")
        log = root / "reports" / (incident + ".evidence.jsonl")
        stored = root / "reports" / (incident + ".json")
        if (not log.is_file() or not stored.is_file() or log.stat().st_size > _MAX_FILE
                or stored.stat().st_size > _MAX_FILE or json.loads(stored.read_bytes()) != report
                or verify_report(report, evidence_log=log)):
            _check(result, "report_integrity", False, "Local report or evidence log is missing, inconsistent or unsealed.")
            return result
        _check(result, "report_integrity", True, "Report, stored report and evidence log agree.")
        if verify_artifacts(report, root):
            _check(result, "artifact_integrity", False, "One or more required proof artifacts failed verification.")
            return result
        _check(result, "artifact_integrity", True, "All referenced artifact hashes verified.")
        plans = recommend(report).get("recommendations", [])
        if not isinstance(recommendation, dict) or recommendation not in plans:
            _check(result, "recommendation_binding", False, "Recommendation differs from the evidence-bound plan.")
            return result
        result["evidence_ids"] = list(recommendation["evidence_ids"])
        result["validation_plan"] = recommendation.get("validation_plan", [])
        _check(result, "recommendation_binding", True, "Recommendation matches the evidence-bound planner output.")
        if recommendation["change_type"] != "code_revision":
            result.update(status="needs_review", method="read_only_review_plan")
            result["limitations"].append("No executable rollback validation is available for this change type.")
            return result
        cause = next(c for c in report["root_causes"] if c["id"] == recommendation["cause_id"])
        proof = cause["proof"]
        if (proof.get("kind") != "causal_replay" or proof.get("reproduced") is not True
                or proof.get("replay_mode") != "identical_inputs"
                or proof.get("replay_scope") != "sample"
                or not str(proof.get("engine", "")).startswith("duckdb-in-memory")):
            result.update(status="needs_review", method="read_only_review_plan")
            result["limitations"].append("Only reproduced, identical-input, row-local SQL rollback witnesses are executable.")
            return result
        bundle = json.loads(_artifact(root, proof, "bundle_path"))
        spec = _literal_spec(_artifact(root, proof, "test_path"))
        if not _sample_ok(spec) or not all(_safe_sql(spec[k], spec["UPSTREAM_NAME"])
                                          for k in ("FAULTY_SQL", "CONTROL_SQL")):
            _check(result, "safe_replay_specification", False, "SQL or sample is outside the conservative replay subset.")
            return result
        # Bind the rollback SQL to independently retrieved model text in the
        # sealed record, not just a generated test claiming it is the control.
        model = bundle["spec"]["model"]
        batch = spec["BATCH_DATE"]
        parent_desc = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*) at ([0-9a-f]{10}) \(previous version\)",
                                   bundle["spec"]["control_version"])
        commit = cause.get("commit")
        if (not isinstance(model, str) or not _IDENT.fullmatch(model) or model != cause.get("stage")
                or batch != report["alert"]["batch_date"]
                or not isinstance(batch, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", batch)
                or not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit)
                or not parent_desc or parent_desc.group(1) != model
                or parent_desc.group(2) == commit[:10]):
            raise ValueError("missing source version binding")
        # An approvable revision must be the *same* exact parent whose SQL
        # was replayed. The older proof bundle stores a ten-character display
        # prefix; keep old witness validation but never use that prefix alone
        # to authorise a new reviewed revision.
        candidate = recommendation.get("revision_candidate")
        exact_candidate = isinstance(candidate, dict) and candidate.get("status") == "available"
        parent_version = parent_desc.group(2)
        if exact_candidate:
            parent_version = candidate.get("parent_commit")
            if (candidate.get("faulty_commit") != commit or not isinstance(parent_version, str)
                    or not re.fullmatch(r"[0-9a-f]{40}", parent_version)
                    or not parent_version.startswith(parent_desc.group(2))):
                raise ValueError("review candidate and replay refer to different parent revisions")
        source_evidence = []
        for key, version in (("FAULTY_SQL", commit), ("CONTROL_SQL", parent_version)):
            matches = []
            for e in report["evidence"]:
                r = e.get("result")
                if e.get("tool") != "git_show" or not isinstance(r, dict):
                    continue
                sha, content = r.get("sha"), r.get("content")
                a = e.get("args") if isinstance(e.get("args"), dict) else {}
                version_matches = isinstance(sha, str) and (sha == version if exact_candidate else sha.startswith(version))
                if (version_matches and (not exact_candidate or (a.get("sha") == sha and a.get("path") == r.get("path")))
                        and r.get("path") == f"dbt/models/{model}.sql"
                        and isinstance(content, str) and render_model(content, batch) == spec[key]):
                    matches.append(e["id"])
            if not matches:
                raise ValueError("SQL does not match the retrieved version")
            source_evidence.extend(matches)
        observed = bundle["spec"]["observed_defect"]
        rep = bundle["replay"]
        observed_ev = bundle["spec"]["observed_evidence"]
        known_evidence = {r["id"] for r in report["evidence"]}
        inputs = replay.sha256_json({"rows": spec["SAMPLE"], "reference": spec["REFERENCE"]})
        if (bundle.get("incident") != incident or bundle.get("hypothesis") != cause["id"]
                or bundle.get("reproduced") is not True or observed != spec["OBSERVED"]
                or observed == replay.CLEAN or rep.get("executed") is not True
                or rep.get("mode") != "identical_inputs"
                or inputs != rep.get("inputs_sha256") or inputs != rep.get("control_inputs_sha256")
                or inputs != proof.get("inputs_sha256") or observed_ev not in known_evidence
                or bundle.get("outcome") != {"faulty": observed, "control": replay.CLEAN}
                or {k: len(observed[k]) for k in replay.CLEAN} != proof.get("expected_defect")):
            _check(result, "safe_replay_specification", False, "Witness inputs, replay evidence or observed signature do not agree.")
            return result
        result["evidence_ids"] = sorted(set(result["evidence_ids"]) | set(source_evidence) | {observed_ev, proof["artifact_evidence"]})
        _check(result, "safe_replay_specification", True, "Conservative SQL, identical witness inputs and sealed signatures verified.")
        # No model, shell, exported Python or production SQL execution.
        f, c = (replay.sql_replay(spec["UPSTREAM_NAME"], spec["SAMPLE"], spec["REFERENCE"],
                                  spec[k], "", set(), spec["CAST_TS"])
                for k in ("FAULTY_SQL", "CONTROL_SQL"))
        faulty_ok = f.get("error") is None and f.get("signature") == observed
        control_ok = c.get("error") is None and c.get("signature") == replay.CLEAN
        _check(result, "faulty_observed_signature", faulty_ok,
               "Faulty version must match every observed per-identity multiplicity error.")
        _check(result, "candidate_control_contract", control_ok,
               "Proposed parent/control behavior must account for every witness identity.")
        result["method"] = "sealed_masked_witness_sql_replay"
        result["limitations"].append("The clean control establishes the identity contract on this witness only; full-system regression and approval remain necessary.")
        if faulty_ok and control_ok:
            result["status"] = "validated"
        return result
    except Exception:
        # Never expose retrieved SQL, raw rows, filesystem paths, or library errors.
        _check(result, "validation_input", False, "Malformed, unsupported or unreadable validation input.")
        result["status"] = "blocked"
        return result
    finally:
        if initial is not None:
            try:
                result["source_unchanged"] = _inventory(root) == initial
            except Exception:
                result["source_unchanged"] = False
        if initial is not None and not result["source_unchanged"]:
            result["status"] = "blocked"
            _check(result, "source_integrity", False, "Source inventory changed or could not be reverified.")

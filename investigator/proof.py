"""Executable evidence.

For each surviving hypothesis CHRONICLE writes a small pytest file that an engineer can run without
trusting the model:
- test_contract_faulty: the event-id contract checked against the faulty code (or faulty data).
  It FAILS: that failure is the reproduction of the incident.
- test_contract_control: the same check against the previous code (or corrected data). It passes.
- test_faulty_matches_production: the faulty version's signed per-id error (lost, duplicated with
  excess count, partial, extra) equals the one computed from the warehouse.
The sample is the smallest slice that shows the problem, taken from the snapshot through the
evidence store, so it is already masked. The exported file runs the code exactly as CHRONICLE's verdict
did, through investigator.replay: retrieved Python in one OS-sandboxed process per version, SQL in a
locked in-memory DuckDB. Without a sandbox the Python tests skip as discrepancy-only.
A replay that changes the control's inputs (the unknown-PIN case) is labelled counterfactual.
Where reproduction isn't possible, the proof says so and lists the limitation.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

from . import replay
from .tools import Toolbox

INGEST_TEMPLATE = '''"""CHRONICLE proof {incident} / {hid}: {title}

Faulty version:   {faulty} ({subject})
Previous version: {previous}
Sample: {n} masked event ids, ingest offsets {lo}-{hi} of batch {batch}, with the transient
write error replayed at offset {fail_abs} exactly as the run log recorded it ({log_ev}).

Run:  CHRONICLE_HOME=<path to the CHRONICLE repo> pytest {path}
Expected: test_contract_faulty FAILS (this reproduces the incident), test_contract_control passes,
and test_faulty_matches_production passes (the faulty version's per-id error equals production's).

The retrieved code runs exactly as in CHRONICLE's own verdict: each version in its own OS-sandboxed
process (no network, private mounts, resource limits, empty environment) through
investigator.replay. Where no sandbox can be created the tests SKIP as discrepancy-only and the
retrieved code is never executed.
"""
import json

SAMPLE_IDS = json.loads({sample!r})
CHUNK_SIZE = {chunk}
MAX_RETRIES = {retries}
FAIL_AT = {fail_at}          # offset within the sample where the write blip happens
FAULTY_SOURCE = json.loads({faulty_src!r})
PREVIOUS_SOURCE = json.loads({prev_src!r})
OBSERVED = json.loads({observed!r})   # per-id defect computed from the warehouse, not from this code


def _run():
    return _replay()


import sys  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

import os  # noqa: E402

for _p in [Path(os.environ["CHRONICLE_HOME"])] * ("CHRONICLE_HOME" in os.environ) + list(Path(__file__).resolve().parents):
    if (_p / "investigator" / "replay.py").exists():
        sys.path.insert(0, str(_p))
        break
try:
    from investigator import replay
except ImportError:
    pytest.skip("set CHRONICLE_HOME to the CHRONICLE repo: this proof runs through investigator.replay",
                allow_module_level=True)

_RESULT: dict = {{}}


def _replay():
    if not _RESULT:
        ok, why = replay.os_sandbox()
        if not ok:
            pytest.skip(f"discrepancy-only: no OS sandbox here ({{why}}); retrieved code is not executed")
        rep = replay.python_replay(FAULTY_SOURCE, PREVIOUS_SOURCE, SAMPLE_IDS, CHUNK_SIZE, MAX_RETRIES, FAIL_AT,
                                   hide=[str(Path(__file__).resolve().parents[2])])
        if not rep.get("executed"):
            pytest.skip(f"discrepancy-only: {{rep.get('sandbox')}}")
        _RESULT.update(rep)
    return _RESULT


def _signature(version):
    r = _replay()[version]
    assert r["error"] is None, f"{{version}} version raised {{r['error']}}"
    return replay.signature(SAMPLE_IDS, r["written"])


def _describe(sig):
    return (f"{{len(sig['lost'])}} lost, {{len(sig['duplicated'])}} duplicated, {{len(sig['partial'])}} partial, "
            f"{{len(sig['extra'])}} extra (e.g. lost {{sig['lost'][:2]}})")


def test_contract_faulty():
    sig = _signature("faulty")
    assert sig == replay.CLEAN, f"event-id contract violated on {{len(SAMPLE_IDS)}} events: {{_describe(sig)}}"


def test_contract_control():
    sig = _signature("control")
    assert sig == replay.CLEAN, f"control is not clean: {{_describe(sig)}}"


def test_faulty_matches_production():
    assert _signature("faulty") == OBSERVED
'''

MODEL_TEMPLATE = '''"""CHRONICLE proof {incident} / {hid}: {title}

Model: {model}
Faulty:  {faulty_desc}
Control: {control_desc}
Replay mode: {mode}
Sample: {n} masked rows of {upstream} for batch {batch} ({sample_ev}).

Run:  CHRONICLE_HOME=<path to the CHRONICLE repo> pytest {path}
Expected: test_contract_faulty FAILS (this reproduces the incident), test_contract_control passes,
and test_faulty_matches_production passes.

Both versions run through investigator.replay.sql_replay: an in-memory DuckDB with external access
off and the configuration locked, the same engine CHRONICLE's own verdict used.
"""
import json

BATCH_DATE = {batch!r}
SAMPLE = json.loads({sample!r})
REFERENCE = json.loads({reference!r})
FAULTY_SQL = json.loads({faulty_sql!r})
CONTROL_SQL = json.loads({control_sql!r})
REJECT_SQL = json.loads({reject_sql!r})
FILTERED = set(json.loads({filtered!r}))
CONTROL_PIN_FIX = json.loads({pin_fix!r})
UPSTREAM_NAME = {upstream_name!r}
CAST_TS = {cast_ts!r}
OBSERVED = json.loads({observed!r})


def _run(sql, rows):
    res = replay.sql_replay(UPSTREAM_NAME, rows, REFERENCE, sql, REJECT_SQL, FILTERED, CAST_TS)
    assert res["error"] is None, res["error"]
    return res["signature"]


import sys  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

import os  # noqa: E402

for _p in [Path(os.environ["CHRONICLE_HOME"])] * ("CHRONICLE_HOME" in os.environ) + list(Path(__file__).resolve().parents):
    if (_p / "investigator" / "replay.py").exists():
        sys.path.insert(0, str(_p))
        break
try:
    from investigator import replay
except ImportError:
    pytest.skip("set CHRONICLE_HOME to the CHRONICLE repo: this proof runs through investigator.replay",
                allow_module_level=True)


def _control_rows():
    return [dict(r, dest_pin=CONTROL_PIN_FIX.get(r["event_id"], r["dest_pin"])) for r in SAMPLE]


def test_contract_faulty():
    sig = _run(FAULTY_SQL, SAMPLE)
    assert sig == replay.CLEAN, (f"event-id contract violated: {{len(sig['lost'])}} events are neither output, "
                                 f"filtered nor rejected (e.g. {{sig['lost'][:3]}}); {{len(sig['duplicated'])}} duplicated")


def test_contract_control():
    assert _run(CONTROL_SQL, _control_rows()) == replay.CLEAN


def test_faulty_matches_production():
    assert _run(FAULTY_SQL, SAMPLE) == OBSERVED
'''


def _extract(source: str, names: set[str]) -> str:
    tree = ast.parse(source)
    parts = [ast.get_source_segment(source, n) for n in tree.body
             if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in names]
    return "\n\n\n".join(parts) + "\n"


def render_model(sql: str, batch_date: str) -> str:
    sql = re.sub(r"\{\{\s*config\(.*?\)\s*\}\}", "", sql, flags=re.S)
    sql = re.sub(r"\{\{\s*ref\(\s*['\"](\w+)['\"]\s*\)\s*\}\}", r"\1", sql)
    sql = re.sub(r"\{\{\s*source\(\s*['\"](\w+)['\"]\s*,\s*['\"](\w+)['\"]\s*\)\s*\}\}", r"\1_\2", sql)
    sql = re.sub(r"\{\{\s*var\(\s*['\"]batch_date['\"]\s*\)\s*\}\}", batch_date, sql)
    return "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--")).strip()


def build(tb: Toolbox, h: dict, finding: dict, ctx: dict, batch_date: str, incident: str, proofs_root: Path) -> dict:
    out_dir = proofs_root / incident
    out_dir.mkdir(parents=True, exist_ok=True)
    rec_ev = finding["evidence"][0]
    rec = tb.store.get(rec_ev)
    proof = {"sql": rec.query, "sql_result": rec.summary, "sql_evidence": rec_ev, "reproduced": False,
             "test_path": None, "command": None, "detail": "", "limitations": []}
    (out_dir / f"{h['id']}_discrepancy.sql").write_text(f"-- {rec.summary}\n-- expected: missing = 0, duplicated = 0, extra = 0\n{rec.query};\n")
    rel = f"proofs/{incident}/{h['id']}_test_proof.py"
    path = proofs_root.parent / rel
    cat = h["category"]
    try:
        if cat == "retry_replay_bug" and h.get("replay"):
            rp = h["replay"]
            _, faulty = tb.call("git_show", sha=h["commit"], path="ingest.py")
            parent = tb.git_parent(h["commit"])
            _, prev = tb.call("git_show", sha=parent, path="ingest.py")
            cfg = yaml.safe_load(tb.call("git_show", sha=h["commit"], path="config.yaml")[1]["content"])["ingest"]
            lo, hi = rp["replayed_offset"], rp["failed_offset"] + rp["chunk_size"] - 1
            sev, rows = tb.call("sql", query=(f"select list(event_id order by ingest_offset) as ids from landing.events "
                                              f"where batch_date = DATE '{batch_date}' and ingest_offset between {lo} and {hi}"))
            ids = rows[0]["ids"]
            if isinstance(ids, str):
                ids = json.loads(ids.replace("'", '"'))
            names = {"TransientWriteError", "write_in_chunks"}
            path.write_text(INGEST_TEMPLATE.format(
                incident=incident, hid=h["id"], title="retry path replays the wrong chunk", faulty=h["commit"][:10],
                subject=next(c["subject"] for c in ctx["commits"] if c["sha"] == h["commit"]), previous=parent[:10],
                n=len(ids), lo=lo, hi=hi, batch=batch_date, fail_abs=rp["failed_offset"], log_ev=ctx["logs_ev"],
                path=rel, sample=json.dumps(ids), chunk=cfg["chunk_size"], retries=cfg["max_retries"],
                fail_at=rp["failed_offset"] - lo, faulty_src=json.dumps(_extract(faulty["content"], names)),
                prev_src=json.dumps(_extract(prev["content"], names)), observed="__OBSERVED__"))
            proof["sample_evidence"] = sev
            b = finding["contract"]
            oev, observed = _observed(tb, f"(select event_id, batch_date from landing.events where batch_date = DATE "
                                          f"'{batch_date}' and ingest_offset between {lo} and {hi})",
                                      b["downstream"], [], batch_date)
            faulty_fn, control_fn = _extract(faulty["content"], names), _extract(prev["content"], names)
            rep = replay.python_replay(faulty_fn, control_fn, ids, cfg["chunk_size"], cfg["max_retries"], rp["failed_offset"] - lo,
                                       hide=[str(tb.snap_dir), str(tb.repo), str(proofs_root.parent)])
            path.write_text(path.read_text().replace(repr("__OBSERVED__"), repr(json.dumps(observed))))
            outcome = None
            if rep["executed"]:
                outcome = {k: _defect(ids, rep[k]["written"]) if rep[k]["error"] is None else {"error": rep[k]["error"]}
                           for k in ("faulty", "control")}
            spec = {"faulty_version": h["commit"], "control_version": parent, "file": "ingest.py",
                    "functions": sorted(names), "observed_defect": observed, "observed_evidence": oev}
            return _finish(tb, proof, h, incident, out_dir, rel, path, spec, rep, outcome, observed)
        elif cat in ("tz_partition", "unknown_pin_dropped", "code_change") and finding["stage"] != "ingest" \
                and (h.get("commit") or cat == "unknown_pin_dropped"):
            c = finding["contract"]
            model = c["stage"]
            up_rel = c["upstream"]
            upstream = up_rel.split(".", 1)[1] if up_rel.startswith("main.") else up_rel.replace(".", "_")
            head = h.get("commit") or tb.call("runs", batch_date=batch_date, lookback_days=0)[1][-1]["git_sha"]
            mpath = f"dbt/models/{model}.sql"
            _, fsrc = tb.call("git_show", sha=head, path=mpath)
            faulty_sql = render_model(fsrc["content"], batch_date)
            miss = ctx["profile"]["missing"]["n"]
            q_missing = (
                f"with up as (select event_id from {up_rel} where batch_date = DATE '{batch_date}' "
                f"except select event_id from main.{model} where batch_date = DATE '{batch_date}') "
                f"select * from {up_rel} where batch_date = DATE '{batch_date}' and event_id in (select event_id from up) "
                + (" and status <> 'TEST' and regexp_full_match(dest_pin, '[1-9][0-9]{5}')" if model == "int_shipment_events_valid" else "")
                + "".join(f" and not coalesce(({f}), false)" for f in c["filters"])
                + "".join(f" and event_id not in (select event_id from {r} where batch_date = DATE '{batch_date}')"
                          for r in c["rejections"])
                + " order by event_id limit 30")
            q_kept = (f"select * from {up_rel} where batch_date = DATE '{batch_date}' and event_id in "
                      f"(select event_id from main.{model} where batch_date = DATE '{batch_date}') order by event_id limit 20")
            sev_m, missing_rows = tb.call("sql", query=q_missing)
            sev_k, kept_rows = tb.call("sql", query=q_kept)
            sample = missing_rows + kept_rows
            reference, reject_sql, pin_fix, filtered = [], "", {}, []
            # the parsed SQL of both versions decides the replay scope: sample, whole batch, or none
            scope = "sample"
            if model != "int_shipment_events_valid":
                _, psrc0 = tb.call("git_show", sha=tb.git_parent(h["commit"]), path=mpath)
                verdicts = [replay_scope(faulty_sql, upstream), replay_scope(render_model(psrc0["content"], batch_date), upstream)]
                proof["replay_scope_reasons"] = {"faulty": verdicts[0][1], "parent": verdicts[1][1]}
                kinds = {v[0] for v in verdicts}
                if "abstain" in kinds:
                    why = next(v[1] for v in verdicts if v[0] == "abstain")
                    proof.update({"reproduced": False, "kind": "discrepancy_only", "replay_scope": "unavailable"})
                    proof["limitations"].append(f"No causal replay: {why}. Only the discrepancy itself is proven.")
                    return proof
                if "full_batch" in kinds:
                    try:
                        sev_m, _ = tb.call("batch_rows", relation=up_rel, batch_date=batch_date)
                        sample, scope = tb.last_rows, "full_batch"
                        if c["filters"]:
                            _, fr = tb.call("sql", query=(f"select list(event_id) as ids from {up_rel} where batch_date = "
                                                          f"DATE '{batch_date}' and (" + " or ".join(c["filters"]) + ")"))
                            filtered = sorted(_as_list(fr[0]["ids"]))
                        sev_k = sev_m
                    except Exception as exc:  # noqa: BLE001  over the cap or unreadable: abstain, never sample
                        proof.update({"reproduced": False, "kind": "discrepancy_only", "replay_scope": "unavailable"})
                        proof["limitations"].append(
                            f"The model's SQL depends on other rows, so only a whole-batch replay could prove it, and "
                            f"that replay is unavailable ({exc}). No sampled replay was attempted.")
                        return proof
            if model == "int_shipment_events_valid":
                pins = sorted({r["dest_pin"] for r in kept_rows})
                _, reference = tb.call("sql", query="select * from ref.pincodes where pincode in (" +
                                       ",".join(f"'{p}'" for p in pins) + ")")
                _, rsrc = tb.call("git_show", sha=head, path="dbt/models/rej_shipment_events.sql")
                reject_sql = render_model(rsrc["content"], batch_date)
                control_sql = faulty_sql
                known = reference[0]["pincode"]
                pin_fix = {r["event_id"]: known for r in missing_rows}
                control_desc = (f"same model and rows, with the {len(missing_rows)} unknown destination PINs replaced by a "
                                f"PIN that ref.pincodes knows ({known})")
                faulty_desc = f"{model} at {head[:10]} on the observed rows (unknown PINs kept as delivered)"
            else:
                parent = tb.git_parent(h["commit"])
                _, psrc = tb.call("git_show", sha=parent, path=mpath)
                control_sql = render_model(psrc["content"], batch_date)
                faulty_desc = f"{model} at {h['commit'][:10]}"
                control_desc = f"{model} at {parent[:10]} (previous version)"
            upstream_name = upstream
            if scope == "full_batch":
                oev, observed = _observed(tb, f"(select event_id, batch_date from {up_rel} where batch_date = DATE '{batch_date}'"
                                              + "".join(f" and not coalesce(({f}), false)" for f in c["filters"]) + ")",
                                          f"main.{model}", c["rejections"], batch_date, full_batch=True)
            else:  # the sample's ids come from the same SQL, never from masked rows pasted back into a query
                ids_sql = f"select event_id from ({q_missing}) union select event_id from ({q_kept})"
                oev, observed = _observed(tb, f"(select event_id, batch_date from {up_rel} where batch_date = DATE '{batch_date}' "
                                              f"and event_id in ({ids_sql}))", f"main.{model}", c["rejections"], batch_date)
            path.write_text(MODEL_TEMPLATE.format(
                incident=incident, hid=h["id"], title=h["statement"][:90].replace('"', "'"), model=model,
                faulty_desc=faulty_desc, control_desc=control_desc, n=len(sample), upstream=c["upstream"],
                batch=batch_date, sample_ev=f"{sev_m}, {sev_k}", path=rel, sample=json.dumps(sample, default=str),
                reference=json.dumps(reference, default=str), faulty_sql=json.dumps(faulty_sql),
                control_sql=json.dumps(control_sql), reject_sql=json.dumps(reject_sql),
                filtered=json.dumps(filtered), pin_fix=json.dumps(pin_fix), upstream_name=upstream_name,
                cast_ts=up_rel.startswith("main."), mode=("counterfactual input (control rows differ: unknown PINs replaced)"
                                                         if pin_fix else "identical inputs"),
                observed=json.dumps(observed)))
            proof["sample_evidence"] = sev_m
            proof["replay_scope"] = scope
            proof["detail"] = (f"{miss} events lost at {model}; " + (f"replayed the whole batch ({len(sample)} rows) because the "
                               f"model's SQL depends on other rows" if scope == "full_batch" else
                               f"sample uses {len(missing_rows)} of them plus {len(kept_rows)} kept rows"))
            control_rows = [dict(r, dest_pin=pin_fix.get(r["event_id"], r["dest_pin"])) for r in sample]
            cast_ts = up_rel.startswith("main.")
            fres = replay.sql_replay(upstream_name, sample, reference, faulty_sql, reject_sql, set(filtered), cast_ts)
            cres = replay.sql_replay(upstream_name, control_rows, reference, control_sql, reject_sql, set(filtered), cast_ts)
            rep = {"engine": "duckdb-in-memory (external access off, config locked)", "executed": True,
                   "inputs_sha256": replay.sha256_json({"rows": sample, "reference": reference}),
                   "control_inputs_sha256": replay.sha256_json({"rows": control_rows, "reference": reference}),
                   "sandbox": "SQL engine sandbox: no file or network access",
                   "mode": "counterfactual_input" if control_rows != sample else "identical_inputs"}
            outcome = {k: (r["signature"] if r["error"] is None else {"error": r["error"]})
                       for k, r in (("faulty", fres), ("control", cres))}
            spec = {"faulty_version": faulty_desc, "control_version": control_desc, "model": model,
                    "observed_defect": observed, "observed_evidence": oev}
            return _finish(tb, proof, h, incident, out_dir, rel, path, spec, rep, outcome, observed)
        elif cat == "permission_revoked":
            regions = ctx["profile"]["regions"]
            proof["detail"] = "Per-region accounting: " + ", ".join(f"{r['region']} {r['missing']}/{r['total']} lost" for r in regions)
            proof["limitations"].append("The IAM state can't be replayed read-only in a sandbox, so the cause is shown by "
                                        "change correlation (Terraform commit, IAM audit entry, AccessDenied log lines) "
                                        "rather than by a reproduction test.")
            return proof
        else:
            proof["limitations"].append("No executable reproduction exists for this hypothesis; only the discrepancy "
                                        "itself is proven by the reconciliation query.")
            return proof
    except Exception as exc:  # proof generation must never crash the investigation
        proof["limitations"].append(f"Proof generation failed: {type(exc).__name__}: {exc}")
        return proof
    return proof


def _as_list(v):
    if v is None:
        return []
    if isinstance(v, str):
        return json.loads(v.replace("'", '"'))
    return list(v)


def _set_dependent(sql: str) -> bool:
    """Whether a row's fate may depend on other rows (kept for callers; see replay_scope)."""
    return replay_scope(sql)[0] != "sample"


def replay_scope(sql: str, upstream: str | None = None) -> tuple[str, str]:
    """Classify one model's SQL from its parsed syntax tree (sqlglot, DuckDB dialect):

    - ("sample", why): a single flat SELECT (no CTE, no subquery) over one relation whose filters and
      projections look at one row at a time, so replaying a sample of rows decides each row's fate exactly;
    - ("full_batch", why): the result for a row can depend on other rows of the same relation (window
      functions, aggregates, DISTINCT, GROUP BY, HAVING, QUALIFY, LIMIT, OFFSET, set operations, or any
      CTE or subquery), so only the whole batch can be replayed;
    - ("abstain", why): the SQL reads another relation (a join, or a subquery over a different table),
      calls a volatile function (random, clock, sequence) or can't be parsed, so no exact replay of the
      upstream rows alone can decide it.
    This is a conservative classifier for these shapes, not a general SQL dependency analysis."""
    import sqlglot
    from sqlglot import exp
    try:
        trees = [t for t in sqlglot.parse(sql, read="duckdb") if t is not None]
    except Exception as e:  # noqa: BLE001
        return "abstain", f"the SQL could not be parsed ({type(e).__name__})"
    if len(trees) != 1:
        return "abstain", f"expected one statement, found {len(trees)}"
    tree = trees[0]
    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    tables = {t.name.lower() for t in tree.find_all(exp.Table) if t.name and t.name.lower() not in ctes}
    if upstream:
        tables.add(upstream.lower())
    if any(True for _ in tree.find_all(exp.Join)) or len(tables) > 1:
        return "abstain", f"the SQL reads more than one relation ({', '.join(sorted(tables)) or 'a join'})"
    volatile = {"random", "rand", "uuid", "gen_random_uuid", "now", "current_timestamp", "current_date",
                "current_time", "get_current_timestamp", "today", "setseed", "nextval"}
    names = {(f.name or type(f).__name__).lower() for f in tree.find_all(exp.Func)}
    names |= {type(f).__name__.lower() for f in tree.find_all(exp.Func)}
    if names & (volatile | {"currenttimestamp", "currentdate", "currenttime", "rand", "uuid"}):
        return "abstain", "the SQL calls a volatile function (random, clock or sequence), so a replay can't be exact"
    reasons = []
    for node, label in ((exp.Window, "a window function"), (exp.AggFunc, "an aggregate"),
                        (exp.Distinct, "DISTINCT"), (exp.Group, "GROUP BY"), (exp.Having, "HAVING"),
                        (exp.Qualify, "QUALIFY"), (exp.Limit, "LIMIT"), (exp.Offset, "OFFSET"),
                        (exp.Union, "a set operation"), (exp.Intersect, "a set operation"),
                        (exp.Except, "a set operation")):
        if any(True for _ in tree.find_all(node)):
            reasons.append(label)
    # any nested SELECT (a CTE or a subquery) is treated as possibly cross-row: no row-local inference
    if len(list(tree.find_all(exp.Select))) > 1:
        reasons.append("a CTE or subquery")
    if reasons:
        return "full_batch", "depends on other rows: " + ", ".join(dict.fromkeys(reasons))
    if not isinstance(tree, exp.Select):
        return "abstain", f"top-level statement is {type(tree).__name__}, not a SELECT"
    return "sample", "one relation, row-at-a-time filters and projections"


def _observed(tb: Toolbox, sample_rel: str, downstream: str, rejections: list[str], batch_date: str,
              full_batch: bool = False) -> tuple[str, dict]:
    """Production's signed per-id error over the replayed rows, retained rows included.

    Expected multiplicity of each id = its rows in sample_rel; produced = its rows in the downstream
    table plus its rows in any declared rejection model, computed from the warehouse and never from
    the code under test. On a sample, extra ids are not observable. On the full batch they are: any id
    the downstream table holds for the batch that sample_rel lacks is counted as extra. The signature is
    computed on raw ids inside the warehouse and only then masked, the same way the replay rows are."""
    rej = " + ".join(f"coalesce((select count(*) from {r} x where x.batch_date = DATE '{batch_date}' "
                     f"and x.event_id = k.event_id), 0)" for r in rejections) or "0"
    rej_keys = "".join(f" union select event_id from {r} where batch_date = DATE '{batch_date}'" for r in rejections)
    keys = ("select event_id from s union select event_id from dn" + rej_keys if full_batch else "select event_id from s")
    q = (f"with s as (select event_id, count(*) as want from {sample_rel} group by 1), "
         f"dn as (select event_id, count(*) as n from {downstream} where batch_date = DATE '{batch_date}' group by 1), "
         f"k as ({keys}) "
         f"select list(k.event_id || '=' || coalesce(s.want, 0) || '=' || (coalesce(dn.n, 0) + {rej}) order by k.event_id) "
         f"as per_id from k left join s using (event_id) left join dn using (event_id)")
    expected, produced = [], []
    for item in _as_list(tb.raw_value(q)):
        eid, want, got = item.rsplit("=", 2)
        expected += [eid] * int(want)
        produced += [eid] * int(got)
    sig = replay.signature(expected, produced)
    from .masking import mask
    sig = mask(sig)
    ev, _ = tb.call("sql", query=f"select len(per_id) as ids_compared from ({q})")
    return ev, sig


def _defect(ids: list[str], written: list[str]) -> dict:
    return replay.signature(ids, written)


def _counts(sig: dict) -> str:
    return ", ".join(f"{len(sig.get(k) or [])} {k}" for k in ("lost", "duplicated", "partial", "extra"))


def judge_outcome(rep: dict, outcome: dict | None, observed: dict) -> list[str]:
    """Reasons the replay does NOT reproduce the incident; an empty list means it does."""
    reasons = []
    if not rep.get("executed"):
        return [f"causal replay unavailable ({rep.get('sandbox')}); retrieved code was not executed"]
    if not observed or not any(observed.get(k) for k in ("lost", "partial", "duplicated", "extra")):
        return ["production shows no defect on the replayed rows, so there is nothing for a replay to reproduce"]
    f, c = outcome["faulty"], outcome["control"]
    if "error" in f:
        reasons.append(f"faulty version raised {f['error']}")
    elif f != observed:
        same_counts = _counts(f) == _counts(observed)
        reasons.append(f"faulty version's per-id error ({_counts(f)}) differs from production's ({_counts(observed)})"
                       + ("; the counts match but the ids or multiplicities don't" if same_counts else ""))
    if "error" in c:
        reasons.append(f"control raised {c['error']}")
    elif c != replay.CLEAN:
        reasons.append(f"control is not clean: {_counts(c)}")
    return reasons


def _finish(tb, proof, h, incident, out_dir, rel, path, spec, rep, outcome, observed) -> dict:
    """Reproduced only if both versions ran cleanly on identical inputs, the faulty one shows exactly the
    defect observed in production, and the healthy control shows none."""
    reasons = judge_outcome(rep, outcome, observed)
    reproduced = not reasons
    bundle = {"incident": incident, "hypothesis": h["id"], "spec": spec, "replay": rep, "outcome": outcome,
              "reproduced": reproduced, "reasons": reasons}
    bpath = out_dir / f"{h['id']}_bundle.json"
    bpath.write_text(json.dumps(bundle, indent=2, default=str))
    artifacts = {str(p.relative_to(out_dir.parent.parent)): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in (path, bpath, out_dir / f"{h['id']}_discrepancy.sql") if p.exists()}
    aev, _ = tb.call("artifact_hashes", incident=incident, hashes=artifacts)
    proof.update({"reproduced": reproduced, "kind": "causal_replay" if reproduced else
                  ("discrepancy_only" if not rep.get("executed") else "replay_mismatch"),
                  "engine": rep.get("engine"), "sandbox": rep.get("sandbox"), "inputs_sha256": rep.get("inputs_sha256"),
                  "replay_mode": rep.get("mode"),
                  "expected_defect": {k: len(observed[k]) for k in ("lost", "duplicated", "partial", "extra")},
                  "faulty_result": "error" if outcome and "error" in outcome["faulty"] else
                  ({k: len(outcome["faulty"][k]) for k in ("lost", "duplicated", "partial", "extra")} if outcome else "not executed"),
                  "control_result": "error" if outcome and "error" in outcome["control"] else
                  ({k: len(outcome["control"][k]) for k in ("lost", "duplicated", "partial", "extra")} if outcome else "not executed"),
                  "bundle_path": str(bpath.relative_to(out_dir.parent.parent)), "artifacts": artifacts,
                  "artifact_evidence": aev, "test_path": rel, "command": f"pytest runtime/{rel}"})
    if reproduced:
        proof["detail"] = (proof["detail"] + "; " if proof["detail"] else "") + (
            (f"on identical inputs" if rep.get("mode") != "counterfactual_input" else "with only the suspected input changed")
            + f" the faulty version loses {len(observed['lost'])}, duplicates {len(observed['duplicated'])}, partly loses "
            f"{len(observed['partial'])} and adds {len(observed['extra'])} events, "
            f"the same per-id error as production with every other event intact; the control accounts for every event")
    else:
        proof["limitations"].extend(reasons)
    return proof

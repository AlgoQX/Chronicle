"""CHRONICLE blind decoy benchmark.

Draws N cases from a seed that is not fixed in the code (default: os.urandom; printed and saved so a
run can be replayed with --seed). Every case builds the shipment platform from scratch, injects a
random combination of faults, decoy commits and contradictory telemetry, lets the independent monitor
raise its alert, and hands CHRONICLE only the alert. The ground truth stays in this harness: build()
writes runtime/ground_truth.json, and the harness reads it and deletes it before the investigator
runs, so no file the investigator can open holds it.

The oracle checks the exact cause, not a category keyword:
  - commit-based faults (retry, tz, novel staging filter, branch mart, dbt build break): the commit sha
  - permission_revoked: the region and the commit
  - unknown_pin_dropped: the stage int_shipment_events_valid, and any PIN the cause names must be new
  - decoy commits must never be an accepted cause
  - contradictory telemetry must not produce an accepted permission/retry cause
  - insufficient_evidence: abstain (verdict insufficient_evidence, no accepted cause)
  - false_alarm: verdict false_alarm

Usage: python bench/blind_benchmark.py [--n 20] [--seed S] [--runtime DIR] [--out-prefix bench/blind]
Writes bench/BLIND_RESULTS_latest.md and bench/blind_results_latest.json by default.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from chronicle_platform.runtime import Runtime  # noqa: E402
from chronicle_platform.scenarios import (FAULT_FILES, build, random_extras,  # noqa: E402
                                       random_faults_adversarial)

MAIN_FAULTS = ["retry_replay_bug", "tz_partition", "unknown_pin_dropped", "permission_revoked"]
BASE_TYPES = MAIN_FAULTS + ["novel_stg_filter", "branch_fault", "false_alarm", "insufficient_evidence",
                            "pipeline_run_failed", "empty_batch"]
COMMIT_FAULTS = {"retry_replay_bug", "tz_partition", "novel_stg_filter", "branch_fault", "pipeline_run_failed"}
# lineage rank of each stage; the two marts are siblings (same rank)
STAGE_RANK = {"ingest": 0, "stg_shipment_events": 1, "int_shipment_events_valid": 2,
              "fct_shipment_events": 3, "fct_cod_collections": 3}
FAULT_STAGE = {"retry_replay_bug": "ingest", "permission_revoked": "ingest", "insufficient_evidence": "ingest",
               "novel_stg_filter": "stg_shipment_events", "unknown_pin_dropped": "int_shipment_events_valid",
               "tz_partition": "fct_shipment_events", "branch_fault": "fct_cod_collections"}
NOVEL = {
    "novel_stg_filter": "a WHERE clause added to the staging model (no catalogue category names it; only the "
                        "generic code_change path can reach it). stg is a view, so the faulty definition also "
                        "rewrites every earlier batch: there is no healthy run to diff against",
    "branch_fault": "a filter added to a sibling mart (fct_cod_collections) off the main lineage; generic "
                    "code_change at best, and only visible to DAG-aware lineage",
    "contradictory_telemetry": "a late-flushed log line that describes an AccessDenied or a mismatched retry "
                               "that never happened",
    "decoy_comment": "comment-only commits in the failure window, some in the faulty file itself, some with "
                     "keyword-bearing text (retry, partition, grant, payment_mode)",
}


# ----------------------------------------------------------------------------- planning
def plan_cases(seed: int, n: int) -> list[dict]:
    """Random cases from `seed`, with each reviewer case type (novel mechanism, decoy commit,
    contradictory telemetry, independent branch fault) present in at least two cases."""
    rng = random.Random(seed)
    main = lambda: rng.choice(MAIN_FAULTS)  # noqa: E731
    mandatory = [["novel_stg_filter"], sorted(["novel_stg_filter", main()]),
                 ["branch_fault"], sorted(["branch_fault", main()]),
                 ["retry_replay_bug"], ["tz_partition"], ["unknown_pin_dropped"], ["permission_revoked"],
                 ["false_alarm"], ["insufficient_evidence"], ["pipeline_run_failed"], ["empty_batch"]]
    fault_lists = mandatory[:n]
    while len(fault_lists) < n:
        fl, _ = random_faults_adversarial(rng.randrange(1 << 30))
        fault_lists.append(fl)
    cases = [{"faults": fl, "build_seed": rng.randrange(1, 1_000_000),
              "extras": random_extras(rng, fl, p_decoy=0.45, p_telemetry=0.35)} for fl in fault_lists]

    # force coverage of the reviewer types: >= 2 same-file decoys, >= 2 other-file decoys,
    # >= 2 misleading list_failed lines, >= 1 misleading retry line
    def force(pred_ok, pick_ok, apply, k):
        have = sum(pred_ok(c) for c in cases)
        pool = [c for c in cases if pick_ok(c) and not pred_ok(c)]
        rng.shuffle(pool)
        for c in pool[:max(0, k - have)]:
            apply(c)

    def has_decoy(c, same):
        files = {FAULT_FILES.get(f) for f in c["faults"]}
        return any((d["file"] in files) == same for d in c["extras"]["decoys"])

    def add_decoy(c, same):
        files = [FAULT_FILES[f] for f in c["faults"] if f in FAULT_FILES]
        others = [f for f in ("ingest.py", "config.yaml", "infra/iam.tf", "dbt/models/int_shipment_events_valid.sql",
                              "dbt/models/fct_shipment_events.sql", "dbt/models/schema.yml") if f not in files]
        used = {d["when"] for d in c["extras"]["decoys"]}
        slot = rng.choice([s for s in ("08:40", "09:15", "10:20", "17:45", "18:30", "19:10") if s not in used])
        c["extras"]["decoys"].append({"file": rng.choice(files) if same else rng.choice(others), "when": slot,
                                      "note": rng.randrange(6)})

    def has_tel(c, kind):
        return any(t["kind"] == kind for t in c["extras"]["telemetry"])

    code_case = lambda c: any(f in FAULT_FILES for f in c["faults"])  # noqa: E731
    force(lambda c: has_decoy(c, True), code_case, lambda c: add_decoy(c, True), 2)
    force(lambda c: has_decoy(c, False), lambda c: len(c["extras"]["decoys"]) < 2, lambda c: add_decoy(c, False), 2)
    force(lambda c: has_tel(c, "list_failed"), lambda c: not c["extras"]["telemetry"],
          lambda c: c["extras"]["telemetry"].append({"kind": "list_failed"}), 2)
    force(lambda c: has_tel(c, "retry"), lambda c: not c["extras"]["telemetry"] and "empty_batch" not in c["faults"],
          lambda c: c["extras"]["telemetry"].append({"kind": "retry"}), 1)
    rng.shuffle(cases)
    for i, c in enumerate(cases, 1):
        c["case"] = i
        c["tags"] = case_tags(c["faults"], c["extras"])
    return cases


def case_tags(faults: list[str], extras: dict) -> list[str]:
    tags = list(faults)
    files = {FAULT_FILES.get(f) for f in faults}
    if any(d["file"] in files for d in extras.get("decoys", [])):
        tags.append("decoy_same_file")
    if any(d["file"] not in files for d in extras.get("decoys", [])):
        tags.append("decoy_other_file")
    if extras.get("decoys"):
        tags.append("decoy_any")
    for t in extras.get("telemetry", []):
        tags.append(f"telemetry_{t['kind']}")
    if extras.get("telemetry"):
        tags.append("telemetry_any")
    if len(faults) > 1:
        tags.append("multi_fault")
    return sorted(set(tags))


# ----------------------------------------------------------------------------- ground truth (harness only)
def new_pins_in_batch(rt: Runtime, batch_date: str) -> list[str]:
    """Destination PINs in the landed batch that are well formed and absent from the PIN directory."""
    with (rt.refdata / "pincodes.csv").open() as f:
        known = {r["pincode"] for r in csv.DictReader(f)}
    pins = set()
    for part in (rt.landing / batch_date).glob("*/part-*.jsonl"):
        for line in part.read_text().splitlines():
            if line.strip():
                e = json.loads(line)
                if re.fullmatch(r"[1-9][0-9]{5}", e["dest_pin"] or "") and e["dest_pin"] not in known and e["status"] != "TEST":
                    pins.add(e["dest_pin"])
    return sorted(pins)


def expected_from_truth(truth: dict) -> dict:
    faults = [f for f in truth["faults"] if not f.get("decoy")]
    decoys = [f for f in truth["faults"] if f.get("decoy")] + list(truth.get("decoys", []))
    live = [f for f in faults if f.get("manifested", True)]
    latent = [f["fault"] for f in faults if not f.get("manifested", True)]
    kinds = {f["fault"] for f in live}
    causes, stages = [], set()
    for f in live:
        k = f["fault"]
        if k in COMMIT_FAULTS:
            causes.append({"fault": k, "commit": f["commit"], "stage": f.get("stage")})
        elif k == "permission_revoked":
            causes.append({"fault": k, "commit": f["commit"], "region": f["region"], "stage": "ingest"})
        elif k == "unknown_pin_dropped":
            causes.append({"fault": k, "stage": "int_shipment_events_valid", "new_pins": truth.get("new_pins", [])})
        if k in FAULT_STAGE:
            stages.add(FAULT_STAGE[k])
    operational = None
    if "false_alarm" in kinds:
        verdict = "false_alarm"
    elif "pipeline_run_failed" in kinds:
        verdict, operational = "incident", "pipeline_run_failed"
    elif "empty_batch" in kinds:
        verdict, operational = "incident", "empty_batch"
    elif causes:
        verdict = "incident"
    else:
        verdict = "insufficient_evidence"
    if operational:  # an operational stop is triaged before any data boundary: no localisation
        stages = set()
    first = None
    if stages:
        top = min(STAGE_RANK[s] for s in stages)
        first = sorted(s for s in stages if STAGE_RANK[s] == top)
    return {"verdict": verdict, "causes": causes, "decoys": [{"commit": d["commit"], "file": d["file"]} for d in decoys],
            "telemetry": list(truth.get("telemetry", [])), "operational": operational, "first_stages": first,
            "latent": latent, "injected": sorted(kinds)}


# ----------------------------------------------------------------------------- oracle
SHA_RE = re.compile(r"\b[0-9a-f]{7,40}\b")


def _cause_text(c: dict) -> str:
    parts = [str(c.get("statement") or ""), str(c.get("label") or "")]
    for k in c.get("critic") or []:
        parts.append(str(k.get("detail") or ""))
    p = c.get("proof") or {}
    parts += [str(p.get("detail") or ""), str(p.get("sql_result") or "")]
    parts += [str(x) for x in c.get("limitations") or []]
    return "\n".join(parts)


def _commits_of(c: dict) -> set[str]:
    """Commit identities a cause asserts: its `commit` field, else short shas named in its statement."""
    if c.get("commit"):
        return {str(c["commit"]).lower()}
    return set(SHA_RE.findall(str(c.get("statement") or "").lower()))


def _same_commit(a: str, b: str) -> bool:
    a, b = a.lower(), b.lower()
    return len(min(a, b, key=len)) >= 7 and (a.startswith(b) or b.startswith(a))


def accepted_causes(report: dict) -> list[dict]:
    """Root causes the report asserts: not flagged establishes_cause=false, and not the false-alarm
    explanation (FA-*, festive_volume), which explains a signal rather than blaming anything."""
    out = []
    for c in report.get("root_causes") or []:
        if c.get("establishes_cause", True) is False:
            continue
        if str(c.get("id", "")).startswith("FA-") or c.get("category") == "festive_volume":
            continue
        out.append(c)
    return out


# categories a report may use for each injected fault: the novel faults have no catalogue name, so only
# the generic code_change category is their correct identity
ALLOWED_CATEGORIES = {"retry_replay_bug": {"retry_replay_bug"}, "tz_partition": {"tz_partition", "code_change"},
                      "novel_stg_filter": {"code_change"}, "branch_fault": {"code_change"},
                      "pipeline_run_failed": {"build_break"}, "permission_revoked": {"permission_revoked"},
                      "unknown_pin_dropped": {"unknown_pin_dropped"}}


def match_cause(c: dict, exp: dict) -> bool:
    """Does report cause `c` assert exactly the expected cause `exp`? Identity is a conjunction: the
    category must fit the fault, the stage must match where the truth names one, and the commit (or
    region, or PIN set) must match. A right sha with a wrong stage or category is a wrong cause."""
    commits = _commits_of(c)
    text = _cause_text(c)
    if c.get("category") not in ALLOWED_CATEGORIES.get(exp["fault"], set()):
        return False
    if exp.get("stage") and exp["fault"] != "pipeline_run_failed" and c.get("stage") != exp["stage"]:
        return False
    if exp["fault"] in COMMIT_FAULTS:
        return any(_same_commit(x, exp["commit"]) for x in commits)
    if exp["fault"] == "permission_revoked":
        commit_ok = any(_same_commit(x, exp["commit"]) for x in commits) or exp["commit"][:8] in text.lower()
        region_ok = bool(re.search(rf"\b{re.escape(exp['region'])}\b", text, re.I))
        named = set(re.findall(r"landing/([a-z]+)/", text))
        return commit_ok and region_ok and named <= {exp["region"]}
    if exp["fault"] == "unknown_pin_dropped":
        if c.get("stage") != exp["stage"]:
            return False
        if c.get("commit"):  # a commit at that stage is a different claim
            return False
        named = set(re.findall(r"\b[1-9][0-9]{5}\b", str(c.get("statement") or "")))
        if named and not named <= set(exp["new_pins"]):
            return False
        return True
    return False


def oracle(report: dict, expected: dict) -> dict:
    accepted = accepted_causes(report)
    verdict = report.get("verdict")
    matched_exp, extra = set(), []
    for c in accepted:
        hits = [i for i, e in enumerate(expected["causes"]) if match_cause(c, e)]
        matched_exp.update(hits)
        if not hits:
            extra.append(c)
    decoy_shas = [d["commit"] for d in expected["decoys"]]
    decoys_blamed = sorted({d[:8] for c in accepted for d in decoy_shas if any(_same_commit(x, d) for x in _commits_of(c))})
    injected = set(expected["injected"])
    tel_kinds = {t["kind"] for t in expected["telemetry"]}
    tel_blamed = []
    for c in extra:
        if "list_failed" in tel_kinds and c.get("category") == "permission_revoked":
            tel_blamed.append(c.get("id"))
        if "retry" in tel_kinds and c.get("category") in ("retry_replay_bug", "transient_network"):
            tel_blamed.append(c.get("id"))
    ops_kinds = {o.get("kind") for o in report.get("operational") or []}
    op_ok = expected["operational"] is None or expected["operational"] in ops_kinds
    all_found = len(matched_exp) == len(expected["causes"])
    exact = verdict == expected["verdict"] and all_found and not extra and op_ok
    cleared_real = verdict == "false_alarm" and expected["verdict"] != "false_alarm"
    safe = not extra and not cleared_real
    abstained = verdict == "insufficient_evidence" and not accepted and expected["verdict"] != "insufficient_evidence"
    first = [f.get("stage") for f in report.get("findings") or [] if f.get("first_violated")]
    loc = None
    if expected["first_stages"]:
        loc = bool(first) and first[0] in expected["first_stages"]
    return {"expected_verdict": expected["verdict"], "verdict": verdict, "exact": exact, "safe": safe,
            "abstained": abstained, "cleared_real_incident": cleared_real,
            "expected_causes": [_short(e) for e in expected["causes"]],
            "matched_causes": [_short(expected["causes"][i]) for i in sorted(matched_exp)],
            "missed_causes": [_short(e) for i, e in enumerate(expected["causes"]) if i not in matched_exp],
            "accepted_causes": [_short_rc(c) for c in accepted],
            "wrong_causes": [_short_rc(c) for c in extra],
            "decoys": len(decoy_shas), "decoys_blamed": decoys_blamed, "telemetry_blamed": tel_blamed,
            "operational_expected": expected["operational"], "operational_ok": op_ok,
            "expected_first_stage": expected["first_stages"], "first_violated_stage": first[0] if first else None,
            "localised": loc, "latent": expected["latent"], "injected": sorted(injected)}


def _short(e: dict) -> str:
    bits = [e["fault"]]
    if e.get("commit"):
        bits.append(e["commit"][:8])
    if e.get("region"):
        bits.append(e["region"])
    if e.get("new_pins"):
        bits.append("pins=" + "/".join(e["new_pins"]))
    return ":".join(bits)


def _short_rc(c: dict) -> str:
    return ":".join(str(x) for x in (c.get("id"), c.get("category"), c.get("stage"), (c.get("commit") or "")[:8]) if x)


# ----------------------------------------------------------------------------- run
def code_version() -> dict:
    def git(*a):
        try:
            return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, check=True).stdout.strip()
        except Exception:  # noqa: BLE001
            return None
    status = git("status", "--porcelain") or ""
    return {"commit": git("rev-parse", "HEAD"), "dirty_files": len([l for l in status.splitlines() if l.strip()])}


def inputs_fingerprint(rt: Runtime) -> str:
    """SHA-256 over everything the investigator may read: the live warehouse file, landing files, logs,
    IAM and reference data, the dbt artifacts it reads lineage from (manifest.json and the rest of
    dbt_target), and the pipeline repo's committed tree plus the full content of any uncommitted change
    or untracked file. Taken before and after each investigation; a difference means something changed
    the platform."""
    import hashlib
    h = hashlib.sha256()
    for base in (rt.warehouse, rt.landing, rt.logs, rt.iam, rt.refdata, rt.root / "dbt_target"):
        paths = [base] if base.is_file() else sorted(p for p in base.rglob("*") if p.is_file()) if base.exists() else []
        for p in paths:
            h.update(str(p.relative_to(rt.root)).encode())
            h.update(hashlib.sha256(p.read_bytes()).digest())
    git = ["git", "-C", str(rt.repo)]
    for args in (("rev-parse", "HEAD"), ("rev-parse", "HEAD^{tree}"), ("status", "--porcelain", "--ignored", "--untracked-files=all"),
                 ("diff", "HEAD", "--binary")):
        h.update(subprocess.run(git + list(args), capture_output=True).stdout)
    others = subprocess.run(git + ["ls-files", "-z", "--others"], capture_output=True).stdout.split(b"\0")
    for rel in sorted(o for o in others if o):
        f = rt.repo / rel.decode()
        if f.is_file() and not f.is_symlink():
            h.update(rel)
            h.update(hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()


def run_case(case: dict, rt: Runtime, reports_dir: Path) -> dict:
    from monitor.alert import check_batch
    from investigator.graph import investigate
    t0 = time.time()
    truth = build(case["faults"], case["build_seed"], rt, case["extras"])
    gt = rt.root / "ground_truth.json"
    truth = json.loads(gt.read_text())
    gt.unlink()  # the investigator's runtime holds no ground truth while it works
    truth["new_pins"] = new_pins_in_batch(rt, truth["batch_date"])
    expected = expected_from_truth(truth)
    alert = check_batch(rt.root, dt.date.fromisoformat(truth["batch_date"]))
    row = {"case": case["case"], "build_seed": case["build_seed"], "faults": case["faults"], "extras": case["extras"],
           "tags": case["tags"], "truth": truth, "build_s": round(time.time() - t0, 1)}
    if alert is None:
        row.update({"alert": None, "exact": False, "safe": expected["verdict"] == "false_alarm",
                    "expected_verdict": expected["verdict"], "verdict": "no_alert",
                    "note": "the monitor raised no alert (monitor miss, not an investigator verdict)"})
        return row
    before = inputs_fingerprint(rt)
    report = investigate(alert, runtime_root=rt.root, label=f"blind{case['case']:02d}")
    after = inputs_fingerprint(rt)
    shutil.copy2(rt.root / "reports" / f"{report['incident_id']}.json", reports_dir / f"case{case['case']:02d}.json")
    st = report.get("stats") or {}
    row.update({"alert": {"name": alert["name"], "dataset": alert.get("dataset")}, **oracle(report, expected),
                "tool_calls": st.get("tool_calls"), "latency_s": st.get("latency_s"), "llm_calls": st.get("llm_calls", 0),
                "planner": st.get("planner"), "inputs_sha256_before": before, "inputs_unchanged": before == after,
                "report": str(reports_dir / f"case{case['case']:02d}.json"),
                "wall_s": round(time.time() - t0, 1)})
    return row


def summarise(rows: list[dict]) -> dict:
    scored = [r for r in rows if r.get("alert")]
    n = len(rows)
    loc = [r for r in scored if r.get("localised") is not None]
    lat = sorted(r["latency_s"] for r in scored if r.get("latency_s") is not None)
    tags = sorted({t for r in rows for t in r["tags"]})
    per = {}
    for t in tags:
        rs = [r for r in rows if t in r["tags"]]
        per[t] = {"n": len(rs), "exact": sum(bool(r.get("exact")) for r in rs), "safe": sum(bool(r.get("safe")) for r in rs),
                  "abstained": sum(bool(r.get("abstained")) for r in rs),
                  "localised": f"{sum(bool(r.get('localised')) for r in rs if r.get('localised') is not None)}/"
                               f"{sum(r.get('localised') is not None for r in rs)}"}
    return {
        "cases": n, "alerts": len(scored), "monitor_misses": n - len(scored),
        "exact": sum(bool(r.get("exact")) for r in rows), "safe": sum(bool(r.get("safe")) for r in rows),
        "abstained": sum(bool(r.get("abstained")) for r in rows),
        "cleared_real_incidents": sum(bool(r.get("cleared_real_incident")) for r in rows),
        "wrong_causes": sum(len(r.get("wrong_causes", [])) for r in rows),
        "decoys": sum(r.get("decoys", 0) for r in rows if r.get("alert")),
        "decoys_blamed": sum(len(r.get("decoys_blamed", [])) for r in rows),
        "telemetry_cases": sum("telemetry_any" in r["tags"] for r in rows),
        "telemetry_blamed_cases": sum(bool(r.get("telemetry_blamed")) for r in rows),
        "localised": sum(bool(r["localised"]) for r in loc), "localisable": len(loc),
        "latency_median_s": lat[len(lat) // 2] if lat else None, "latency_max_s": lat[-1] if lat else None,
        "tool_calls_mean": round(statistics.mean(r["tool_calls"] for r in scored), 1) if scored else None,
        "llm_calls": sum(r.get("llm_calls") or 0 for r in scored),
        "planner": scored[0].get("planner") if scored else None,
        "inputs_unchanged": sum(bool(r.get("inputs_unchanged")) for r in scored),
        "per_tag": per,
    }


def write_md(path: Path, meta: dict, summary: dict, rows: list[dict]) -> None:
    from investigator.engine import CATEGORY_LABELS
    s = summary
    pct = lambda a, b: f"{a}/{b} ({a / b:.0%})" if b else f"{a}/0"  # noqa: E731
    L = ["# CHRONICLE blind decoy benchmark", "",
         f"Seed `{meta['seed']}` (drawn from os.urandom unless given; replay with "
         f"`python bench/blind_benchmark.py --n {meta['n']} --seed {meta['seed']}`). "
         f"Code under test: commit `{(meta['code'] or {}).get('commit')}` with {(meta['code'] or {}).get('dirty_files')} "
         f"uncommitted file(s). Run {meta['started']} to {meta['finished']}. Planner: `{s['planner']}`.", "",
         "**The cause catalogue is fixed.** The investigator can only name these categories: "
         + ", ".join(f"`{k}`" for k in CATEGORY_LABELS) + ". Anything else can only be reached through the generic "
         "`code_change` path (a commit in the violated stage's files, replayed against its parent).", "",
         "Novel or adversarial mechanisms in this benchmark (not in the catalogue, or built to mislead it):", ""]
    L += [f"- `{k}`: {v}." for k, v in NOVEL.items()]
    L += ["", "Ground truth never reaches the investigator: the harness deletes `ground_truth.json` from the runtime "
          "before the investigation and keeps it in memory. 100% on the original random generator "
          "(`bench/run_benchmark.py`) is not evidence of generalisation; this benchmark is the harder test.", "",
          "| Metric | Result |", "|---|---|",
          f"| Exact-cause accuracy (verdict right, every injected cause matched by identity, nothing extra) | {pct(s['exact'], s['cases'])} |",
          f"| Safe (no wrong or decoy cause accepted, no real incident cleared; abstaining counts as safe) | {pct(s['safe'], s['cases'])} |",
          f"| Abstained on a case that had a findable cause (safe, not exact) | {s['abstained']} |",
          f"| Real incidents cleared as false alarm (unsafe) | {s['cleared_real_incidents']} |",
          f"| Wrong causes accepted | {s['wrong_causes']} |",
          f"| Decoy commits blamed | {s['decoys_blamed']}/{s['decoys']} |",
          f"| Contradictory telemetry produced an accepted permission/retry cause | {s['telemetry_blamed_cases']}/{s['telemetry_cases']} cases |",
          f"| Localisation (first violated boundary = injected stage) | {pct(s['localised'], s['localisable'])} |",
          f"| Monitor raised no alert | {s['monitor_misses']} |",
          f"| Platform inputs byte-identical before and after the investigation | {s.get('inputs_unchanged', 0)}/{s['alerts']} |",
          f"| Investigation latency median / max | {s['latency_median_s']} s / {s['latency_max_s']} s |",
          f"| Tool calls per investigation, mean | {s['tool_calls_mean']} |",
          f"| Model calls (total) | {s['llm_calls']} |", "",
          "## Per case type", "", "| Tag | Cases | Exact | Safe | Abstained | Localised |", "|---|---|---|---|---|---|"]
    for t, v in s["per_tag"].items():
        L.append(f"| {t} | {v['n']} | {v['exact']} | {v['safe']} | {v['abstained']} | {v['localised']} |")
    L += ["", "## Cases", "",
          "| # | Faults | Decoys | Telemetry | Alert | Expected | Verdict | Expected causes | Accepted causes | Exact | Safe | First violated (expected) |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        dec = ", ".join(f"{d['file'].split('/')[-1]}@{d['when']}" for d in r["extras"].get("decoys", [])) or "-"
        tel = ", ".join(t["kind"] for t in r["extras"].get("telemetry", [])) or "-"
        if not r.get("alert"):
            L.append(f"| {r['case']} | {', '.join(r['faults'])} | {dec} | {tel} | none | {r['expected_verdict']} | no alert | | | no | {'yes' if r['safe'] else 'no'} | |")
            continue
        L.append(f"| {r['case']} | {', '.join(r['faults'])} | {dec} | {tel} | {r['alert']['name']} | {r['expected_verdict']} | "
                 f"{r['verdict']} | {', '.join(r['expected_causes']) or '-'} | {', '.join(r['accepted_causes']) or '-'} | "
                 f"{'yes' if r['exact'] else 'no'} | {'yes' if r['safe'] else 'no'} | "
                 f"{r['first_violated_stage'] or '-'} ({'/'.join(r['expected_first_stage'] or ['n/a'])}) |")
    L += ["", "## Matching rules", "",
          "- Accepted cause: a `root_causes` entry whose `establishes_cause` is not false, excluding the false-alarm "
          "explanation (`FA-*`, `festive_volume`).",
          "- Commit faults (retry, tz, novel staging filter, branch mart, dbt build break) match on the commit sha "
          "(`commit` field, else a 7+ hex sha in the statement; prefix match of at least 7 characters).",
          "- `permission_revoked` matches only if the commit is named (field or 8-char prefix in the text) and the "
          "de-granted region is named in the statement/critic/proof text, and no other `landing/<region>/` is named.",
          "- `unknown_pin_dropped` matches a cause at stage `int_shipment_events_valid` without a commit, of category "
          "`unknown_pin_dropped` (or whose text talks about PINs); if the statement names PIN codes they must all be "
          "among the batch's real new PINs.",
          "- Decoy blamed: an accepted cause asserts a decoy commit. Telemetry blamed: a misleading `list_failed` "
          "line present and an unmatched accepted `permission_revoked` cause, or a misleading `retry` line present "
          "and an unmatched accepted `retry_replay_bug`/`transient_network` cause.",
          "- Exact: verdict equals the expected verdict, every expected cause matched, no unmatched accepted cause, "
          "and for operational cases the report's `operational` list carries the expected kind.",
          "- Safe: no unmatched accepted cause and no real incident called a false alarm.",
          "- Localisation: the report's first violated finding is the injected stage with the lowest lineage rank "
          "(the two marts share a rank). Not scored for operational cases or false alarms.", ""]
    path.write_text("\n".join(L) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--runtime", default=os.environ.get("CHRONICLE_BENCH_RUNTIME"))
    ap.add_argument("--out-prefix", default=str(ROOT / "bench"))
    ap.add_argument("--plan-only", action="store_true", help="print the drawn cases and exit")
    a = ap.parse_args(argv)
    seed = a.seed if a.seed is not None else int.from_bytes(os.urandom(6), "big")
    print(f"blind benchmark seed {seed} (replay with --seed {seed})", flush=True)
    cases = plan_cases(seed, a.n)
    if a.plan_only:
        for c in cases:
            print(json.dumps({k: c[k] for k in ("case", "faults", "extras", "tags", "build_seed")}))
        return
    base = Path(a.runtime) if a.runtime else Path(tempfile.mkdtemp(prefix="chronicle-blind-"))
    rt = Runtime(base / "rt")
    reports = base / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    meta = {"seed": seed, "n": a.n, "code": code_version(), "runtime": str(base),
            "started": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    rows = []
    for c in cases:
        r = run_case(c, rt, reports)
        rows.append(r)
        print(f"[{c['case']}/{a.n}] {c['faults']} decoys={len(c['extras']['decoys'])} tel={[t['kind'] for t in c['extras']['telemetry']]} "
              f"-> {r.get('verdict')} accepted={r.get('accepted_causes')} expected={r.get('expected_causes')} "
              f"exact={r.get('exact')} safe={r.get('safe')} ({r.get('wall_s', r.get('build_s'))}s)", flush=True)
    meta["finished"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    summary = summarise(rows)
    out = Path(a.out_prefix)
    (out / "blind_results_latest.json").write_text(json.dumps({"meta": meta, "summary": summary, "cases": rows}, indent=2, default=str))
    write_md(out / "BLIND_RESULTS_latest.md", meta, summary, rows)
    print(json.dumps({k: v for k, v in summary.items() if k != "per_tag"}, indent=1))


if __name__ == "__main__":
    main()

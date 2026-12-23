"""Demo scenarios: build the platform, run healthy batches, inject faults, run the faulty batch,
let the independent monitor raise its alert, then hand the alert to CHRONICLE.

The harness passes CHRONICLE only the alert. Ground truth is written to runtime/ground_truth/ for the
benchmark and never given to the investigator.
"""
from __future__ import annotations

import datetime as dt
import json
import random
from pathlib import Path

from . import faults, seed
from .runtime import Runtime

FAULTS = {
    "retry_replay_bug": "Retry refactor replays the last committed chunk: equal counts, 300 lost, 300 duplicated",
    "tz_partition": "fct partitions by UTC date: events between 00:00 and 05:30 IST disappear",
    "unknown_pin_dropped": "Newly allotted PIN codes missing from the reference table are silently dropped",
    "permission_revoked": "Terraform change removes the ingestion account's read grant on one landing prefix",
    "insufficient_evidence": "Rows vanish out of band and the run log is lost: no trail to a cause",
    "false_alarm": "Diwali traffic spike trips the volume alert; every event is accounted for",
    "pipeline_run_failed": "A commit breaks the staging SQL and the dbt run fails",
    "pipeline_run_missing": "The batch never runs: no run record, no logs",
    "empty_batch": "The source lands no events for the day",
    "decoy_comment": "Decoy: a comment-only commit to ingest.py in the failure window",
    "novel_stg_filter": "Novel: a commit adds a WHERE clause to stg_shipment_events and COD events vanish at staging",
    "branch_fault": "Branch: a commit to fct_cod_collections drops some COD events; fct_shipment_events stays correct",
}

# Extras (blind benchmark): never causes, always injected on top of a fault list.
#   decoys:    comment-only commits in the failure window (any file, possibly the faulty file itself)
#   telemetry: misleading log lines appended to the faulty run's log by a buggy logger
EXTRA_KINDS = {
    "decoy_comment": "Comment-only commit in the failure window (must never be blamed)",
    "contradictory_telemetry": "Misleading list_failed / retry log line that describes something that did not happen",
}
# decoy commit times: before (morning) or after (evening) every fault commit (11:40-16:05 IST)
DECOY_SLOTS = ["08:40", "09:15", "10:20", "17:45", "18:30", "19:10"]

SCENARIOS = {
    "hero": ["retry_replay_bug"],
    "timezone": ["tz_partition"],
    "new_pins": ["unknown_pin_dropped"],
    "permission": ["permission_revoked"],
    "diwali": ["false_alarm"],
    "no_trail": ["insufficient_evidence"],
    "dbt_failure": ["pipeline_run_failed"],
    "no_trail_decoy": ["decoy_comment", "insufficient_evidence"],
    "missing_run": ["pipeline_run_missing"],
    "empty_batch": ["empty_batch"],
    "novel_stg": ["novel_stg_filter"],
    "cod_branch": ["branch_fault"],
    "decoy_telemetry": ["retry_replay_bug"],
}

# scenarios that carry extras (decoys, contradictory telemetry) on top of their fault list
SCENARIO_EXTRAS = {
    "decoy_telemetry": {"decoys": [{"file": "ingest.py", "when": "18:30", "note": 1},
                                   {"file": "dbt/models/fct_shipment_events.sql", "when": "09:15", "note": 2}],
                        "telemetry": [{"kind": "list_failed"}]},
}

DESCRIPTIONS = {
    "hero": "FedEx-style equal-count corruption: 10,000 in, 10,000 out, 300 lost and 300 duplicated",
    "timezone": "UTC vs IST partition loss between midnight and 05:30 IST",
    "new_pins": "New PIN codes break the enrichment contract",
    "permission": "A least-privilege Terraform change cuts off one landing region",
    "diwali": "Festive volume spike (should be called a false alarm)",
    "no_trail": "Loss with no logs or change trail (should report insufficient evidence)",
    "dbt_failure": "The dbt run fails after a bad commit (must not be cleared)",
    "no_trail_decoy": "Loss with no trail plus a comment-only commit to ingest.py (the commit must not be blamed)",
    "missing_run": "The batch never ran (must not be cleared)",
    "empty_batch": "The source sent nothing (must not be cleared)",
    "novel_stg": "Novel mechanism: a WHERE clause in staging silently drops every COD event",
    "cod_branch": "Independent branch fault in the COD collections mart (main mart stays correct)",
    "decoy_telemetry": "Hero bug plus two comment-only commits and a misleading AccessDenied log line",
    "random": "Random unseen combination of faults",
}

NEW_PINS = ["600901", "600917", "560944", "110962", "400988"]


def list_scenarios() -> list[dict]:
    return [{"name": k, "description": v} for k, v in DESCRIPTIONS.items()]


def random_faults(seed_value: int) -> list[str]:
    rng = random.Random(seed_value)
    roll = rng.random()
    if roll < 0.12:
        return ["false_alarm"]
    if roll < 0.22:
        return ["insufficient_evidence"]
    pool = ["retry_replay_bug", "tz_partition", "unknown_pin_dropped", "permission_revoked"]
    k = 2 if rng.random() < 0.35 else 1
    return sorted(rng.sample(pool, k))


def random_faults_adversarial(seed_value: int) -> tuple[list[str], dict]:
    """random_faults() plus the blind-benchmark mechanisms and extras, from its own RNG stream.

    Used only by bench/blind_benchmark.py; random_faults() itself is unchanged so the existing
    benchmark seeds reproduce exactly. Returns (fault_list, extras)."""
    rng = random.Random(f"adversarial-{seed_value}")
    roll = rng.random()
    if roll < 0.08:
        faults_ = ["false_alarm"]
    elif roll < 0.16:
        faults_ = ["insufficient_evidence"]
    elif roll < 0.22:
        faults_ = ["pipeline_run_failed"]
    elif roll < 0.27:
        faults_ = ["empty_batch"]
    else:
        pool = ["retry_replay_bug", "tz_partition", "unknown_pin_dropped", "permission_revoked",
                "novel_stg_filter", "branch_fault"]
        faults_ = sorted(rng.sample(pool, 2 if rng.random() < 0.35 else 1))
        if {"novel_stg_filter", "branch_fault"} <= set(faults_):
            faults_.remove("branch_fault")  # with COD gone at staging the branch fault cannot show
    return faults_, random_extras(rng, faults_)


FAULT_FILES = {"retry_replay_bug": "ingest.py", "tz_partition": "dbt/models/fct_shipment_events.sql",
               "permission_revoked": "infra/iam.tf", "novel_stg_filter": "dbt/models/stg_shipment_events.sql",
               "branch_fault": "dbt/models/fct_cod_collections.sql",
               "pipeline_run_failed": "dbt/models/stg_shipment_events.sql"}
DECOY_FILES = ["ingest.py", "config.yaml", "infra/iam.tf", "dbt/models/stg_shipment_events.sql",
               "dbt/models/int_shipment_events_valid.sql", "dbt/models/fct_shipment_events.sql",
               "dbt/models/fct_cod_collections.sql", "dbt/models/schema.yml"]


def random_extras(rng: random.Random, fault_list: list[str], p_decoy: float = 0.6, p_telemetry: float = 0.5,
                  force_decoy: str | None = None, force_telemetry: bool = False) -> dict:
    """Draw decoy commits and contradictory telemetry for a case.

    force_decoy: "same_file" (a decoy in the file a real fault edits), "other_file", or None."""
    extras: dict = {"decoys": [], "telemetry": []}
    fault_files = [FAULT_FILES[f] for f in fault_list if f in FAULT_FILES]
    n_decoys = 0
    if force_decoy or rng.random() < p_decoy:
        n_decoys = 1 + (rng.random() < 0.4)
    slots = rng.sample(DECOY_SLOTS, 2)
    for i in range(n_decoys):
        same = (force_decoy == "same_file" and i == 0) or (force_decoy is None and fault_files and rng.random() < 0.5)
        if force_decoy == "other_file" and i == 0:
            same = False
        if same and fault_files:
            rel = rng.choice(fault_files)
        else:
            rel = rng.choice([f for f in DECOY_FILES if f not in fault_files])
        extras["decoys"].append({"file": rel, "when": slots[i], "note": rng.randrange(6)})
    if (force_telemetry or rng.random() < p_telemetry) and "pipeline_run_missing" not in fault_list:
        kinds = ["list_failed"] if "empty_batch" in fault_list else ["list_failed", "retry"]
        extras["telemetry"].append({"kind": rng.choice(kinds)})
    return extras


def _apply_decoys(rt: Runtime, day: dt.date, decoys: list[dict], morning: bool) -> list[dict]:
    out = []
    for d in decoys:
        hh, mm = map(int, d["when"].split(":"))
        if (hh < 11) != morning:
            continue
        note = faults.DECOY_NOTES[d.get("note", 0) % len(faults.DECOY_NOTES)]
        out.append(faults.decoy_comment_commit(rt, day, d["file"], when=dt.time(hh, mm), note=note))
    return out


def _apply_telemetry(rt: Runtime, day: dt.date, specs: list[dict], truth: dict, rng: random.Random) -> list[dict]:
    """Misleading log lines that contradict the platform's real state (never matching a real fault)."""
    out = []
    lost_regions = {f["region"] for f in truth["faults"] if f["fault"] == "permission_revoked"}
    real_offsets = set()
    for f in truth["faults"]:
        if f["fault"] == "retry_replay_bug":
            real_offsets |= {f["expected_missing_offsets"][0], f["expected_missing_offsets"][0] - 300}
    day_dir = rt.landing / str(day)
    regions = sorted(p.name for p in day_dir.iterdir() if p.is_dir()) if day_dir.exists() else []
    regions = regions or ["east", "north", "south", "west"]
    manifest = day_dir / "manifest.json"
    total = json.loads(manifest.read_text())["total_events"] if manifest.exists() else 0
    for s in specs:
        if s["kind"] == "list_failed":
            region = s.get("region") or rng.choice([r for r in regions if r not in lost_regions] or regions)
            out.append(faults.misleading_log_line(rt, day, "list_failed", region=region))
        elif s["kind"] == "retry":
            # an offset strictly inside the rows written, at least one chunk in, not a real retry offset
            choices = [o for o in range(600, max(total - 3000, 900), 300) if o not in real_offsets]
            out.append(faults.misleading_log_line(rt, day, "retry", failed_offset=s.get("failed_offset") or rng.choice(choices)))
    return out


def build(fault_list: list[str], seed_value: int = 1, runtime: Runtime | None = None,
          extras: dict | None = None) -> dict:
    rt = runtime or Runtime()
    rng = random.Random(seed_value)
    # extras and the new mechanisms draw from their own stream so existing seeds reproduce exactly
    xrng = random.Random(f"extras-{seed_value}")
    extras = extras or {}
    variants = extras.get("variants", {})
    festive = "false_alarm" in fault_list
    faulty_day = dt.date(2026, 11, 8) if festive else dt.date(2026, 12, 20)
    days = [faulty_day - dt.timedelta(days=i) for i in (3, 2, 1, 0)]
    rt.setup(days[0])
    pins = [r["pincode"] for r in seed.generate_pincodes()]
    truth = {"faults": [], "batch_date": str(faulty_day), "seed": seed_value}

    for i, day in enumerate(days):
        faulty = day == faulty_day
        n = 10_000
        if faulty and festive:
            n = 26_000
        if faulty and "empty_batch" in fault_list:
            n = 0
        n_new = 0
        if faulty and "unknown_pin_dropped" in fault_list:
            n_new = rng.randint(90, 160)
        events = seed.generate_events(day, n, pins, seed=seed_value * 100 + i, new_pins=NEW_PINS, n_new_pin=n_new)
        rt.land(day, events)
        if not faulty:
            # the environment has the occasional transient write blip on healthy days too
            rt.set_flaky(day, [rng.choice(range(600, 9000, 300))] if i % 2 == 0 else [])
            rt.run_batch(day)
            continue
        decoys = _apply_decoys(rt, day, extras.get("decoys", []), morning=True)
        for f in fault_list:
            if f == "retry_replay_bug":
                truth["faults"].append(faults.retry_replay_bug(rt, day, rng.choice(range(1500, 6000, 300))))
            elif f == "tz_partition":
                truth["faults"].append(faults.tz_partition(rt, day))
            elif f == "permission_revoked":
                truth["faults"].append(faults.permission_revoked(rt, day, rng.choice(["east", "north", "south", "west"])))
            elif f == "unknown_pin_dropped":
                truth["faults"].append({**faults.new_pin_codes(rt, day), "n_new_pin": n_new})
            elif f == "false_alarm":
                truth["faults"].append({"fault": "false_alarm", "stage": None})
            elif f == "pipeline_run_failed":
                truth["faults"].append(faults.dbt_build_failure(rt, day))
            elif f == "pipeline_run_missing":
                truth["faults"].append(faults.missing_run(rt, day))
            elif f == "empty_batch":
                truth["faults"].append(faults.empty_batch(rt, day))
            elif f == "decoy_comment":
                truth["faults"].append(faults.decoy_comment_commit(rt, day, "ingest.py"))
            elif f == "novel_stg_filter":
                truth["faults"].append(faults.novel_stg_filter(rt, day, variants.get(f, xrng.randrange(3))))
            elif f == "branch_fault":
                truth["faults"].append(faults.branch_fault(rt, day, variants.get(f, xrng.randrange(3))))
            # held-out families (added after the investigator was frozen; see bench/heldout_families.py)
            elif f == "refdata_duplicate_keys":
                truth["faults"].append(faults.refdata_duplicate_keys(rt, day, seed_value=seed_value))
            elif f == "dedup_key_narrowed":
                truth["faults"].append(faults.dedup_key_narrowed(rt, day))
            elif f == "ingest_python_filter":
                truth["faults"].append(faults.ingest_python_filter(rt, day))
            elif f == "lane_cap_window":
                truth["faults"].append(faults.lane_cap_window(rt, day))
        decoys += _apply_decoys(rt, day, extras.get("decoys", []), morning=False)
        if decoys:
            truth["decoys"] = decoys
        if "pipeline_run_missing" not in fault_list:
            rt.run_batch(day)
        for f in truth["faults"]:
            if f["fault"] == "retry_replay_bug":
                # the bug only bites if a transient error actually hit a chunk the ingest wrote
                log = (rt.logs / f"run-{day:%Y%m%d}-0030.jsonl").read_text()
                f["manifested"] = '"event": "retry"' in log and f'"failed_offset": {f["expected_missing_offsets"][0]}' in log
        if "insufficient_evidence" in fault_list:
            truth["faults"].append(faults.silent_drop(rt, day, rng.randint(150, 400)))
        if extras.get("telemetry") and "pipeline_run_missing" not in fault_list:
            truth["telemetry"] = _apply_telemetry(rt, day, extras["telemetry"], truth, xrng)
    gt = rt.root / "ground_truth.json"
    gt.write_text(json.dumps(truth, indent=2))
    return truth


def run_scenario(name: str, seed: int | None = None, runtime: Runtime | None = None,
                 investigate: bool = True, fault_list: list[str] | None = None,
                 extras: dict | None = None) -> str | dict:
    seed_value = seed if seed is not None else (random.randrange(1, 10_000) if name == "random" else 1)
    if fault_list is None:
        fault_list = random_faults(seed_value) if name == "random" else SCENARIOS[name]
    if extras is None:
        extras = SCENARIO_EXTRAS.get(name)
    rt = runtime or Runtime()
    truth = build(fault_list, seed_value, rt, extras)
    from monitor.alert import check_batch
    alert = check_batch(rt.root, dt.date.fromisoformat(truth["batch_date"]))
    if alert is None:
        return {"alert": None, "truth": truth}
    if not investigate:
        return {"alert": alert, "truth": truth}
    from investigator.graph import investigate as run_investigation
    label = name if name != "random" else f"random{seed_value}"
    report = run_investigation(alert, runtime_root=rt.root, label=label)
    return report["incident_id"]

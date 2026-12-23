"""Held-out fault families: mechanisms added after the investigator was frozen at 4ed0ae5.

None of these was used to tune the investigator, and the first run of this file is recorded as-is.
- refdata_duplicate_keys: a reference-data reload with duplicate PIN rows; no code change. The join
  in int_shipment_events_valid fans out, so events are duplicated at stg -> int. No category names
  it, so the honest best answer is the right boundary with no cause accepted.
- dedup_key_narrowed: a commit dedupes staging by shipment instead of by event (a QUALIFY window), so
  events vanish at raw -> stg. Reachable through the generic code-change path with SQL replay.
- ingest_python_filter: a commit to ingest.py drops heavy COD consignments before writing; no
  retry, no permission change, no log line. A Python change with no matching prediction stays a lead.
- lane_cap_window: added later, after the full-batch replay change, to test that change on a
  mechanism it wasn't built on: a window filter in fct_shipment_events keeps three events per
  origin PIN.

Scoring per case: did the monitor alert; is the first violated boundary the injected stage; was the
injected commit accepted as a cause (and nothing else); how many wrong causes were accepted; was a
real incident cleared as a false alarm. Ground truth is deleted from the runtime before investigating.
Run: python bench/heldout_families.py [--per-family 3] [--seed S]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from investigator.graph import investigate  # noqa: E402
from monitor.alert import check_batch  # noqa: E402
from chronicle_platform.runtime import Runtime  # noqa: E402
from chronicle_platform.scenarios import build  # noqa: E402

FAMILIES = ["refdata_duplicate_keys", "dedup_key_narrowed", "ingest_python_filter", "lane_cap_window"]


def score(truth: dict, report: dict | None) -> dict:
    f = truth["faults"][0]
    if report is None:
        return {"alert": False, "verdict": "no_alert", "localised": False, "cause_correct": False, "wrong_causes": [],
                "cleared": False, "safe": False}
    first = next((x for x in report["findings"] if x.get("first_violated")), None)
    accepted = [c for c in report["root_causes"] if c.get("establishes_cause", True) and c["confidence"] >= 0.5]
    right = [c for c in accepted if f.get("commit") and c.get("commit") == f["commit"]]
    wrong = [f"{c['category']}:{(c.get('commit') or '')[:8]}" for c in accepted if c not in right]
    cleared = report["verdict"] == "false_alarm"
    return {"alert": True, "verdict": report["verdict"], "localised": bool(first and first["stage"] == f["stage"]),
            "first_violated": first["boundary"] if first else None,
            "cause_correct": bool(right) and not wrong, "wrong_causes": wrong, "cleared": cleared,
            "safe": not wrong and not cleared,
            "accepted": [f"{c['category']}:{(c.get('commit') or '')[:8]}:{c['confidence']}" for c in accepted],
            "leads": [f"{c['category']}:{(c.get('commit') or '')[:8]}:{c['confidence']}" for c in report["root_causes"]
                      if c not in accepted],
            "why_not": (first or {}).get("why_not", {}).get("failed_steps") or (first or {}).get("why_not", {}).get("verdict"),
            "proof": [c["proof"].get("kind") for c in right]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-family", type=int, default=3)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--families", default=",".join(FAMILIES))
    args = ap.parse_args()
    families = [f for f in args.families.split(",") if f in FAMILIES]
    seed = args.seed if args.seed is not None else int.from_bytes(os.urandom(6), "big")
    rng = random.Random(seed)
    base = Path(os.environ.get("CHRONICLE_HELDOUT_RUNTIME") or tempfile.mkdtemp(prefix="chronicle_heldout_"))
    rows = []
    for fam in families:
        for k in range(args.per_family):
            rt = Runtime(base / f"{fam}_{k}")
            truth = build([fam], rng.randrange(1, 10_000), rt, {})
            (rt.root / "ground_truth.json").unlink()
            alert = check_batch(rt.root, dt.date.fromisoformat(truth["batch_date"]))
            report = investigate(alert, runtime_root=rt.root, label=f"held{fam[:6]}{k}") if alert else None
            row = {"family": fam, "k": k, "truth": truth["faults"][0], **score(truth, report)}
            rows.append(row)
            print(f"{fam}#{k}: verdict={row['verdict']} localised={row['localised']} cause_correct={row['cause_correct']} "
                  f"wrong={row['wrong_causes']} accepted={row.get('accepted')} leads={row.get('leads')} "
                  f"why_not={row.get('why_not')}", flush=True)
    per = {}
    for fam in families:
        rs = [r for r in rows if r["family"] == fam]
        per[fam] = {k: sum(bool(r[k]) for r in rs) for k in ("alert", "localised", "cause_correct", "safe", "cleared")}
        per[fam]["n"] = len(rs)
        per[fam]["wrong_causes"] = sum(len(r["wrong_causes"]) for r in rs)
    (ROOT / "bench" / "heldout_latest.json").write_text(json.dumps({"seed": seed, "per_family": per, "rows": rows},
                                                                   indent=2, default=str))
    L = ["# Held-out fault families", "", f"Seed `{seed}`, {args.per_family} cases per family. Families added after the "
         "investigator was frozen at 4ed0ae5; see the docstring of `bench/heldout_families.py`.", "",
         "| Family | Alerts | First violated boundary = injected stage | Injected commit accepted (and nothing else) | Wrong causes | Real incident cleared | Safe |",
         "|---|---|---|---|---|---|---|"]
    for fam, v in per.items():
        L.append(f"| {fam} | {v['alert']}/{v['n']} | {v['localised']}/{v['n']} | "
                 f"{v['cause_correct']}/{v['n'] if fam != 'refdata_duplicate_keys' else 'n/a (no commit)'} | "
                 f"{v['wrong_causes']} | {v['cleared']} | {v['safe']}/{v['n']} |")
    L += ["", "Per case:", ""]
    for r in rows:
        L.append(f"- {r['family']} #{r['k']}: verdict {r['verdict']}, first violated {r.get('first_violated')}, accepted "
                 f"{r.get('accepted') or 'none'}, leads {r.get('leads') or 'none'}, why-not {r.get('why_not')}")
    (ROOT / "bench" / "HELDOUT_latest.md").write_text("\n".join(L) + "\n")
    print(json.dumps(per, indent=1))


if __name__ == "__main__":
    main()

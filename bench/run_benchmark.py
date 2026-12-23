"""CHRONICLE benchmark: unseen random fault combinations, scored against ground truth.

The ground truth is written by the scenario harness and is never visible to the investigator.
Usage: python bench/run_benchmark.py [n_runs] [first_seed]
Writes bench/results_latest.json and bench/RESULTS_latest.md.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from chronicle_platform.runtime import Runtime  # noqa: E402
from chronicle_platform.scenarios import random_faults, run_scenario  # noqa: E402

CAUSE_FAULTS = {"retry_replay_bug", "tz_partition", "unknown_pin_dropped", "permission_revoked"}


def plan(n: int, first_seed: int) -> list[tuple[int, list[str]]]:
    """Random fault combinations from the same generator the demo UI uses (seeded, reproducible)."""
    runs = []
    for i in range(n):
        seed = first_seed + i
        faults = random_faults(seed)
        runs.append((seed, faults))
    return runs


def score(report: dict, truth: dict) -> dict:
    faults = {f["fault"] for f in truth["faults"] if f.get("manifested", True)}
    latent = sorted(f["fault"] for f in truth["faults"] if not f.get("manifested", True))
    expected_causes = faults & CAUSE_FAULTS
    if "false_alarm" in faults:
        expected_verdict = "false_alarm"
    elif expected_causes:
        expected_verdict = "incident"
    else:
        expected_verdict = "insufficient_evidence"
    found = {c["category"] for c in report["root_causes"] if c.get("establishes_cause", True)}
    found &= CAUSE_FAULTS | {"code_change", "transient_network", "source_under_delivery", "other"}
    evidence = {e["id"] for e in report["evidence"]}
    cited = [e for c in report["root_causes"] for e in c["supporting"] + c["contradicting"]]
    cited += [k["evidence"] for c in report["root_causes"] for k in c["critic"] if k.get("evidence")]
    valid = sum(e in evidence for e in cited)
    return {
        "faults": sorted(faults), "latent_faults": latent, "expected_verdict": expected_verdict, "verdict": report["verdict"],
        "expected_causes": sorted(expected_causes), "found_causes": sorted(found),
        "correct": report["verdict"] == expected_verdict and found == expected_causes,
        "false_positive_causes": sorted(found - expected_causes),
        "missed_causes": sorted(expected_causes - found),
        "reproduced": sum(bool(c["proof"].get("reproduced")) for c in report["root_causes"]),
        "citations": len(cited), "valid_citations": valid,
        "tool_calls": report["stats"]["tool_calls"], "latency_s": report["stats"]["latency_s"],
        "planner": report["stats"]["planner"],
        "llm_calls": report["stats"].get("llm_calls", 0),
        "llm_tokens": sum((report["stats"].get("llm_tokens") or {}).values()),
        "model_hypotheses": sum(1 for h in report["root_causes"] + report["rejected_hypotheses"] if h.get("source") == "model"),
        "model_hypotheses_accepted": sum(1 for h in report["root_causes"] if h.get("source") == "model"),
        "rejected_model_calls": sum(1 for e in report["evidence"] if e["tool"] in ("rejected_tool_call", "rejected_claim")),
        "top_confidence": report["root_causes"][0]["confidence"] if report["root_causes"] else None,
    }


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    # 281: first seed window whose 20 draws cover every fault type at least twice (chosen by coverage, before any run)
    first = int(sys.argv[2]) if len(sys.argv) > 2 else 281
    rt = Runtime(Path(os.environ.get("CHRONICLE_BENCH_RUNTIME", ROOT / "runtime_bench")))
    rows = []
    for i, (seed, faults) in enumerate(plan(n, first), 1):
        t0 = time.time()
        inc = run_scenario("random", seed=seed, runtime=rt, fault_list=faults)
        if isinstance(inc, dict):
            truth = inc["truth"]
            rows.append({"run": i, "seed": seed, "faults": faults, "verdict": "no_alert", "correct": False,
                         "expected_verdict": "?", "note": "monitor raised no alert"})
            continue
        report = json.loads((rt.root / "reports" / f"{inc}.json").read_text())
        truth = json.loads((rt.root / "ground_truth.json").read_text())
        r = {"run": i, "seed": seed, "incident": inc, **score(report, truth), "wall_s": round(time.time() - t0, 1)}
        rows.append(r)
        print(f"[{i}/{n}] seed {seed} {r['faults']} -> {r['verdict']} {r['found_causes']} "
              f"{'OK' if r['correct'] else 'WRONG'} ({r['latency_s']}s investigate)", flush=True)
    (ROOT / "bench" / "results_latest.json").write_text(json.dumps(rows, indent=2))
    write_md(rows)


def write_md(rows):
    scored = [r for r in rows if "tool_calls" in r]
    n = len(rows)
    acc = sum(r["correct"] for r in rows)
    incidents = [r for r in scored if r["expected_verdict"] == "incident"]
    fps = sum(len(r["false_positive_causes"]) for r in scored)
    fa = [r for r in scored if r["expected_verdict"] == "false_alarm"]
    fa_ok = sum(r["verdict"] == "false_alarm" for r in fa)
    ins = [r for r in scored if r["expected_verdict"] == "insufficient_evidence"]
    ins_ok = sum(r["verdict"] == "insufficient_evidence" for r in ins)
    cit = sum(r["citations"] for r in scored)
    vcit = sum(r["valid_citations"] for r in scored)
    causes = sum(len(r["expected_causes"]) for r in incidents)
    found = sum(len(set(r["expected_causes"]) & set(r["found_causes"])) for r in incidents)
    repro = sum(r["reproduced"] for r in scored)
    lat = sorted(r["latency_s"] for r in scored)
    tc = [r["tool_calls"] for r in scored]
    planner = scored[0]["planner"] if scored else "?"
    lines = [
        "# CHRONICLE benchmark results", "",
        f"{n} unseen runs, random fault combinations scored against hidden ground truth. "
        f"Planner: `{planner}`. Generated {dt.date.today()} by `bench/run_benchmark.py`.", "",
        "| Metric | Result |", "|---|---|",
        f"| Diagnosis accuracy (verdict and every cause exactly right) | {acc}/{n} ({acc / n:.0%}) |",
        f"| Cause recall on real incidents | {found}/{causes} |",
        f"| False-positive causes (accepted but wrong) | {fps} |",
        f"| Genuine false alarms called false alarm | {fa_ok}/{len(fa)} |",
        f"| No-trail incidents reported as insufficient evidence | {ins_ok}/{len(ins)} |",
        f"| Valid evidence citations | {vcit}/{cit} ({(vcit / cit if cit else 1):.0%}) |",
        f"| Causes backed by a reproducing sandbox test | {repro} |",
        f"| Investigation latency, median / max | {lat[len(lat) // 2]:.1f} s / {lat[-1]:.1f} s |" if lat else "",
        f"| Tool calls per investigation, mean | {sum(tc) / len(tc):.1f} |" if tc else "",
        f"| Model calls / tokens (total) | {sum(r.get('llm_calls', 0) for r in scored)} / {sum(r.get('llm_tokens', 0) for r in scored)} |",
        f"| Model-proposed hypotheses accepted / proposed | {sum(r.get('model_hypotheses_accepted', 0) for r in scored)} / {sum(r.get('model_hypotheses', 0) for r in scored)} |",
        f"| Model tool calls or claims rejected by validation | {sum(r.get('rejected_model_calls', 0) for r in scored)} |",
        "", "Confidence is computed from executed checks, so it is reported per run but not used as a metric.", "",
        "| # | Seed | Injected faults | Expected | CHRONICLE verdict | Causes found | Correct | Reproduced | Top confidence | Tool calls | Latency |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        if "tool_calls" not in r:
            lines.append(f"| {r['run']} | {r['seed']} | {', '.join(r['faults'])} | ? | no alert | | no | | | | |")
            continue
        lines.append(f"| {r['run']} | {r['seed']} | {', '.join(r['faults'])} | {r['expected_verdict']} | {r['verdict']} | "
                     f"{', '.join(r['found_causes']) or '-'} | {'yes' if r['correct'] else 'no'} | {r['reproduced']} | "
                     f"{r['top_confidence'] if r['top_confidence'] is not None else '-'} | {r['tool_calls']} | {r['latency_s']} s |")
    (ROOT / "bench" / "RESULTS_latest.md").write_text("\n".join(l for l in lines if l is not None) + "\n")


if __name__ == "__main__":
    main()

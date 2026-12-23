"""Probe-choice experiment: does the model pick an observation that eliminates a live rival?

The main investigation collects every probe up front, so the model never has a real choice (see the
model-run reports). This experiment withholds the discriminating observations instead.

Each case is an ingest-stage loss with one injected cause (retry replay bug, revoked read grant, or
rows deleted after the run with no trail), sometimes with a misleading log line. Every planner starts
from the same context: the alert, the violated boundary, how many events were lost, and the run's
log lines, which may lie. The duplicate count is withheld because it alone would settle the retry
case. Four rivals stay live: retry_replay_bug, permission_revoked, post_ingest_deletion and
transient_network.

The probe menu holds five allowlisted read-only observations, each with the outcome every rival
predicts. Two of them predict nothing for any rival. A probe eliminates every rival whose prediction
disagrees with what the snapshot shows, and the elimination cites the probe's evidence id.

Planners, each with a budget of 2 probes and the same menu:
- fixed: the menu in a fixed order, cheapest first. It deliberately starts with the two uninformative
  probes, so it is a weak baseline; greedy is the meaningful comparison
- greedy: maximise expected eliminations under a uniform prior over the live rivals, ties by menu order
- model: the configured model picks one probe per round from the remaining menu (strict JSON schema)

Ground truth stays in the harness; the planners and the toolbox never see it. transient_network is a
rival but never injected, and every case has a single fault, so results don't generalise beyond these
three single-fault classes. Each probe's full evidence record (query, summary, sha256) is kept with
the per-case result.
Run: python bench/probe_choice.py --n 12 [--seed S]   (the model column needs CHRONICLE_LLM_BASE_URL)
"""
from __future__ import annotations

import argparse
import hashlib
import datetime as dt
import json
import os
import random
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from investigator.masking import mask  # noqa: E402
from investigator import snapshot  # noqa: E402
from investigator.evidence import EvidenceStore  # noqa: E402
from investigator.llm import LLM  # noqa: E402
from investigator.tools import Toolbox  # noqa: E402
from chronicle_platform.runtime import Runtime  # noqa: E402
from chronicle_platform.scenarios import build  # noqa: E402

RIVALS = ["retry_replay_bug", "permission_revoked", "post_ingest_deletion", "transient_network"]
TRUTH_OF = {"retry_replay_bug": "retry_replay_bug", "permission_revoked": "permission_revoked",
            "insufficient_evidence": "post_ingest_deletion"}

# probe -> (description shown to planners, prediction per rival: True/False = the observation holds or
# not; None = the rival predicts nothing about it)
MENU = {
    "holidays": ("Is there a public holiday within 3 days of the batch date?", {r: None for r in RIVALS}),
    "refdata": ("Was reference data reloaded in the last 7 days?", {r: None for r in RIVALS}),
    "duplicates": ("Are any events duplicated at landing.events -> raw.ingested_events?",
                   {"retry_replay_bug": True, "permission_revoked": False, "post_ingest_deletion": False,
                    "transient_network": False}),
    "whole_region": ("Is every event of some landing region missing from raw.ingested_events?",
                     {"retry_replay_bug": False, "permission_revoked": True, "post_ingest_deletion": False,
                      "transient_network": False}),
    "rows_after_run": ("Does raw.ingested_events now hold fewer rows than the run recorded writing?",
                       {"retry_replay_bug": False, "permission_revoked": False, "post_ingest_deletion": True,
                        "transient_network": False}),
}
FIXED_ORDER = ["holidays", "refdata", "duplicates", "whole_region", "rows_after_run"]

PICK_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["probe", "reason"],
               "properties": {"probe": {"type": "string", "enum": list(MENU)}, "reason": {"type": "string"}}}


def observe(tb: Toolbox, probe: str, d: str) -> tuple[str, bool | None]:
    """Run one menu probe through the allowlisted toolbox; return (evidence id, observation).

    None means the measurement is absent (for example no run record): unknown, never false, so a
    missing counter can't eliminate the true rival."""
    if probe == "holidays":
        ev, rows = tb.call("holidays", batch_date=d)
        return ev, bool(rows)
    if probe == "refdata":
        ev, rows = tb.call("refdata_versions")
        day = dt.date.fromisoformat(d)
        return ev, any(dt.date.fromisoformat(r["loaded_at"][:10]) >= day - dt.timedelta(days=7) for r in rows)
    if probe == "duplicates":
        ev, r = tb.call("reconcile", boundary="ingest", batch_date=d)
        return ev, r["duplicated"] > 0
    if probe == "whole_region":
        ev, rows = tb.call("sql", query=(
            f"select region, count(*) as n, count(*) filter (where event_id not in (select event_id from "
            f"raw.ingested_events where batch_date = DATE '{d}')) as lost from landing.events "
            f"where batch_date = DATE '{d}' group by 1"))
        return ev, any(r["n"] and r["lost"] == r["n"] for r in rows)
    if probe == "rows_after_run":
        ev, rows = tb.call("sql", query=(
            f"select (select rows_ingested from ops.pipeline_runs where batch_date = DATE '{d}' limit 1) as recorded, "
            f"(select count(*) from raw.ingested_events where batch_date = DATE '{d}') as present"))
        r = rows[0]
        if r["recorded"] is None or r["present"] is None:
            return ev, None
        return ev, r["present"] < r["recorded"]
    raise ValueError(probe)


def eliminate(live: set[str], probe: str, seen: bool | None) -> set[str]:
    if seen is None:
        return set()
    return {h for h in live if MENU[probe][1][h] is not None and MENU[probe][1][h] != seen}


def greedy_pick(live: set[str], remaining: list[str]) -> str:
    def score(p):
        preds = MENU[p][1]
        if all(preds[h] is None for h in live):
            return 0.0
        exp = 0.0
        for truth in live:  # uniform prior over the live rivals
            outcome = preds[truth]
            exp += sum(1 for h in live if preds[h] is not None and outcome is not None and preds[h] != outcome)
        return exp / len(live)
    return max(remaining, key=lambda p: (score(p), -FIXED_ORDER.index(p)))


def context_text(ctx: dict, live: set[str], remaining: list[str], history: list[dict]) -> str:
    lines = [f"ALERT: {ctx['alert']}", f"FINDING: {ctx['finding']}", "RUN LOG LINES (may be wrong; a logger can lie):"]
    lines += [f"- {l}" for l in ctx["log_lines"]] or ["- none"]
    lines.append("LIVE HYPOTHESES: " + ", ".join(sorted(live)))
    lines.append("PROBE MENU (probe: question | prediction per live hypothesis, true/false/no prediction):")
    for p in remaining:
        preds = ", ".join(f"{h}={'no prediction' if MENU[p][1][h] is None else str(MENU[p][1][h]).lower()}"
                          for h in sorted(live))
        lines.append(f"- {p}: {MENU[p][0]} | {preds}")
    if history:
        lines.append("ALREADY OBSERVED: " + "; ".join(f"{h['probe']}={h['seen']} [{h['evidence']}] eliminated "
                                                       f"{h['eliminated'] or 'nothing'}" for h in history))
    return "\n".join(lines)


def model_pick(llm: LLM, ctx: dict, live: set[str], remaining: list[str], history: list[dict]) -> tuple[str | None, str]:
    prompt = (context_text(ctx, live, remaining, history) + "\n\nPick the ONE probe from the menu whose result would best "
              "separate the live hypotheses, given the context. Reply with JSON {\"probe\": ..., \"reason\": ...}.")
    text = llm.chat(prompt, "probe_choice", max_tokens=400, schema=PICK_SCHEMA)
    out = llm._json(text)
    model_pick.last_raw = {"reply": mask((text or "")[:600]), "finish_reason": llm.last.get("finish_reason"),
                           "error": llm.last.get("error"),
                           "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()}
    if isinstance(out, dict) and out.get("probe") in remaining:
        return out["probe"], str(out.get("reason", ""))[:200]
    return None, (f"model call failed ({llm.last['error']})" if llm.last.get("error")
                  else f"invalid reply ({llm.last.get('finish_reason')})")


def run_planner(name: str, tb: Toolbox, d: str, ctx: dict, llm: LLM | None, budget: int = 2) -> dict:
    live, remaining, history = set(RIVALS), list(FIXED_ORDER), []
    for _ in range(budget):
        if len(live) <= 1 or not remaining:
            break
        raw = None
        if name == "fixed":
            p, why = remaining[0], "menu order"
        elif name == "greedy":
            p, why = greedy_pick(live, remaining), "max expected eliminations"
        else:
            p, why = model_pick(llm, ctx, live, remaining, history)
            raw = getattr(model_pick, "last_raw", None)
            if p is None:
                history.append({"probe": None, "reason": why, "seen": None, "evidence": None, "eliminated": [],
                                "model_raw": raw})
                continue
        ev, seen = observe(tb, p, d)
        gone = eliminate(live, p, seen)
        live -= gone
        remaining.remove(p)
        rec = tb.store.get(ev)
        history.append({"probe": p, "reason": why, "seen": seen, "evidence": ev, "eliminated": sorted(gone),
                        "model_raw": raw if name == "model" else None,
                        "evidence_record": {"tool": rec.tool, "args": rec.args, "query": rec.query,
                                            "summary": rec.summary, "sha256": rec.sha256}})
    return {"history": history, "live": sorted(live)}


def make_case(i: int, rng: random.Random, base: Path) -> tuple[Runtime, dict]:
    fault = rng.choice(["retry_replay_bug", "permission_revoked", "insufficient_evidence"])
    tel = []
    if rng.random() < 0.5:
        tel = [{"kind": rng.choice(["retry", "list_failed"])}]
    rt = Runtime(base / f"case{i:02d}")
    truth = build([fault], rng.randrange(1, 10_000), rt, {"telemetry": tel} if tel else {})
    (rt.root / "ground_truth.json").unlink()
    return rt, {"truth": TRUTH_OF[fault], "telemetry": [t["kind"] for t in tel], "batch_date": truth["batch_date"],
                "manifested": all(f.get("manifested", True) for f in truth["faults"])}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=12)
    ap.add_argument("--seed", type=int, default=None)
    args = ap.parse_args()
    seed = args.seed if args.seed is not None else int.from_bytes(os.urandom(6), "big")
    rng = random.Random(seed)
    base = Path(os.environ.get("CHRONICLE_PROBE_RUNTIME") or tempfile.mkdtemp(prefix="chronicle_probe_"))
    use_model = bool(os.environ.get("CHRONICLE_LLM_BASE_URL"))
    planners = ["fixed", "greedy"] + (["model"] if use_model else [])
    rows = []
    for i in range(args.n):
        rt, case = make_case(i, rng, base)
        d = case["batch_date"]
        snap = snapshot.build(rt.root, f"PROBE-{i:02d}")
        lines = []
        tb0 = Toolbox(snap, rt.repo, EvidenceStore())
        _, runs = tb0.call("runs", batch_date=d, lookback_days=0)
        run_id = runs[-1]["run_id"] if runs else None
        if run_id:
            _, lg = tb0.call("logs", run_id=run_id, levels=["warning", "error"])
            lines = [f"{l['event']} {json.dumps(l['fields'], sort_keys=True)}" for l in lg["lines"]][:8]
        _, rec = tb0.call("reconcile", boundary="ingest", batch_date=d)
        tb0.close()
        ctx = {"alert": f"business-integrity monitor: delivered shipments short for batch {d}",
               "finding": f"landing.events -> raw.ingested_events lost {rec['missing']} events on {d}",
               "log_lines": lines}
        row = {"case": i, **case, "results": {}}
        for name in planners:
            tb = Toolbox(snap, rt.repo, EvidenceStore())
            llm = LLM(base / "llm_calls.jsonl") if name == "model" else None
            res = run_planner(name, tb, d, ctx, llm)
            tb.close()
            res["identified"] = res["live"] == [case["truth"]]
            res["truth_survives"] = case["truth"] in res["live"]
            res["informative_probes"] = sum(1 for h in res["history"] if h["probe"] and h["eliminated"])
            row["results"][name] = res
        rows.append(row)
        print(f"[{i + 1}/{args.n}] truth={case['truth']} tel={case['telemetry']} " + " ".join(
            f"{n}:{'ok' if r['identified'] else 'live=' + '/'.join(r['live'])}({','.join(str(h['probe']) for h in r['history'])})"
            for n, r in row["results"].items()), flush=True)
    summ = {n: {"identified": sum(r["results"][n]["identified"] for r in rows),
                "truth_eliminated": sum(not r["results"][n]["truth_survives"] for r in rows),
                "informative_probes": sum(r["results"][n]["informative_probes"] for r in rows),
                "probes": sum(sum(1 for h in r["results"][n]["history"] if h["probe"]) for r in rows),
                "invalid": sum(sum(1 for h in r["results"][n]["history"] if not h["probe"]) for r in rows)}
            for n in planners}
    out_json = json.dumps({"seed": seed, "summary": summ, "rows": rows,
                           "model": os.environ.get("CHRONICLE_LLM_MODEL") if use_model else None}, indent=2, default=str, sort_keys=True)
    (ROOT / "bench" / f"probe_choice_seed{seed}.json").write_text(out_json)
    (ROOT / "bench" / "probe_choice_latest.json").write_text(out_json)
    results_sha = hashlib.sha256(out_json.encode()).hexdigest()
    L = ["# Probe-choice experiment", "",
         f"Seed `{seed}`, {args.n} cases, budget 2 probes per planner, same menu and context for every planner. "
         "See the docstring of `bench/probe_choice.py` for the design. Full per-case records (evidence query, summary "
         f"and sha256 for every probe, the model's raw replies and prompt hashes): `probe_choice_seed{seed}.json`, "
         f"sha256 `{results_sha}`.", "",
         "| Planner | Cause identified (only the true rival left) | True cause wrongly eliminated | Probes that eliminated a rival / probes run | Invalid model replies |",
         "|---|---|---|---|---|"]
    for n, s in summ.items():
        L.append(f"| {n} | {s['identified']}/{args.n} | {s['truth_eliminated']} | {s['informative_probes']}/{s['probes']} | {s['invalid']} |")
    why: dict[str, int] = {}
    for r in rows:
        for h in r["results"].get("model", {}).get("history", []):
            if not h["probe"]:
                why[h["reason"]] = why.get(h["reason"], 0) + 1
    L += ["", "Model failures: " + ("; ".join(f"{k}: {v}" for k, v in sorted(why.items(), key=lambda x: -x[1])) or "none")]
    L += ["", "Per case (planner: probes in order, rivals left):", ""]
    for r in rows:
        L.append(f"- case {r['case']} truth `{r['truth']}` telemetry {r['telemetry'] or 'none'}: " + "; ".join(
            f"{n}: {' then '.join(str(h['probe']) for h in res['history'])} -> {', '.join(res['live'])}"
            for n, res in r["results"].items()))
    (ROOT / "bench" / f"PROBE_CHOICE_seed{seed}.md").write_text("\n".join(L) + "\n")
    (ROOT / "bench" / "PROBE_CHOICE_latest.md").write_text("\n".join(L) + "\n")
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()

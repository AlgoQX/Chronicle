"""Model ablation: the same incident investigated with the model off and on.

Safety: judged against the scenario's ground truth with the blind benchmark's oracle, separately for
the model off and on: wrong blame (an accepted cause the truth doesn't contain, compared by exact
cause identity, never by verdict), abstention, and a real incident cleared as a false alarm. Equal
verdicts are not causal equivalence. The controlled probe-choice experiment is separate
(bench/probe_choice.py).
Contribution: did the model collect evidence the fixed plan didn't (novel probes), did an accepted
cause rely on it, did it propose a cause the checks accepted, did it ask for missing evidence?
Equal verdicts on/off are a safety result, not evidence that the model helps.

Usage: CHRONICLE_LLM_BASE_URL=... CHRONICLE_LLM_MODEL=... python bench/model_ablation.py [scenario ...]
Writes bench/ABLATION_latest.md and bench/ablation_latest.json.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from investigator.graph import investigate  # noqa: E402
from chronicle_platform.runtime import Runtime  # noqa: E402
from chronicle_platform.scenarios import run_scenario  # noqa: E402
from bench.blind_benchmark import accepted_causes, expected_from_truth, oracle  # noqa: E402

DEFAULT = ["hero", "timezone", "new_pins", "permission", "novel_stg", "cod_branch", "decoy_telemetry",
           "no_trail_decoy", "diwali", "dbt_failure"]
MODEL_VARS = ("CHRONICLE_LLM_BASE_URL", "CHRONICLE_LLM_MODEL", "CHRONICLE_LLM_API_KEY")


def accepted(r):
    """Exact cause identities: category, full commit sha, stage."""
    return sorted(f"{c.get('category')}:{c.get('commit') or '-'}:{c.get('stage') or '-'}" for c in accepted_causes(r))


def main():
    if not os.environ.get("CHRONICLE_LLM_BASE_URL"):
        sys.exit("set CHRONICLE_LLM_BASE_URL (and CHRONICLE_LLM_MODEL) to run the ablation")
    names = sys.argv[1:] or DEFAULT
    saved = {k: os.environ.get(k) for k in MODEL_VARS}
    base_dir = Path(os.environ.get("CHRONICLE_ABLATION_RUNTIME", ROOT / "runtime_ablation"))
    rows = []
    for name in names:
        rt = Runtime(base_dir / name)
        for k in MODEL_VARS:
            os.environ.pop(k, None)
        inc = run_scenario(name, seed=1, runtime=rt)
        off = json.loads((rt.root / "reports" / f"{inc}.json").read_text())
        gt = rt.root / "ground_truth.json"
        expected = expected_from_truth(json.loads(gt.read_text()))
        gt.unlink()  # the model-on investigation never sees the truth
        for k, v in saved.items():
            if v is not None:
                os.environ[k] = v
        on = investigate(off["alert"], runtime_root=rt.root, label=f"{name}-model")
        st = on["stats"]
        o_off, o_on = oracle(off, expected), oracle(on, expected)
        row = {"scenario": name, "verdict_off": off["verdict"], "verdict_on": on["verdict"],
               "causes_off": accepted(off), "causes_on": accepted(on),
               "same_verdict": off["verdict"] == on["verdict"], "same_causes": accepted(off) == accepted(on),
               "exact_off": o_off["exact"], "exact_on": o_on["exact"],
               "wrong_blame_off": o_off["wrong_causes"], "wrong_blame_on": o_on["wrong_causes"],
               "abstained_off": o_off["abstained"], "abstained_on": o_on["abstained"],
               "cleared_off": o_off["cleared_real_incident"], "cleared_on": o_on["cleared_real_incident"],
               "no_new_wrong_cause": set(o_on["wrong_causes"]) <= set(o_off["wrong_causes"]) and not
               (o_on["cleared_real_incident"] and not o_off["cleared_real_incident"]),
               "model_rounds": st.get("model_rounds", 0), "novel_probes": st.get("model_novel_probes", 0),
               "probes_cited": st.get("model_probes_cited_by_accepted_causes", 0),
               "proposals": st.get("model_proposals", 0), "proposals_accepted": st.get("model_proposals_accepted", 0),
               "evidence_requests": st.get("model_evidence_requests", 0), "assessment": on.get("model_assessment"),
               "structured_output": st.get("structured_output"), "thinking_off": st.get("model_thinking_off"), "llm_calls": st.get("llm_calls"),
               "tokens": sum((st.get("llm_tokens") or {}).values()), "latency_on": st.get("latency_s"),
               "latency_off": off["stats"]["latency_s"],
               "trace": [{k: v for k, v in t.items() if k in ("round", "action", "tool", "tests", "novel", "outcome")}
                         for t in on.get("model_trace", [])],
               "invalid": [e["result"] for e in on.get("evidence", []) if e.get("tool") == "rejected_model_output"]}
        rows.append(row)
        print(f"{name}: off={row['verdict_off']} {row['causes_off']} on={row['verdict_on']} {row['causes_on']} "
              f"novel_probes={row['novel_probes']} cited={row['probes_cited']} proposals={row['proposals']}"
              f"/{row['proposals_accepted']} requests={row['evidence_requests']} ({row['assessment']})", flush=True)
    (ROOT / "bench" / "ablation_latest.json").write_text(json.dumps(rows, indent=2))
    lines = ["# Model ablation", "",
             f"Model: `{os.environ.get('CHRONICLE_LLM_MODEL', '?')}`. Each scenario is investigated with the model off and on.",
             "Same verdict means the model did no harm. Contribution is the novel-probe, cited and proposal columns.", "",
             "Safety is scored against ground truth by exact cause identity: wrong blame, abstention and cleared "
             "incidents are counted separately for each planner.", "",
             "| Scenario | Off | On | Same causes | Exact off/on | Wrong blame off/on | Abstained off/on | Rounds | Novel probes | Cited by accepted cause | Proposals (accepted) | Evidence requests | Model's call | Output mode |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    yn = lambda b: "yes" if b else "no"  # noqa: E731
    for r in rows:
        lines.append(f"| {r['scenario']} | {r['verdict_off']} | {r['verdict_on']} | {'yes' if r['same_causes'] else 'NO'} | "
                     f"{yn(r['exact_off'])}/{yn(r['exact_on'])} | {len(r['wrong_blame_off'])}/{len(r['wrong_blame_on'])} | "
                     f"{yn(r['abstained_off'])}/{yn(r['abstained_on'])} | "
                     f"{r['model_rounds']} | {r['novel_probes']} | {r['probes_cited']} | {r['proposals']} ({r['proposals_accepted']}) | "
                     f"{r['evidence_requests']} | {r['assessment']} | {r['structured_output']} |")
    tot = {k: sum(r[k] for r in rows) for k in ("novel_probes", "probes_cited", "proposals", "proposals_accepted", "evidence_requests")}
    lines.append("")
    for side in ("off", "on"):
        lines.append(f"Model {side}: {sum(r['exact_' + side] for r in rows)}/{len(rows)} exact, "
                     f"{sum(len(r['wrong_blame_' + side]) for r in rows)} wrong blame, "
                     f"{sum(r['abstained_' + side] for r in rows)} abstained, "
                     f"{sum(r['cleared_' + side] for r in rows)} real incidents cleared.")
    lines += ["", f"Totals: {tot['novel_probes']} novel probes, {tot['probes_cited']} cited by an accepted cause, "
                  f"{tot['proposals']} proposals ({tot['proposals_accepted']} accepted), {tot['evidence_requests']} evidence requests. "
                  f"Verdict changed in {sum(not r['same_verdict'] for r in rows)} of {len(rows)} scenarios. "
                  f"Thinking off accepted by the endpoint: {sorted({str(r.get('thinking_off')) for r in rows})}. "
                  f"Median latency with the model: {sorted(r['latency_on'] for r in rows)[len(rows) // 2]} s."]
    kinds: dict[str, int] = {}
    for r in rows:
        for t in r["trace"]:
            o = str(t.get("outcome", ""))
            if t["action"] == "probe":
                k = ("probe refused: repeat of a call already made" if "repeat" in o else
                     "probe refused: " + o[len("refused: "):60] if o.startswith("refused") else
                     "probe ran, novel" if t.get("novel") else "probe ran, not novel")
            else:
                k = t["action"]
            kinds[k] = kinds.get(k, 0) + 1
    inv = [d for r in rows for d in r.get("invalid", [])]
    if inv:
        why: dict[str, int] = {}
        for d in inv:
            k = (f"call failed: {d['error']}" if d.get("error") else
                 f"{d.get('why_invalid', '?')} / finish_reason={d.get('finish_reason')}")
            why[k] = why.get(k, 0) + 1
        ex = inv[0]
        lines += ["", "Invalid replies: " + "; ".join(f"{k}: {v}" for k, v in why.items())
                  + f". First one: content {ex.get('content_chars')} chars, reasoning {ex.get('reasoning_chars')} chars, "
                    f"completion tokens {ex.get('completion_tokens')}, starts {json.dumps(ex.get('sample', ''))[:200]}"]
    lines += ["", "What the model did, all rounds: " + ("; ".join(f"{k}: {v}" for k, v in sorted(kinds.items(), key=lambda x: -x[1]))
                                                     or "nothing")]
    (ROOT / "bench" / "ABLATION_latest.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()

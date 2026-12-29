"""Render a sealed Chronicle report as readable Markdown: verdict, where, why, the reasoning trace
(every check with its evidence id), rejected rivals, proof and limitations.

    python scripts/render_report.py runtime/reports/INC-....json > REPORT.md

The JSON report stays the source of truth; verify it with scripts/verify_report.py.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def render(r: dict) -> str:
    L = [f"# {r['incident_id']}", "",
         f"**Alert:** {r['alert'].get('name')} on `{r['alert'].get('dataset')}`: {r['alert'].get('message')}", "",
         f"**Verdict:** {r['verdict']} (domain {r.get('domain')}, severity {r.get('severity')})", "",
         "## Summary", "", r.get("summary", ""), ""]
    # Optional fields keep historical sealed reports readable without
    # inventing missing dates or claiming a chronology across unknown offsets.
    def inline(value):
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=True)
        text = text.replace("|", "\\u007c").replace("<", "\\u003c").replace(">", "\\u003e")
        text = text.replace(chr(96), "\\u0060").replace("\n", "\\n").replace("\r", "\\r")
        return chr(96) + text + chr(96)

    if r.get("timeline"):
        L += ["## Timeline (recorded observations)", "",
              "Offset-aware observations are normalized to UTC; timezone-unknown and unavailable times are separate.",
              "", "| Time | Basis | Event / context | Evidence |", "|---|---|---|---|"]
        for event in r["timeline"]:
            context = {k: v for k, v in event.items() if k not in ("timestamp", "time_basis", "evidence")}
            stamp = event.get("timestamp")
            L.append(f"| {inline(stamp) if stamp else 'Time unavailable'} | {inline(event.get('time_basis', 'not recorded'))} | {inline(context)} | {inline(event.get('evidence', []))} |")
        L.append("")
    if r.get("affected_dates"):
        L += ["## Affected dates (observed violations and identity gaps)", "",
              "Dates are observed in captured evidence; historical causation and unobserved dates are not established.", ""]
        for day in r["affected_dates"]:
            note = "; " + inline(day["observations"]) if day.get("observations") else ""
            L.append(f"- {inline(day.get('batch_date'))}: {inline(day.get('evidence', []))}{note}")
        L.append("")
    if r.get("causal_chain"):
        L += ["## Causal chain (evidence-linked claims)", ""]
        for item in r["causal_chain"]:
            L.append(f"- {inline(item)}")
        L.append("")
    if r.get("findings"):
        L += ["## Where (event-id reconciliation)", "", "| Boundary | Lost | Duplicated | Partial loss | Extra | Role | Evidence |",
              "|---|---|---|---|---|---|---|"]
        for f in r["findings"]:
            role = "first violated" if f.get("first_violated") else ("on alert lineage" if f.get("on_alert_lineage") else "independent")
            L.append(f"| {f['boundary']} | {f['missing']} | {f['duplicated']} | {f.get('partial', 0)} | {f.get('extra', 0)} | {role} | {', '.join(f['evidence'])} |")
        L.append("")
    for o in r.get("operational") or []:
        L.append(f"- Operational: {o['statement']}")
    for g in r.get("evidence_gaps") or []:
        L.append(f"- Evidence gap: {g['gap']}")
    L += ["", "## Why: explanations and the reasoning trace", ""]
    if not [c for c in r["root_causes"] if c.get("establishes_cause", True)]:
        L += ["Chronicle abstains: no explanation survived the checks and the proof step.", ""]
    for c in r["root_causes"]:
        L += [f"### {c['id']} {c['label']} ({c.get('role') or ('cause' if c.get('establishes_cause', True) else 'observation')})", "",
              c["statement"], "", f"Confidence {c['confidence']}: {c.get('confidence_explanation', '')}", "",
              "| Check | Result | Detail | Evidence |", "|---|---|---|---|"]
        for k in c["critic"]:
            L.append(f"| {k['name']} | {k['result']} | {k['detail'].replace('|', '/')} | {k.get('evidence') or ''} |")
        p = c.get("proof") or {}
        if p.get("kind"):
            L += ["", f"Proof: {p['kind']}, reproduced={p.get('reproduced')}, scope {p.get('replay_scope', 'n/a')}, "
                      f"expected {p.get('expected_defect')}, faulty {p.get('faulty_result')}, control {p.get('control_result')}."]
            for rel, h in (p.get("artifacts") or {}).items():
                L.append(f"- `{rel}` sha256 `{h}`")
        for lim in c.get("limitations") or []:
            L.append(f"- Limitation: {lim}")
        L.append("")
    if r.get("rejected_hypotheses"):
        L += ["## Rivals Chronicle rejected", ""]
        for h in r["rejected_hypotheses"]:
            L.append(f"- **{h['id']} {h['category']}**: {h['statement'][:200]} Rejected because: {h['reason'][:400]}")
        L.append("")
    env = r.get("envelope") or {}
    L += ["## Integrity", "", f"{len(r.get('evidence', []))} hash-chained evidence records; envelope sha256 `{env.get('sha256')}`.",
          "Check with `python scripts/verify_report.py <report.json> --full`.", "", f"Stats: `{json.dumps(r.get('stats'))}`", ""]
    return "\n".join(L)


if __name__ == "__main__":
    print(render(json.loads(Path(sys.argv[1]).read_text())))

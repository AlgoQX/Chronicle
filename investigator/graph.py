"""CHRONICLE investigation workflow (LangGraph).

triage -> snapshot -> reconcile -> localise -> (no violation: assess_false_alarm)
                                            -> correlate -> hypothesise -> critic -> adaptive (model) -> prove
                                            -> score -> report
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import time
from functools import wraps

import duckdb
import yaml
from pathlib import Path
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from . import engine, masking, proof, snapshot
from .evidence import EvidenceStore, seal
from .llm import LLM
from .masking import mask
from .tools import TOOLS, ToolError, Toolbox


class State(TypedDict, total=False):
    alert: dict
    model_trace: list
    model_assessment: Any
    lineage: list
    contracts_ev: str
    contract_gaps: list
    fatal_evidence_gap: bool
    identity_evidence_gap: bool
    operational: list
    volume: dict
    gaps: list
    domain: str
    severity: str
    label: str
    runtime_root: str
    incident_id: str
    batch_date: str
    t0: float
    store: Any
    tb: Any
    llm: Any
    contracts: list
    recon: dict
    runs: list
    runs_ev: str
    baseline: dict
    findings: list
    contexts: list
    hypotheses: list
    verdict: str
    summary: str
    extra_evidence: list
    report: dict


# Source schemas, files and tools are external evidence, not assumptions the
# investigator may silently fill in. A supported node can encounter malformed
# rows, missing tables/files, or a tool failure. Route those failures to a sealed
# abstention without allowing later nodes or the model to infer a diagnosis.
EVIDENCE_FAILURES = (ToolError, duckdb.Error, yaml.YAMLError, OSError,
                     subprocess.SubprocessError, ValueError, TypeError, KeyError,
                     AttributeError, IndexError, OverflowError, RecursionError)


def _evidence_guard(name, fn):
    @wraps(fn)
    def guarded(s: State) -> State:
        try:
            return fn(s)
        except EVIDENCE_FAILURES as exc:
            # Do not copy raw exception text (which can contain retrieved data,
            # query literals or local paths) into the evidence/report.
            reason = type(exc).__name__
            marker = {"failure_type": reason, "completed": False}
            location = ""
            if isinstance(exc, snapshot.SourceEvidenceError):
                reason = exc.failure_type
                marker.update(failure_type=reason, source=exc.source,
                              batch_date=exc.source_date or s.get("batch_date"), line=exc.line)
                location = f" at {exc.source}" + (f" line {exc.line}" if exc.line is not None else "")
            ev = s["store"].record("investigation_evidence_gap", {"stage": name}, "", marker,
                                   f"{name} could not complete ({reason}){location}; evidence unavailable")
            gap = {"gap": f"The {name} step could not complete ({reason}){location}; retrieve valid, complete evidence before retrying.",
                   "evidence": ev.id}
            return {"fatal_evidence_gap": True, "verdict": "insufficient_evidence", "domain": "telemetry",
                    "severity": "high", "gaps": [*(s.get("gaps") or []), gap],
                    "hypotheses": [], "contexts": [],
                    "summary": f"Investigation stopped at {name}: evidence is incomplete [{ev.id}]. "
                               "No root cause or healthy outcome is established."}
    return guarded


def _continue_or_report(next_node):
    def route(s: State) -> str:
        return "report" if s.get("fatal_evidence_gap") else next_node
    return route


def triage(s: State) -> State:
    a = s["alert"]
    inc = f"INC-{a['batch_date'].replace('-', '')}-{s['label']}"
    root = Path(s["runtime_root"])
    snapshot._no_links(root, root / "reports", tree=True)
    (root / "reports").mkdir(exist_ok=True)
    ev_path = root / "reports" / f"{inc}.evidence.jsonl"
    ev_path.unlink(missing_ok=True)
    return {"incident_id": inc, "batch_date": a["batch_date"], "t0": time.time(),
            "store": EvidenceStore(ev_path), "llm": LLM(root / "llm_calls.jsonl")}


def take_snapshot(s: State) -> State:
    root = Path(s["runtime_root"])
    snap = snapshot.build(root, s["incident_id"], s["batch_date"])
    return {"tb": Toolbox(snap, root / "pipeline_repo", s["store"])}


def reconcile(s: State) -> State:
    tb, d = s["tb"], s["batch_date"]
    runs_ev, runs = tb.call("runs", batch_date=d, lookback_days=7)
    run = next((r for r in runs if r["batch_date"] == d), None)
    # pin lineage to the code the failing run executed (latest recorded run if the batch never ran)
    sha = run["git_sha"] if run else (runs[-1]["git_sha"] if runs else None)
    try:
        r = engine.reconcile_all(tb, d, sha=sha, dataset=s["alert"].get("dataset"))
    except (ToolError, duckdb.Error, yaml.YAMLError, ValueError, TypeError, KeyError, AttributeError) as exc:
        # A partial or unsupported contract investigation cannot clear an
        # alert or establish a causal claim. Retain already retrieved evidence
        # and complete an explicit abstention (or independently proved
        # operational failure), rather than crashing or passing incomplete work.
        detail = str(exc) if isinstance(exc, ToolError) else type(exc).__name__
        ev = s["store"].record("contract_evidence_gap", {"batch_date": d}, "", {"reason": detail},
                               "reconciliation unavailable: " + detail)
        return {"contracts": [], "recon": {}, "runs": runs, "runs_ev": runs_ev,
                "baseline": {"healthy_runs": [], "checked": [], "last_healthy": None, "previous_run": None},
                "lineage": [], "contracts_ev": ev.id,
                "contract_gaps": [{"gap": "reconciliation unavailable: " + detail, "evidence": ev.id}]}
    try:
        base = engine.healthy_baseline(tb, r["contracts"], d, runs)
    except engine._BOUNDARY_ERRORS as exc:
        # A failed historical comparison must not erase checked current rows.
        gap = engine._boundary_gap(tb, "historical baseline", d, type(exc).__name__)
        base = {"healthy_runs": [], "checked": [], "last_healthy": None,
                "previous_run": next((r_ for r_ in reversed(runs) if r_["batch_date"] < d), None),
                "gaps": [gap]}
    return {"contracts": r["contracts"], "recon": r["recon"], "runs": runs, "runs_ev": runs_ev, "baseline": base,
            "lineage": r["lineage"], "contracts_ev": r["contracts_evidence"], "contract_gaps": r.get("gaps", [])}


def localise(s: State) -> State:
    return {"findings": engine.localise(s["contracts"], s["recon"], s.get("lineage"))}


def operational(s: State) -> State:
    """Check the run itself before trusting reconciliation: a failed, missing or empty run, or
    missing telemetry, can never be cleared as a false alarm."""
    ops = engine.operational_checks(s["tb"], s["batch_date"], s["runs"], s["runs_ev"], s["baseline"], s["alert"])
    ops["gaps"].extend(s.get("contract_gaps") or [])
    ops["gaps"].extend(s["baseline"].get("gaps") or [])
    for f in s.get("findings") or []:
        if f.get("invalid_identity_rows"):
            ops["gaps"].append({"gap": f"{f['boundary']} contains NULL or blank identity rows; these cannot be accounted for. "
                                      "Valid identity discrepancies are still checked independently.", "evidence": f["evidence"][0]})
        if f.get("rejection_ambiguous"):
            ops["gaps"].append({"gap": f"{f['boundary']} has ambiguous rejection multiplicity: rogue {f.get('rejection_rogue_ids', 0)}, "
                                      f"over-count {f.get('rejection_over_ids', 0)}, partial-count {f.get('rejection_partial_ids', 0)} identities; "
                                      "valid-copy discrepancies are counted, but causal attribution is unavailable.", "evidence": f["evidence"][0]})
    ds = s["alert"].get("dataset")
    if ds and not s.get("lineage") and not s.get("contract_gaps"):
        ops["gaps"].append({"gap": f"the alerting dataset {ds} is not covered by any event-id contract, so the alert "
                                   f"can't be checked or cleared", "evidence": s.get("contracts_ev")})
    # Absence of a contract violation is not proof of arbitrary alert health.
    if not s.get("findings") and not ops["issues"]:
        valid_volume = (s["alert"].get("name") == "volume_anomaly" and
                        ds in ("fct_shipment_events", "main.fct_shipment_events") and
                        ops["volume"]["spike_verified"])
        if not valid_volume:
            ops["gaps"].append({
                "gap": "No independently verified observation supports clearing this alert type or its threshold.",
                "evidence": ops["volume"]["evidence"][0],
            })
    return {"operational": ops["issues"], "gaps": ops["gaps"], "volume": ops["volume"],
            "identity_evidence_gap": any(f.get("invalid_identity_rows") or f.get("rejection_ambiguous") for f in s.get("findings") or [])}


def route_after_localise(s: State) -> str:
    if s.get("fatal_evidence_gap"):
        return "report"
    if s.get("operational") or s.get("identity_evidence_gap") or s.get("contract_gaps"):
        return "assess_operational"
    if s["findings"]:
        return "correlate"
    blocking = [g for g in s.get("gaps") or [] if not g.get("informational")]
    return "assess_false_alarm" if not blocking else "assess_operational"


def assess_operational(s: State) -> State:
    issues, gaps = s.get("operational") or [], s.get("gaps") or []
    kinds = {i["kind"] for i in issues}
    if "pipeline_run_failed" in kinds:
        verdict, domain, severity = "incident", "operational", "high" if s["recon"] else "critical"
    elif kinds & {"empty_batch", "volume_drop", "source_count_mismatch"}:
        verdict, domain, severity = "incident", "source", "high"
    elif kinds & {"contradictory_terminal_state", "run_record_mismatch"}:
        verdict, domain, severity = "insufficient_evidence", "telemetry", "high"
    elif "pipeline_run_missing" in kinds:
        verdict, domain, severity = "insufficient_evidence", "telemetry", "high"
    elif (s.get("identity_evidence_gap") or s.get("contract_gaps")) and any(f.get("missing") or f.get("duplicated") or f.get("partial") or f.get("extra")
                                               for f in s.get("findings") or []):
        # Valid-ID discrepancies are direct observations. Unknown identity rows
        # prevent causal attribution or a healthy verdict but must not erase
        # independently measured valid-ID discrepancies at other boundaries.
        verdict, domain, severity = "incident", "data_integrity", "high"
    else:  # every boundary reconciles but telemetry is missing: refuse to clear it
        verdict, domain, severity = "insufficient_evidence", "telemetry", "medium"
    parts = [i["statement"] for i in issues]
    if s.get("identity_evidence_gap"):
        parts.append("NULL or blank identity rows or ambiguous rejection multiplicity cannot establish a complete accounting; valid-identity discrepancies are independently observed. No causal explanation or remediation is established for the incomplete identity chain.")
    if not issues:
        parts.append(f"The {s['batch_date']} batch cannot be cleared as a false alarm: "
                     f"{'contract evidence is incomplete' if s.get('contract_gaps') else 'required evidence is missing'}.")
    for f in s.get("findings") or []:
        parts.append(_finding_summary(f))
    if gaps:
        parts.append("Evidence gaps: " + "; ".join(g["gap"] for g in gaps) + ".")
    hyps = []
    for i in issues:
        for lead in i.get("leads", []):
            lead["confidence"] = engine.confidence(lead)
            hyps.append(lead)
    return {"hypotheses": hyps, "verdict": verdict, "summary": " ".join(parts), "contexts": [],
            "domain": domain, "severity": severity}


def assess_false_alarm(s: State) -> State:
    tb, a, d = s["tb"], s["alert"], s["batch_date"]
    hol_ev, hol = tb.call("holidays", batch_date=d)
    evs = [s["recon"][c["name"]]["evidence"] for c in s["contracts"]]
    total = s["recon"][s["contracts"][0]["name"]]["upstream_rows"]
    hint = f" around {', '.join(h['name'] for h in hol)}" if hol else ""
    vol = s["volume"]
    volume_cites = " ".join(f"[{e}]" for e in vol["evidence"])
    summary = (f"False alarm. Every one of the {total} events in the {d} batch is accounted for at all "
               f"{len(evs)} stage boundaries {', '.join('[' + e + ']' for e in evs)}. "
               f"The independently verified volume spike ({vol['landed']} versus trailing average "
               f"{vol['trailing_average']:.0f}) {volume_cites}{hint} [{hol_ev}] does not show data loss. "
               "The calendar is context, not proof of demand causality.")
    h = {"id": "FA-H1", "category": "festive_volume" if hol else "other", "stage": None,
         "statement": f"The observed volume spike{hint} exceeds its threshold; no event-id contract is violated.",
         "cites": evs + [hol_ev] + vol["evidence"], "critic": [], "proof": {"reproduced": False, "sql": s["store"].get(evs[0]).query,
         "sql_result": s["store"].get(evs[0]).summary, "test_path": None, "command": None, "detail": "", "limitations": []}}
    ok, bad = s["store"].validate_citations(h["cites"])
    h["critic"] = [engine._check("asiddha", "pass" if not bad else "fail", f"{len(ok)} cited records verified", ok[0]),
                   engine._check("viruddha", "pass", "all boundaries reconcile with zero missing, duplicated or extra events", evs[-1])]
    if hol:
        h["critic"].append(engine._check("kalatita", "pass", f"{hol[0]['name']} on {hol[0]['holiday_date']} coincides with the spike", hol_ev))
    h["confidence"] = round(min(0.95, 0.6 + 0.1 * len(h["critic"])), 2)
    h["confidence_explanation"] = (f"False-alarm heuristic, separate from the cause score: 0.6 plus 0.1 per passed check "
                                   f"({len(h['critic'])} passed), at most 0.95. Not a calibrated probability.")
    return {"hypotheses": [h], "verdict": "false_alarm", "summary": summary, "contexts": [],
            "domain": "volume", "severity": "info"}


def correlate(s: State) -> State:
    ctxs = []
    for f in s["findings"]:
        if f.get("missing"):
            try:  # one why-not witness per finding with lost events; never blocks the investigation
                wev, w = s["tb"].call("why_not", boundary=f["contract"]["name"], batch_date=s["batch_date"])
                f["why_not"] = {**w, "evidence": wev}
            except Exception as exc:  # noqa: BLE001
                f["why_not"] = {"verdict": "error", "note": f"{type(exc).__name__}: {exc}"[:200]}
        ctxs.append(engine.correlate(s["tb"], f, s["batch_date"], s["runs_ev"], s["runs"], s["baseline"]))
    return {"contexts": ctxs}


def _context_text(s: State, i: int) -> str:
    f, ctx = s["findings"][i], s["contexts"][i]
    lines = [f"Alert: {s['alert']['message']}", f"Finding: {f['boundary']} missing={f['missing']} duplicated={f['duplicated']}"]
    for ev in list(s["store"].items.values())[-40:]:
        lines.append(f"{ev.id} [{ev.tool}] {ev.summary[:300]}")
    return "\n".join(lines)


def _sig(tool: str, args: dict) -> str:
    return tool + json.dumps(args, sort_keys=True, default=str)


def _state_text(s: State, trace: list, rounds_left: int) -> str:
    lines = [f"ALERT: {s['alert']['message']}", "FINDINGS:"]
    for f in s["findings"]:
        lines.append(f"- {f['boundary']}: missing {f['missing']}, duplicated {f['duplicated']}, "
                     f"first_violated={f['first_violated']} [{f['evidence'][0]}]")
    lines.append("HYPOTHESES (CHRONICLE's own checks):")
    for h in s["hypotheses"]:
        checks = ", ".join(f"{c['check']}={c['result']}" for c in h.get("critic", []))
        lines.append(f"- {h['id']} {h['category']}{' commit ' + h['commit'][:10] if h.get('commit') else ''}: "
                     f"{h['statement'][:160]} | {checks} | {'REJECTED' if h.get('rejected') else 'alive'}")
    lines.append("EVIDENCE (id, tool, summary):")
    for ev in s["store"].items.values():
        lines.append(f"- {ev.id} [{ev.tool}] {ev.summary[:220]}")
    lines.append("CALLS ALREADY MADE (repeating one is refused; pick something new):")
    lines += [f"- {ev.tool} {json.dumps(ev.args, sort_keys=True, default=str)[:160]}" for ev in s["store"].items.values()
              if ev.tool in TOOLS]
    lines.append("ALLOWED PROBES:")
    lines += [f"- {k}: {v}" for k, v in TOOLS.items()]
    if trace:
        lines.append("YOUR EARLIER ACTIONS: " + "; ".join(f"{t['action']} {t.get('tool', '')} -> {t.get('outcome', '')}" for t in trace))
    lines.append(f"ROUNDS LEFT: {rounds_left}")
    return "\n".join(lines)


def adaptive(s: State) -> State:
    """The model investigates in rounds: it sees CHRONICLE's hypotheses and check results, then picks a
    probe that would separate them, proposes a hypothesis, asks for missing evidence, stops or abstains.
    Probes are allowlisted read-only tools; proposals go through the same critic and replay as CHRONICLE's
    own; the model never sets a verdict or a confidence."""
    llm, tb, store = s["llm"], s["tb"], s["store"]
    if not llm.enabled or not s["findings"]:
        return {"model_trace": [], "model_assessment": None}
    rounds = max(0, min(8, int(os.environ.get("CHRONICLE_LLM_ROUNDS", "4"))))
    baseline = {_sig(e.tool, e.args) for e in store.items.values()}
    trace, gaps, hyps = [], list(s.get("gaps") or []), s["hypotheses"]
    assessment = "no decision"
    budget_s = llm._bounded_seconds("CHRONICLE_LLM_BUDGET_S", 120, 180)
    llm.deadline = time.monotonic() + budget_s
    for r in range(rounds):
        if time.monotonic() >= llm.deadline:
            assessment = "time budget reached"
            store.record("model_budget", {"budget_s": budget_s}, "", {"rounds_done": r},
                         f"model loop stopped after {r} round(s): {budget_s:.0f} s budget reached")
            break
        act = llm.step(_state_text(s, trace, rounds - r))
        if act is None:
            diag = dict(llm.last)
            ev = store.record("rejected_model_output", {"round": r + 1}, "", diag,
                              f"model output did not match the action schema ({diag.get('why_invalid', '?')}, "
                              f"finish_reason={diag.get('finish_reason')})")
            trace.append({"round": r + 1, "action": "invalid", "outcome": "rejected", "evidence": ev.id})
            continue
        entry = {"round": r + 1, "action": act["action"], "reason": act.get("reason", "")[:300]}
        if act["action"] == "probe":
            try:
                args = json.loads(act.get("args_json") or "{}")
                if act.get("tool") not in TOOLS or not isinstance(args, dict):
                    raise ToolError(f"tool {act.get('tool')!r} is not an allowed probe")
                sig = _sig(act["tool"], args)
                if any(_sig(e.tool, e.args) == sig for e in store.items.values()):
                    raise ToolError("repeat of a call already made")
                ev_id, _ = tb.call(act["tool"], _model_probe=True, **args)
                entry.update(tool=act["tool"], args=args, evidence=ev_id, tests=act.get("hypothesis", ""),
                             expect_if_true=act.get("expect_if_true", "")[:200], novel=sig not in baseline,
                             outcome=store.get(ev_id).summary[:160])
            except Exception as exc:  # noqa: BLE001  invalid model calls are recorded, never retried blindly
                ev = store.record("rejected_tool_call", {"tool": act.get("tool"), "args_json": act.get("args_json")}, "",
                                  {"error": str(exc)[:300]}, f"model probe refused: {str(exc)[:160]}")
                entry.update(tool=act.get("tool"), outcome=f"refused: {str(exc)[:120]}", evidence=ev.id)
        elif act["action"] == "propose":
            prop = act.get("proposal") or {}
            commit = (prop.get("commit") or "").strip()
            fi, match = 0, None
            for i, ctx in enumerate(s["contexts"]):
                for cm in ctx["commits"]:
                    if commit and cm["sha"].startswith(commit):
                        fi, match = i, cm
            cat = prop.get("category") if prop.get("category") in engine.CATEGORY_LABELS else "other"
            if match and cat == "other":
                cat = "code_change"
            h = {"id": f"{s['findings'][fi]['stage'][:3].upper()}-M{len(trace) + 1}", "category": cat,
                 "stage": s["findings"][fi]["stage"], "statement": str(prop.get("statement", ""))[:400],
                 "cites": [str(c) for c in (prop.get("cites") or [])][:10], "source": "model", "finding": fi}
            if match:
                h.update(commit=match["sha"], files=match["files"], cause_time=match["date"])
            if not engine.proposal_establishes_cause(cat, hyps, fi):
                h["establishes_cause"] = False
            try:
                h["critic"] = engine.critic(tb, h, s["findings"][fi], s["contexts"][fi], s["batch_date"])
            except (ToolError, duckdb.Error, ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
                ev = store.record("rejected_model_claim", {"hypothesis": h["id"]}, "",
                                  {"reason": type(exc).__name__},
                                  "unsupported model-proposed cause could not be tested")
                h["critic"] = [engine._check("asiddha", "fail", "unsupported or incomplete proposed cause", ev.id)]
            h["rejected"] = any(c["result"] == "fail" and c["check"] in engine.HARD for c in h["critic"])
            if not h["rejected"] and not any(c["result"] == "pass" and c["check"] in ("viruddha", "savyabhicara")
                                             for c in h["critic"]):
                h["rejected"], h["reject_reason"] = True, "no executable check supports this model-proposed claim"
            hyps.append(h)
            entry.update(hypothesis=h["id"], outcome="rejected by checks" if h["rejected"] else "kept for replay")
        elif act["action"] == "request_evidence":
            text = (act.get("evidence_request") or act.get("reason") or "")[:300]
            gaps.append({"gap": f"model asked for evidence CHRONICLE couldn't collect: {text}", "source": "model"})
            entry.update(outcome="recorded as an evidence gap")
        else:
            assessment = act["action"]
            trace.append(entry)
            break
        trace.append(entry)
    return {"model_trace": trace, "model_assessment": assessment, "gaps": gaps, "hypotheses": hyps}


def hypothesise(s: State) -> State:
    hyps = []
    for i, (f, ctx) in enumerate(zip(s["findings"], s["contexts"])):
        hs = engine.generate_hypotheses(f, ctx)
        for h in hs:
            h["finding"] = i
        hyps.extend(hs)
    # Two independently broken sibling stages can share the first
    # three letters (e.g. fct_*). Never overwrite proof files or discard a
    # valid recommendation due to colliding hypothesis IDs.
    ids = [h["id"] for h in hyps]
    for h in hyps:
        if ids.count(h["id"]) > 1:
            h["id"] = f"{h['id']}-F{h['finding'] + 1}"
    return {"hypotheses": hyps}


def critic(s: State) -> State:
    for h in s["hypotheses"]:
        if h.get("critic"):
            continue
        f, ctx = s["findings"][h["finding"]], s["contexts"][h["finding"]]
        h["critic"] = engine.critic(s["tb"], h, f, ctx, s["batch_date"])
        h["rejected"] = any(c["result"] == "fail" and c["check"] in engine.HARD for c in h["critic"])
        if h.get("source") == "model" and not h["rejected"] and not any(c["result"] == "pass" and c["check"] in ("viruddha", "savyabhicara") for c in h["critic"]):
            h["rejected"] = True
            h["reject_reason"] = "no executable check supports this model-proposed claim"
    return {"hypotheses": s["hypotheses"]}


def prove(s: State) -> State:
    root = Path(s["runtime_root"])
    for h in s["hypotheses"]:
        if h.get("rejected"):
            continue
        f, ctx = s["findings"][h["finding"]], s["contexts"][h["finding"]]
        h["proof"] = proof.build(s["tb"], h, f, ctx, s["batch_date"], s["incident_id"], root / "proofs")
    return {"hypotheses": s["hypotheses"]}


def score(s: State) -> State:
    by_finding: dict[int, list] = {}
    for h in s["hypotheses"]:
        by_finding.setdefault(h["finding"], []).append(h)
    for i, hs in by_finding.items():
        engine.counterbalance(hs, s["findings"][i])
    for h in s["hypotheses"]:
        # a model-proposed cause needs the strongest evidence CHRONICLE has: a reproduced replay. Without one it
        # stays a lead, so the model can never upgrade a verdict on checks alone
        if h.get("source") == "model" and h.get("establishes_cause", True) and not (h.get("proof") or {}).get("reproduced"):
            h["establishes_cause"] = False
            if not isinstance(h.get("proof"), dict):
                h["proof"] = {"reproduced": False, "limitations": []}
            h["proof"].setdefault("limitations", []).append(
                "Proposed by the model and not reproduced by a replay, so it is kept as a lead, not a cause.")
        # a model proposal naming the same cause as one of CHRONICLE's own (same finding, category, commit and
        # stage) adds no new causal evidence: it is kept as corroboration, never counted as a second cause
        if h.get("source") == "model" and h.get("establishes_cause", True):
            twin = next((e for e in s["hypotheses"] if e is not h and e.get("source") != "model"
                         and e.get("finding") == h.get("finding") and e.get("category") == h.get("category")
                         and (e.get("commit") or None) == (h.get("commit") or None)
                         and e.get("stage") == h.get("stage") and not e.get("rejected")), None)
            if twin is not None:
                h["establishes_cause"] = False
                h["corroborates"] = twin["id"]
                if not isinstance(h.get("proof"), dict):
                    h["proof"] = {"reproduced": False, "limitations": []}
                h["proof"].setdefault("limitations", []).append(
                    f"Same cause as {twin['id']}; kept as corroboration, not counted as a separate cause.")
        h["confidence"] = engine.confidence(h)
        if not h.get("rejected") and h["confidence"] < 0.5 and h.get("establishes_cause", True):
            h["rejected"] = True
            h["reject_reason"] = f"computed confidence {h['confidence']} below 0.5"
    causes = [h for h in s["hypotheses"] if not h.get("rejected") and h.get("establishes_cause", True)]
    for i, f in enumerate(s["findings"]):
        estimates = [h.get("explains", 0) for h in causes if h["finding"] == i]
        # Count estimates need not refer to disjoint identities. Their maximum
        # is a conservative lower bound on explained loss, not their sum.
        n = max(estimates, default=0)
        f["explained"] = min(n, f["missing"]) if n else 0
        f["unexplained"] = max(f["missing"] - n, 0) if n else f["missing"]
    explained = {h["finding"] for h in causes}
    unexplained = [i for i in range(len(s["findings"])) if i not in explained]
    verdict = "incident" if causes else "insufficient_evidence"
    lost = sum(f["missing"] + f["duplicated"] + f.get("partial", 0) + f.get("extra", 0) + f.get("invalid_identity_rows", 0)
               for f in s["findings"])
    total = max(1, s["recon"][s["contracts"][0]["name"]]["upstream_rows"])
    frac = lost / total
    severity = "critical" if frac >= 0.05 else "high" if frac >= 0.01 else "medium" if lost else "low"
    return {"verdict": verdict, "summary": _summary(s, causes, unexplained), "domain": "data_integrity",
            "severity": severity}


def _finding_summary(f: dict) -> str:
    return (f"{f['boundary']} lost {f['missing']} events and duplicated {f['duplicated']}; "
            f"partial multiplicity loss {f.get('partial', 0)}, unexpected identities {f.get('extra', 0)}; "
            f"unaccountable rows upstream NULL {f.get('upstream_null_ids', 0)}, blank {f.get('upstream_blank_ids', 0)}, "
            f"downstream NULL {f.get('downstream_null_ids', 0)}, blank {f.get('downstream_blank_ids', 0)}; "
            f"rejection NULL {f.get('rejection_null_ids', 0)}, blank {f.get('rejection_blank_ids', 0)}, "
            f"rogue {f.get('rejection_rogue_ids', 0)}, over-count {f.get('rejection_over_ids', 0)}, "
            f"partial-count {f.get('rejection_partial_ids', 0)} identities "
            f"[{f['evidence'][0]}].")


def _summary(s: State, causes: list, unexplained: list) -> str:
    f0 = s["findings"][0]
    r0 = s["recon"][s["contracts"][0]["name"]]
    parts = [f"The {s['batch_date']} batch entered the pipeline with {r0['upstream_rows']} events and "
             f"{r0['downstream_rows']} rows were ingested [{r0['evidence']}]."]
    for i, f in enumerate(s["findings"]):
        tag = "First violated contract" if f["first_violated"] else "Independent violation"
        parts.append(f"{tag}: {_finding_summary(f)}")
        if f.get("explained") and f.get("unexplained"):
            parts.append(f"At least {f['explained']} of the {f['missing']} lost events are accounted for by accepted causes; up to {f['unexplained']} remain unexplained (identity overlap is unverified).")
    for h in causes:
        p = h.get("proof", {})
        rep = " A sandboxed test reproduces it." if p.get("reproduced") else ""
        parts.append(f"Cause ({h['confidence']:.0%}): {h['statement']}{rep}")
    for i in unexplained:
        f = s["findings"][i]
        mut = [h for h in s["hypotheses"] if h["finding"] == i and h.get("establishes_cause") is False and not h.get("rejected")]
        known = f" What is known: {mut[0]['statement']}" if mut else ""
        parts.append(f"The cause of the contract discrepancy at {f['boundary']} could not be established from the available evidence.{known}")
    return " ".join(parts)


def _model_contribution(s: State, accepted: list) -> dict:
    """Ablation counters: did the model collect evidence the fixed plan didn't, and did any of it matter?"""
    trace = s.get("model_trace") or []
    probes = [t for t in trace if t["action"] == "probe" and t.get("args") is not None]
    novel = [t for t in probes if t.get("novel")]
    used = set()
    for h in accepted:
        used |= set(h.get("cites", [])) | {c.get("evidence") for c in h.get("critic", [])}
    return {"model_rounds": len(trace), "model_probes": len(probes), "model_novel_probes": len(novel),
            "model_probes_cited_by_accepted_causes": sum(1 for t in novel if t.get("evidence") in used),
            "model_proposals": sum(1 for t in trace if t["action"] == "propose"),
            "model_proposals_accepted": sum(1 for h in accepted if h.get("source") == "model"),
            "model_evidence_requests": sum(1 for t in trace if t["action"] == "request_evidence")}


def report(s: State) -> State:
    store, llm = s["store"], s["llm"]
    summary = s["summary"]
    narrative = None
    if llm.enabled and s["verdict"] != "false_alarm" and not s.get("fatal_evidence_gap") and not s.get("identity_evidence_gap") and not s.get("contract_gaps"):
        # The model only rewrites the verified summary for readability. Its text is kept beside the
        # deterministic summary (never instead of it) and only if every citation is in the store.
        text = llm.narrative(summary)
        if text:
            cited = re.findall(r"ev-\d{4}", text)
            ok, bad = store.validate_citations(cited)
            if cited and not bad:
                narrative = text.strip()
            else:
                store.record("rejected_claim", {"cited": cited}, "", {"bad": bad, "text": text[:500]},
                             f"model narrative rejected: cites {bad or 'nothing'} not in the evidence store")
    causes = [h for h in s["hypotheses"] if not h.get("rejected")]
    rejected = [h for h in s["hypotheses"] if h.get("rejected")]
    for h in rejected:
        if not h.get("reject_reason"):
            fails = [c for c in h["critic"] if c["result"] == "fail"]
            h["reject_reason"] = "; ".join(f"{c['name']}: {c['detail']}" for c in fails) or "rejected"

    def cause_out(h):
        sup = [c["evidence"] for c in h["critic"] if c["result"] == "pass" and c.get("evidence")]
        con = [c["evidence"] for c in h["critic"] if c["result"] == "fail" and c.get("evidence")]
        p = h.get("proof") or {}
        return {"id": h["id"], "category": h["category"], "label": engine.CATEGORY_LABELS.get(h["category"], h["category"]),
                "stage": h["stage"], "statement": h["statement"], "confidence": h["confidence"],
                "confidence_explanation": h.get("confidence_explanation") or engine.explain_confidence(h),
                "establishes_cause": h.get("establishes_cause", True), "source": h.get("source", "engine"),
                "role": ("cause" if h.get("establishes_cause", True) else
                         "corroboration" if h.get("corroborates") else "lead or observation"),
                "corroborates": h.get("corroborates"),
                "commit": h.get("commit"), "source_file": h.get("source_file"), "supporting": list(dict.fromkeys(h["cites"] + sup)), "contradicting": list(dict.fromkeys(con)),
                "critic": h["critic"], "proof": {k: v for k, v in p.items() if k != "limitations"},
                "limitations": p.get("limitations", [])}

    # Explicit observations only: a run timestamp is not inferred from a commit,
    # and an alerting date alone is not proof of an affected batch.
    timeline = []
    for run in (s.get("runs") or []):
        if run.get("batch_date") == s.get("batch_date") and s.get("runs_ev"):
            for key, kind in (("started_at", "run_started"), ("finished_at", "run_finished")):
                timestamp = run.get(key)
                if timestamp and timestamp not in ("None", "NaT", "null"):
                    timeline.append({"timestamp": timestamp, "kind": kind, "run_id": run.get("run_id"),
                                     "recorded_status": run.get("status"), "evidence": [s["runs_ev"]]})
    findings = s.get("findings") or []
    issues = s.get("operational") or []
    domains = {s.get("domain")} if s.get("domain") else set()
    if findings:
        domains.add("data_integrity")
    if any(i.get("kind") == "pipeline_run_failed" for i in issues):
        domains.add("operational")
    if any(i.get("kind") in ("empty_batch", "volume_drop", "source_count_mismatch") for i in issues):
        domains.add("source")
    if s.get("gaps"):
        domains.add("telemetry")
    affected_refs = list(dict.fromkeys([e for f in findings for e in f.get("evidence", [])] +
                    [e for i in issues if i.get("kind") in ("empty_batch", "volume_drop", "source_count_mismatch", "pipeline_run_failed")
                     for e in i.get("evidence", [])]))
    causal_chain = [{"stage": h.get("stage"), "claim": h.get("statement"), "evidence": h.get("cites", []),
                     "reproduced": bool((h.get("proof") or {}).get("reproduced")),
                     "role": "cause" if h.get("establishes_cause", True) else "lead_or_observation"}
                    for h in causes if s["verdict"] == "incident"]
    rep = {
        "timeline": timeline, "domains": sorted(domains), "causal_chain": causal_chain,
        "affected_dates": [{"batch_date": s["batch_date"], "evidence": affected_refs}] if affected_refs else [],
        "incident_id": s["incident_id"], "scenario": s["label"], "created": dt.datetime.now(dt.timezone.utc).isoformat(),
        "alert": s["alert"], "verdict": s["verdict"], "domain": s.get("domain"), "severity": s.get("severity"),
        "evidence_gaps": s.get("gaps") or [], "operational": s.get("operational") or [],
        "summary": summary, "narrative": narrative,
        "model_trace": s.get("model_trace") or [], "model_assessment": s.get("model_assessment"),
        "findings": [{k: v for k, v in f.items() if k != "contract"} for f in (s.get("findings") or [])],
        "root_causes": [cause_out(h) for h in sorted(causes, key=lambda h: -h["confidence"])],
        "rejected_hypotheses": [{"id": h["id"], "category": h["category"], "statement": h["statement"],
                                 "reason": h["reject_reason"], "critic": h["critic"], "source": h.get("source", "engine"),
                                 "confidence": h.get("confidence")} for h in rejected],
        "stats": {"tool_calls": s["tb"].calls if s.get("tb") is not None else 0, "llm_calls": llm.calls, "llm_tokens": llm.tokens,
                  "llm_logical_calls": llm.logical_calls, "llm_transport_calls": llm.transport_calls, "llm_usage_missing_attempts": llm.usage_missing_attempts,
                  "latency_s": round(time.time() - s["t0"], 2), "planner": llm.name,
                  "evidence_records": len(store.items), "structured_output": llm.format_used,
                  "model_thinking_off": llm.thinking_off,
                  **_model_contribution(s, causes)},
    }
    rep = seal(rep, store)
    root = Path(s["runtime_root"])
    try:
        (root / "reports" / f"{s['incident_id']}.json").write_text(json.dumps(rep, indent=2, default=str))
    finally:
        if s.get("tb") is not None:
            s["tb"].close()
    return {"report": rep}


def build_graph():
    g = StateGraph(State)
    for name, fn in [("triage", triage), ("snapshot", take_snapshot), ("reconcile", reconcile), ("localise", localise), ("operational", operational),
                     ("assess_false_alarm", assess_false_alarm), ("assess_operational", assess_operational), ("correlate", correlate), ("adaptive", adaptive),
                     ("hypothesise", hypothesise), ("critic", critic), ("prove", prove), ("score", score), ("report", report)]:
        # Triage must be able to create the report/evidence destination; a
        # failure to persist a report is a real output failure, not a fabricated
        # successful abstention. Guard the evidence-dependent work only.
        g.add_node(name, fn if name in ("triage", "report") else _evidence_guard(name, fn))
    g.set_entry_point("triage")
    g.add_edge("triage", "snapshot")
    for node, target in [("snapshot", "reconcile"), ("reconcile", "localise"), ("localise", "operational"),
                         ("correlate", "hypothesise"), ("hypothesise", "critic"), ("critic", "adaptive"),
                         ("adaptive", "prove"), ("prove", "score")]:
        g.add_conditional_edges(node, _continue_or_report(target), {target: target, "report": "report"})
    g.add_conditional_edges("operational", route_after_localise, {"correlate": "correlate", "assess_false_alarm": "assess_false_alarm",
                                                                  "assess_operational": "assess_operational", "report": "report"})
    g.add_edge("assess_false_alarm", "report")
    g.add_edge("assess_operational", "report")
    g.add_edge("score", "report")
    g.add_edge("report", END)
    return g.compile()


def investigate(alert: dict, runtime_root: Path, label: str = "adhoc") -> dict:
    if not isinstance(alert, dict):
        raise ValueError("invalid alert")
    day = alert.get("batch_date")
    if not isinstance(day, str) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) is None:
        raise ValueError("invalid alert batch date")
    dt.date.fromisoformat(day)
    if not isinstance(label, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", label):
        raise ValueError("invalid incident label")
    name = alert.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", name):
        raise ValueError("invalid alert name")
    dataset = alert.get("dataset")
    if dataset is not None and (not isinstance(dataset, str) or not re.fullmatch(
            r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?", dataset)):
        raise ValueError("invalid alert dataset")
    if len(json.dumps(alert, default=str)) > 65_536:
        raise ValueError("alert exceeds size limit")
    graph = build_graph()
    # pseudonyms are consistent within this investigation only; set in the caller's context so every
    # node (LangGraph copies the context into its workers) uses the same scope
    masking.set_scope(f"INC-{alert['batch_date'].replace('-', '')}-{label}")
    out = graph.invoke({"alert": alert, "label": label, "runtime_root": str(runtime_root)})
    return out["report"]

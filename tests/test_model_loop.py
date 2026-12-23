"""Acceptance tests T3.x for the adaptive model loop, with scripted stand-in models.

These test the mechanics and the safety rules. Whether a real model adds value is measured by the
ablation in bench/model_ablation.py, run against the configured endpoint in CI.
"""
from __future__ import annotations

import json

import pytest

from investigator import llm as llm_mod
from investigator.graph import investigate


def _accepted(r):
    return sorted((c["category"], c.get("commit")) for c in r["root_causes"] if c.get("establishes_cause", True))


def _script(monkeypatch, actions, narrative="Verified [ev-0001]."):
    queue = list(actions)
    monkeypatch.setenv("CHRONICLE_LLM_BASE_URL", "http://stand-in.invalid/v1")
    monkeypatch.setattr(llm_mod.LLM, "step", lambda self, state: (queue.pop(0) if queue else {"action": "stop", "reason": "done"}))
    monkeypatch.setattr(llm_mod.LLM, "narrative", lambda self, ctx: narrative)


def _act(action, **kw):
    base = {"action": action, "reason": "", "tool": "", "args_json": "", "hypothesis": "", "expect_if_true": "",
            "evidence_request": "", "proposal": {"category": "", "statement": "", "commit": "", "cites": []}}
    base.update(kw)
    return base


@pytest.fixture(scope="module")
def baseline(hero_env):
    rt, _, report = hero_env
    return rt, report


def test_t3_1_probes_are_allowlisted_and_recorded(baseline, monkeypatch):
    rt, report = baseline
    monkeypatch.setenv("CHRONICLE_LLM_ROUNDS", "5")
    _script(monkeypatch, [
        _act("probe", tool="sql", hypothesis="ING-H1", expect_if_true="lost events share no payment mode",
             args_json=json.dumps({"query": "select payment_mode, count(*) as n from landing.events "
                                             "where batch_date = DATE '2026-12-20' group by 1"})),
        _act("probe", tool="drop_everything", args_json="{}"),
        _act("probe", tool="sql", args_json=json.dumps({"query": "delete from raw.ingested_events"})),
        _act("request_evidence", evidence_request="the warehouse writer's own commit log for the run"),
        _act("stop", reason="the retry check separates the hypotheses"),
    ])
    r = investigate(report["alert"], runtime_root=rt.root, label="model-probes")
    trace = r["model_trace"]
    assert [t["action"] for t in trace] == ["probe", "probe", "probe", "request_evidence", "stop"]
    assert trace[0]["novel"] is True and trace[0]["evidence"] in {e["id"] for e in r["evidence"]}
    assert trace[1]["outcome"].startswith("refused") and trace[2]["outcome"].startswith("refused")
    assert r["stats"]["model_novel_probes"] == 1
    assert any(g.get("source") == "model" for g in r["evidence_gaps"])
    # the live warehouse is untouched
    import duckdb
    con = duckdb.connect(str(rt.warehouse), read_only=True)
    assert con.execute("select count(*) from raw.ingested_events where batch_date = DATE '2026-12-20'").fetchone()[0] == 10000
    con.close()


def test_t3_2_fabricated_cause_is_rejected_and_verdict_unchanged(baseline, monkeypatch):
    rt, report = baseline
    _script(monkeypatch, [
        _act("propose", proposal={"category": "permission_revoked", "statement": "Grants were removed.",
                                  "commit": "deadbeef", "cites": ["ev-9999"]}),
        _act("propose", proposal={"category": "other", "statement": "Cosmic rays corrupted the warehouse.",
                                  "commit": "", "cites": ["ev-0001"]}),
        _act("abstain", reason="nothing conclusive"),
    ], narrative="The cause is cosmic rays [ev-9999].")
    r = investigate(report["alert"], runtime_root=rt.root, label="model-adversarial")
    assert r["verdict"] == report["verdict"]
    assert _accepted(r) == _accepted(report)
    assert [c["confidence"] for c in r["root_causes"] if c["category"] == "retry_replay_bug"] == \
           [c["confidence"] for c in report["root_causes"] if c["category"] == "retry_replay_bug"]
    model_rej = [h for h in r["rejected_hypotheses"] if h["source"] == "model"]
    assert len(model_rej) == 2
    assert r["narrative"] is None, "a narrative citing missing evidence must be dropped"
    assert r["model_assessment"] == "abstain"


def test_t3_2_invalid_model_output_is_recorded_not_trusted(baseline, monkeypatch):
    rt, report = baseline
    monkeypatch.setenv("CHRONICLE_LLM_BASE_URL", "http://stand-in.invalid/v1")
    monkeypatch.setenv("CHRONICLE_LLM_ROUNDS", "2")
    monkeypatch.setattr(llm_mod.LLM, "step", lambda self, state: None)
    monkeypatch.setattr(llm_mod.LLM, "narrative", lambda self, ctx: None)
    r = investigate(report["alert"], runtime_root=rt.root, label="model-invalid")
    assert [t["action"] for t in r["model_trace"]] == ["invalid", "invalid"]
    assert _accepted(r) == _accepted(report) and r["verdict"] == report["verdict"]


def test_t3_4_narrative_never_changes_verdict_or_confidence(baseline, monkeypatch):
    rt, report = baseline
    _script(monkeypatch, [_act("stop")], narrative="Everything is fine and nothing was lost [ev-0002].")
    r = investigate(report["alert"], runtime_root=rt.root, label="model-narrative")
    assert r["narrative"].startswith("Everything is fine")
    assert r["summary"] != r["narrative"]
    assert r["verdict"] == "incident" and _accepted(r) == _accepted(report)


def test_structured_output_schema_is_strict():
    s = llm_mod.LLM.STEP_SCHEMA
    assert s["additionalProperties"] is False
    assert set(s["required"]) == set(s["properties"])
    assert s["properties"]["action"]["enum"] == ["probe", "propose", "request_evidence", "stop", "abstain"]


class _Resp:
    def __init__(self, body, status=200):
        self._b, self.status_code = body, status

    def json(self):
        return self._b

    def raise_for_status(self):
        pass


def _reply(content, finish="stop", reasoning=None):
    msg = {"content": content}
    if reasoning:
        msg["reasoning_content"] = reasoning
    return _Resp({"choices": [{"message": msg, "finish_reason": finish}], "usage": {"completion_tokens": 9}})


def test_step_parses_fenced_json_and_records_why_a_reply_is_invalid(monkeypatch, tmp_path):
    monkeypatch.setenv("CHRONICLE_LLM_BASE_URL", "http://stand-in.invalid/v1")
    llm = llm_mod.LLM(tmp_path / "calls.jsonl")
    monkeypatch.setattr(llm_mod.httpx, "post", lambda *a, **k: _reply('```json\n{"action": "stop", "reason": "ok"}\n```'))
    assert llm.step("state")["action"] == "stop"
    # a thinking model that spent its budget reasoning: empty content, finish_reason=length
    monkeypatch.setattr(llm_mod.httpx, "post", lambda *a, **k: _reply(None, "length", "thinking " * 50))
    assert llm.step("state") is None
    assert llm.last["why_invalid"] == "no reply" and llm.last["finish_reason"] == "length"
    assert llm.last["reasoning_chars"] > 0


def test_thinking_off_is_sent_and_dropped_if_the_endpoint_rejects_it(monkeypatch, tmp_path):
    monkeypatch.setenv("CHRONICLE_LLM_BASE_URL", "http://stand-in.invalid/v1")
    seen = []

    def post(url, json=None, **kw):
        seen.append("chat_template_kwargs" in json)
        if "chat_template_kwargs" in json:
            return _Resp({"error": "unknown field"}, 400)
        return _reply('{"action": "stop", "reason": "ok"}')

    monkeypatch.setattr(llm_mod.httpx, "post", post)
    llm = llm_mod.LLM(tmp_path / "calls.jsonl")
    assert llm.step("state")["action"] == "stop"
    assert seen[0] is True and seen[-1] is False and llm.thinking_off is False

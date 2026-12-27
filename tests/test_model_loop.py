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
    monkeypatch.setattr(llm, "_request", lambda *a, **k: _reply('```json\n{"action": "stop", "reason": "ok"}\n```'))
    assert llm.step("state")["action"] == "stop"
    # a thinking model that spent its budget reasoning: empty content, finish_reason=length
    monkeypatch.setattr(llm, "_request", lambda *a, **k: _reply(None, "length", "thinking " * 50))
    assert llm.step("state") is None
    assert llm.last["why_invalid"] == "no reply" and llm.last["finish_reason"] == "length"
    assert llm.last["reasoning_chars"] > 0


def test_thinking_off_is_sent_and_dropped_if_the_endpoint_rejects_it(monkeypatch, tmp_path):
    monkeypatch.setenv("CHRONICLE_LLM_BASE_URL", "http://stand-in.invalid/v1")
    seen = []

    def post(payload, seconds):
        seen.append("chat_template_kwargs" in payload)
        if "chat_template_kwargs" in payload:
            return _Resp({"error": "unknown field"}, 400)
        return _reply('{"action": "stop", "reason": "ok"}')

    llm = llm_mod.LLM(tmp_path / "calls.jsonl")
    monkeypatch.setattr(llm, "_request", post)
    assert llm.step("state")["action"] == "stop"
    assert seen[0] is True and seen[-1] is False and llm.thinking_off is False

def test_every_compatibility_attempt_is_accounted(monkeypatch, tmp_path):
    monkeypatch.setenv("CHRONICLE_LLM_BASE_URL", "http://stand-in.invalid/v1")
    llm = llm_mod.LLM(tmp_path / "calls.jsonl")
    replies = [_Resp({"error":"unsupported format", "usage":{"prompt_tokens":3,"completion_tokens":0}},400),
               _Resp({"choices":[{"message":{"content":'{"action":"stop"}'},"finish_reason":"stop"}],
                      "usage":{"prompt_tokens":10,"completion_tokens":2}})]
    monkeypatch.setattr(llm, "_request", lambda *a: replies.pop(0))
    assert llm.step("synthetic state")["action"] == "stop"
    assert llm.calls == 2 and llm.transport_calls == 2 and llm.logical_calls == 1
    assert llm.tokens == {"prompt":13,"completion":2}
    rows = [json.loads(x) for x in llm.log_path.read_text().splitlines()]
    assert [r["status"] for r in rows] == [400,200]
    assert all(r["usage_complete"] for r in rows)
    assert all("request_sha256" in r for r in rows)
    started = [json.loads(x) for x in llm.log_path.with_suffix(".attempts_started.jsonl").read_text().splitlines()]
    assert [(r["run_id"],r["attempt"],r["request_sha256"]) for r in started] == [
        (r["run_id"],r["attempt"],r["request_sha256"]) for r in rows]

def test_whole_model_budget_prevents_fallback(monkeypatch, tmp_path):
    from types import SimpleNamespace
    monkeypatch.setenv("CHRONICLE_LLM_BASE_URL", "http://stand-in.invalid/v1")
    # The journal fsync must remain inside the wall-clock budget. Use a
    # controlled monotonic clock so a slow disk cannot expire the test's
    # budget before the deliberately simulated first transport attempt.
    clock = [100.0]
    monkeypatch.setattr(llm_mod, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    llm = llm_mod.LLM(tmp_path / "calls.jsonl")
    llm.deadline = 101.0
    seen = []
    def expired(*args):
        seen.append(args)
        clock[0] = 102.0
        return _Resp({"error":"unsupported"},400)
    monkeypatch.setattr(llm, "_request", expired)
    assert llm.step("synthetic state") is None
    assert len(seen) == 1 and llm.calls == 1 and llm.transport_calls == 1
    assert llm.usage_missing_attempts == 1
    rows = [json.loads(x) for x in llm.log_path.read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["transport_started"] is True and rows[0]["status"] == 400


def test_whole_model_budget_expired_by_journal_prevents_transport(monkeypatch, tmp_path):
    from types import SimpleNamespace
    monkeypatch.setenv("CHRONICLE_LLM_BASE_URL", "http://stand-in.invalid/v1")
    clock = [100.0]
    monkeypatch.setattr(llm_mod, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    llm = llm_mod.LLM(tmp_path / "calls.jsonl")
    llm.deadline = 101.0
    original = llm._start_attempt
    def expire_while_journaling(*args):
        original(*args)
        clock[0] = 102.0
    monkeypatch.setattr(llm, "_start_attempt", expire_while_journaling)
    def forbidden(*args):
        raise AssertionError("transport must not start after the budget expires")
    monkeypatch.setattr(llm, "_request", forbidden)
    assert llm.step("synthetic state") is None
    assert llm.calls == 1 and llm.transport_calls == 0 and llm.usage_missing_attempts == 0
    rows = [json.loads(x) for x in llm.log_path.read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["transport_started"] is False and rows[0]["status"] is None


def test_async_transport_deadline_without_network(monkeypatch, tmp_path):
    import asyncio
    import httpx
    import time
    monkeypatch.setenv("CHRONICLE_LLM_BASE_URL", "http://stand-in.invalid/v1")
    monkeypatch.setenv("CHRONICLE_LLM_BUDGET_S", "0.1")
    RealClient = httpx.AsyncClient
    async def slow(request):
        await asyncio.sleep(2)
        raise AssertionError("the absolute deadline should cancel")
    monkeypatch.setattr(llm_mod.httpx,"AsyncClient",
                        lambda **kw:RealClient(transport=httpx.MockTransport(slow),**kw))
    llm = llm_mod.LLM(tmp_path / "calls.jsonl")
    t = time.monotonic()
    assert llm.step("state") is None
    assert time.monotonic()-t < 1
    assert llm.calls == 1 and llm.usage_missing_attempts == 1

"""Pluggable model access (OpenAI-compatible: llama.cpp server, vLLM, or any compatible endpoint).

Set CHRONICLE_LLM_BASE_URL (e.g. http://localhost:8080/v1), CHRONICLE_LLM_MODEL and optionally
CHRONICLE_LLM_API_KEY. Without them CHRONICLE runs its deterministic planner, so the whole pipeline still
works end to end.

The model is advisory only. It can (1) ask for extra allowlisted tool calls, (2) propose extra
hypotheses that must cite evidence ids already in the store, and (3) write the narrative summary,
whose citations are validated. It never decides a verdict or a confidence score. Every call is
logged to runtime/llm_calls.jsonl with token counts for the AI usage declaration.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import math
import json
import os
import re
import time
import uuid
from pathlib import Path

import httpx

from .masking import mask_text
from .tools import TOOLS

SYSTEM = ("You are CHRONICLE's planning model. You investigate data-platform incidents using only read-only tools. "
          "You never invent evidence: every claim must cite evidence ids like ev-0007 that appear in the input. "
          "Answer with JSON only when JSON is requested.")


class LLM:
    def __init__(self, log_path: Path):
        self.base = os.environ.get("CHRONICLE_LLM_BASE_URL", "").rstrip("/")
        self.model = os.environ.get("CHRONICLE_LLM_MODEL", "local-model")
        self.key = os.environ.get("CHRONICLE_LLM_API_KEY", "not-needed")
        self.enabled = bool(self.base)
        self.log_path = log_path
        self.run_id = uuid.uuid4().hex
        self.calls = 0  # journaled attempt reservations, including compatibility fallbacks
        self.transport_calls = 0
        self.logical_calls = 0
        self.usage_missing_attempts = 0
        self.deadline: float | None = None
        self.tokens = {"prompt": 0, "completion": 0}
        self.format_used = "none"
        self.last: dict = {}
        self.thinking_off: bool | None = None

    @property
    def name(self) -> str:
        return f"llm:{self.model}" if self.enabled else "deterministic"

    @staticmethod
    def _bounded_seconds(name: str, default: float, maximum: float) -> float:
        try:
            n = float(os.environ.get(name, str(default)))
            return min(maximum, max(0.1, n)) if math.isfinite(n) else default
        except ValueError:
            return default

    def _request(self, payload: dict, seconds: float):
        async def request():
            # The asyncio deadline bounds connect, response headers and body
            # collectively; HTTPX per-I/O timeouts alone do not do this.
            async with asyncio.timeout(seconds):
                async with httpx.AsyncClient(timeout=seconds, follow_redirects=False, trust_env=False) as client:
                    async with client.stream("POST", f"{self.base}/chat/completions",
                                             headers={"Authorization": f"Bearer {self.key}"},
                                             json=payload) as r:
                        raw = bytearray()
                        async for chunk in r.aiter_bytes(chunk_size=65536):
                            if len(raw) + len(chunk) > 2_000_000:
                                raise ValueError("model response exceeds limit")
                            raw.extend(chunk)
                        return httpx.Response(r.status_code, content=bytes(raw), request=r.request)
        return asyncio.run(request())

    def _start_attempt(self, purpose, payload):
        # Write a pre-send marker separately. A process crash may leave an
        # unresolved attempt; it is reported as unknown, not silently zero.
        journal = self.log_path.with_suffix(".attempts_started.jsonl")
        record = {"run_id":self.run_id,"attempt":self.calls,"purpose":purpose,
                  "model":self.model,"ts":dt.datetime.now(dt.timezone.utc).isoformat(),
                  "request_sha256":hashlib.sha256(json.dumps(payload,sort_keys=True,
                     ensure_ascii=False).encode()).hexdigest()}
        with journal.open("a") as f:
            f.write(json.dumps(record) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def _record_attempt(self, purpose, started, payload, status, usage, error, transport_started):
        known = {k: usage[k] for k in ("prompt_tokens", "completion_tokens", "total_tokens")
                 if isinstance(usage, dict) and type(usage.get(k)) is int and usage[k] >= 0}
        self.tokens["prompt"] += known.get("prompt_tokens", 0)
        self.tokens["completion"] += known.get("completion_tokens", 0)
        complete = "prompt_tokens" in known and "completion_tokens" in known
        self.usage_missing_attempts += transport_started and not complete
        record = {"ts": dt.datetime.now(dt.timezone.utc).isoformat(), "purpose": purpose,
                  "model": self.model, "latency_s": round(time.monotonic()-started, 2),
                  "run_id": self.run_id, "attempt": self.calls, "logical_call": self.logical_calls,
                  "status": status, "usage_complete": complete, "transport_started": transport_started, **known,
                  "request_sha256": hashlib.sha256(json.dumps(payload, sort_keys=True,
                      ensure_ascii=False).encode()).hexdigest(),
                  "format": (payload.get("response_format") or {}).get("type", "none"),
                  "thinking_off": "chat_template_kwargs" in payload,
                  "max_tokens": payload["max_tokens"], "temperature": payload["temperature"]}
        if error:
            record["error"] = error
        with self.log_path.open("a") as f:
            f.write(json.dumps(record) + "\n")

    def chat(self, prompt: str, purpose: str, max_tokens: int = 800, schema: dict | None = None) -> str | None:
        if not self.enabled:
            return None
        if self.deadline is None:
            self.deadline = time.monotonic() + self._bounded_seconds("CHRONICLE_LLM_BUDGET_S", 120, 180)
        self.logical_calls += 1
        prompt = mask_text(prompt)
        if len(prompt) > 120_000:
            self.last = {"error": "model prompt exceeds limit"}
            return None
        body = {"model": self.model, "temperature": 0, "max_tokens": min(max_tokens, 6000),
                "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]}
        formats = [None]
        if schema:
            formats = [{"type": "json_schema", "json_schema": {"name": purpose, "strict": True, "schema": schema}},
                       {"type": "json_object"}, None]
        bodies = [body]
        if os.environ.get("CHRONICLE_LLM_THINKING") != "1":
            bodies.insert(0, dict(body, chat_template_kwargs={"enable_thinking": False}))
        timeout = self._bounded_seconds("CHRONICLE_LLM_TIMEOUT", 60, 60)
        for b in bodies:
            for fmt in formats:
                remaining = self.deadline - time.monotonic()
                if remaining <= 0 or self.calls >= 24:
                    self.last = {"error": "model budget exhausted"}
                    return None
                payload = dict(b, response_format=fmt) if fmt else b
                self.calls += 1
                try:
                    self._start_attempt(purpose, payload)
                except OSError:
                    self.calls -= 1
                    self.last = {"error": "model attempt journal unavailable"}
                    return None
                started = time.monotonic()
                status, usage, error, data = None, {}, None, None
                transport_started = False
                try:
                    remaining = self.deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("budget reached before transport")
                    transport_started = True
                    self.transport_calls += 1
                    r = self._request(payload, min(timeout, remaining))
                    status = r.status_code
                    data = r.json()
                    if isinstance(data, dict) and isinstance(data.get("usage"), dict):
                        usage = data["usage"]
                    if status != 200:
                        error = f"HTTP {status}"
                    elif not isinstance(data, dict):
                        error = "malformed model response"
                except Exception as exc:
                    error = self._describe_error(exc)
                self._record_attempt(purpose, started, payload, status, usage, error, transport_started)
                # Compatibility fallback only on a rejected 400; every attempt
                # shares the overall deadline and is independently logged.
                if status == 400:
                    continue
                if error:
                    self.last = {"error": error[:200]}
                    return None
                try:
                    choice = data["choices"][0]
                    msg = choice.get("message") or {}
                    text = msg.get("content")
                    reasoning = msg.get("reasoning_content") or msg.get("reasoning") or ""
                    self.last = {"finish_reason": choice.get("finish_reason"), "content_chars": len(text or ""),
                                 "reasoning_chars": len(reasoning), "completion_tokens": usage.get("completion_tokens"),
                                 "sample": mask_text((text or "")[:240])}
                    self.format_used = (fmt or {}).get("type", "none")
                    self.thinking_off = "chat_template_kwargs" in b
                    return text
                except (KeyError, TypeError, ValueError, IndexError, AttributeError):
                    self.last = {"error": "malformed model response"}
                    return None
        self.last = {"error": "model rejected all supported request formats"}
        return None

    @staticmethod
    def _describe_error(exc: Exception) -> str:
        """Error class and HTTP status, with any URL removed (the endpoint address is a secret)."""
        status = getattr(getattr(exc, "response", None), "status_code", None)
        msg = re.sub(r"https?://\S+", "<endpoint>", str(exc))
        msg = re.sub(r"(?i)bearer\s+\S+", "bearer <redacted>", msg)
        return f"{type(exc).__name__}" + (f" HTTP {status}" if status else "") + (f": {msg[:120]}" if msg else "")

    @staticmethod
    def _json(text: str | None):
        """Parse the first JSON value in the reply, ignoring code fences and any text around it."""
        if not text:
            return None
        text = re.sub(r"(?s)<think>.*?</think>", "", text)
        dec = json.JSONDecoder()
        for i, ch in enumerate(text):
            if ch in "[{":
                try:
                    return dec.raw_decode(text[i:])[0]
                except json.JSONDecodeError:
                    continue
        return None

    STEP_SCHEMA = {
        "type": "object", "additionalProperties": False,
        "required": ["action", "reason", "tool", "args_json", "hypothesis", "expect_if_true", "evidence_request",
                     "proposal"],
        "properties": {
            "action": {"type": "string", "enum": ["probe", "propose", "request_evidence", "stop", "abstain"]},
            "reason": {"type": "string"},
            "tool": {"type": "string"},
            "args_json": {"type": "string"},
            "hypothesis": {"type": "string"},
            "expect_if_true": {"type": "string"},
            "evidence_request": {"type": "string"},
            "proposal": {"type": "object", "additionalProperties": False,
                         "required": ["category", "statement", "commit", "cites"],
                         "properties": {"category": {"type": "string"}, "statement": {"type": "string"},
                                        "commit": {"type": "string"}, "cites": {"type": "array", "items": {"type": "string"}}}},
        },
    }

    def step(self, state: str) -> dict | None:
        """One round of the adaptive investigation. Returns a validated action, or None."""
        prompt = (f"{state}\n\nChoose ONE next action as JSON matching the schema.\n"
                  "- probe: run one allowed tool (tool + args_json) whose result would separate two hypotheses; "
                  "say which hypothesis it tests and what you expect if it is true. Don't repeat a call already made.\n"
                  "- propose: a new hypothesis (category, statement, commit sha if a change is suspected, cites = "
                  "evidence ids that support it). It is only accepted if CHRONICLE's own checks and replay confirm it.\n"
                  "- request_evidence: name evidence that is missing and would settle the question.\n"
                  "- stop: the evidence already separates the hypotheses.\n"
                  "- abstain: the evidence can't support any cause.\n"
                  "Unused fields: empty strings / empty proposal fields.")
        text = self.chat(prompt, "adaptive_step", max_tokens=1500, schema=self.STEP_SCHEMA)
        if self.last.get("finish_reason") == "length" and self._json(text) is None:
            # the reply was cut off (a reasoning model can spend the budget thinking); one larger budget
            # "/no_think" asks Qwen-style models to skip long reasoning; other models read it as plain text
            text = self.chat(prompt + "\n\nKeep any reasoning short and reply with the JSON object only. /no_think",
                             "adaptive_step_retry", max_tokens=6000, schema=self.STEP_SCHEMA)
        out = self._json(text)
        if not isinstance(out, dict) or out.get("action") not in ("probe", "propose", "request_evidence", "stop", "abstain"):
            self.last["why_invalid"] = ("no reply" if not self.last.get("content_chars") else
                                        "not JSON" if out is None else
                                        f"action {out.get('action')!r} not allowed" if isinstance(out, dict) else
                                        "not an object")
            return None
        # Some OpenAI-compatible servers fall back to JSON-object or plain
        # text mode, so a valid action name alone does not establish the
        # rest of the schema. Reject malformed optional fields locally.
        for key in ("reason", "tool", "args_json", "hypothesis", "expect_if_true", "evidence_request"):
            if key in out and not isinstance(out[key], str):
                self.last["why_invalid"] = f"invalid action field: {key}"
                return None
        if "proposal" in out:
            prop = out["proposal"]
            if (not isinstance(prop, dict)
                    or any(k in prop and not isinstance(prop[k], str) for k in ("category", "statement", "commit"))
                    or ("cites" in prop and (not isinstance(prop["cites"], list)
                        or not all(isinstance(c, str) for c in prop["cites"])))):
                self.last["why_invalid"] = "invalid proposal fields"
                return None
        return out

    def plan_tools(self, context: str, already: list[str]) -> list[dict]:
        tools = "\n".join(f"- {k}: {v}" for k, v in TOOLS.items())
        prompt = (f"Incident context:\n{context}\n\nTools already called: {already}\n\nAvailable tools:\n{tools}\n\n"
                  "Which extra tool calls (at most 4) would best test the competing explanations? "
                  'Reply with a JSON list like [{"tool": "logs", "args": {"run_id": "..."}}].')
        plan = self._json(self.chat(prompt, "plan_tools"))
        if not isinstance(plan, list):
            return []
        return [p for p in plan[:4] if isinstance(p, dict) and p.get("tool") in TOOLS and isinstance(p.get("args", {}), dict)]

    def propose_hypotheses(self, context: str) -> list[dict]:
        prompt = (f"Incident context and evidence:\n{context}\n\nPropose up to 2 root-cause hypotheses the evidence "
                  "supports that are not already listed. Use categories from: retry_replay_bug, tz_partition, "
                  "unknown_pin_dropped, permission_revoked, transient_network, source_under_delivery, code_change, other. "
                  'Reply with JSON: [{"category": "...", "statement": "...", "cites": ["ev-0001"]}].')
        out = self._json(self.chat(prompt, "propose_hypotheses"))
        return [h for h in out if isinstance(h, dict) and h.get("statement")] if isinstance(out, list) else []

    def narrative(self, context: str) -> str | None:
        prompt = (f"Write a 3-4 sentence incident summary for an on-call engineer from this verified result. "
                  f"Cite evidence ids in square brackets, e.g. [ev-0004]. Do not add facts.\n\n{context}")
        return self.chat(prompt, "narrative", max_tokens=400)

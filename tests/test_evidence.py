"""Evidence store: sequential ids, tamper-evident hashes, citation validation, and the hero report
citing only evidence that exists."""
from __future__ import annotations

import json
import re

from investigator.evidence import EvidenceStore


def _store(tmp_path=None) -> EvidenceStore:
    s = EvidenceStore(tmp_path / "ev.jsonl" if tmp_path else None)
    s.record("sql", {"query": "select 1"}, "select 1", [{"x": 1}], "1 row")
    s.record("runs", {"batch_date": "2026-12-20"}, "select ...", [{"retries": 2}], "2 retries")
    s.record("logs", {"run_id": "run-20261220-0030"}, "select ...", {"lines": []}, "no lines")
    return s


def test_ids_sequential():
    s = _store()
    assert list(s.items) == ["ev-0001", "ev-0002", "ev-0003"]
    assert s.record("holidays", {}, "q", [], "none").id == "ev-0004"


def test_hashes_verify():
    s = _store()
    assert all(s.verify(i) for i in s.items)
    assert all(len(e.sha256) == 64 for e in s.items.values())
    assert not s.verify("ev-9999")


def test_tampering_detected():
    s = _store()
    s.get("ev-0002").result = [{"retries": 0}]
    assert not s.verify("ev-0002")
    assert s.verify("ev-0001")
    s.get("ev-0003").query = "select 'forged'"
    assert not s.verify("ev-0003")


def test_validate_citations_splits():
    s = _store()
    s.get("ev-0003").result = {"lines": ["forged"]}
    ok, bad = s.validate_citations(["ev-0001", "ev-0042", "ev-0002", "ev-0003", "not-an-id"])
    assert ok == ["ev-0001", "ev-0002"]
    assert bad == ["ev-0042", "ev-0003", "not-an-id"]


def test_results_masked_on_record():
    s = EvidenceStore()
    ev = s.record("sql", {}, "select '9876543210'", [{"mobile": "+91 9876543210"}], "mobile 9876543210")
    assert re.fullmatch(r"\[MASKED#[a-p]{32}\]", ev.result[0]["mobile"])  # key-based masking
    assert "9876543210" not in ev.summary and "9876543210" not in ev.query
    assert s.verify(ev.id)


def test_public_view_and_log(tmp_path):
    s = _store(tmp_path)
    pub = s.public()
    assert [p["id"] for p in pub] == list(s.items)
    # the public view carries every field (result and prev too) so a report can be verified offline
    assert all(set(p) == {"id", "tool", "args", "query", "ts", "sha256", "summary", "result", "prev"} for p in pub)
    assert [p["result"] for p in pub] == [e.result for e in s.items.values()]
    assert pub[0]["prev"] == "0" * 64
    assert all(pub[i]["prev"] == pub[i - 1]["sha256"] for i in range(1, len(pub)))
    lines = [json.loads(l) for l in (tmp_path / "ev.jsonl").read_text().splitlines()]
    assert [l["id"] for l in lines] == list(s.items)
    assert [l["sha256"] for l in lines] == [e.sha256 for e in s.items.values()]
    assert [l["prev"] for l in lines] == [e.prev for e in s.items.values()]


def test_hash_covers_summary_ts_and_chain():
    import hashlib
    s = _store()
    s.get("ev-0002").summary = "0 retries"
    assert not s.verify("ev-0002")
    s = _store()
    s.get("ev-0001").ts = "2000-01-01T00:00:00.000+00:00"
    assert not s.verify("ev-0001")
    # a forged record whose own hash is recomputed still breaks the next record's link
    from investigator.evidence import record_sha256
    s = _store()
    ev = s.get("ev-0002")
    ev.result = [{"retries": 0}]
    ev.sha256 = record_sha256(ev)
    assert not s.verify("ev-0002") and not s.verify("ev-0003")
    assert s.validate_citations(["ev-0002"]) == ([], ["ev-0002"])
    # the old, chain-less hash (tool/args/query/result only) is no longer accepted
    old = hashlib.sha256(json.dumps({"tool": ev.tool, "args": ev.args, "query": ev.query, "result": ev.result},
                                    sort_keys=True, default=str).encode()).hexdigest()
    assert old != record_sha256(ev)


def test_chain_links():
    s = _store()
    evs = list(s.items.values())
    assert evs[0].prev == "0" * 64
    assert all(evs[i].prev == evs[i - 1].sha256 for i in range(1, len(evs)))
    assert s.head() == evs[-1].sha256
    assert EvidenceStore().head() == "0" * 64


def _critic_ids(critic: list) -> list[str]:
    return [c["evidence"] for c in critic or [] if c.get("evidence")]


def test_hero_citations_exist(hero_env):
    _, _, report = hero_env
    known = {e["id"] for e in report["evidence"]}
    assert known
    missing = []
    for rc in report["root_causes"]:
        for ev in rc["supporting"] + rc["contradicting"] + _critic_ids(rc["critic"]):
            if ev not in known:
                missing.append((rc["id"], ev))
        for key in ("sql_evidence", "sample_evidence"):
            ev = rc["proof"].get(key)
            if ev and ev not in known:
                missing.append((rc["id"], key, ev))
    for rh in report["rejected_hypotheses"]:
        for ev in _critic_ids(rh["critic"]):
            if ev not in known:
                missing.append((rh["id"], ev))
    for f in report["findings"]:
        for ev in f["evidence"]:
            if ev not in known:
                missing.append((f["boundary"], ev))
    assert not missing, missing


def test_hero_summary_citations_exist(hero_env):
    import re
    _, _, report = hero_env
    known = {e["id"] for e in report["evidence"]}
    cited = re.findall(r"ev-\d{4}", report["summary"])
    assert cited, "summary cites no evidence"
    assert set(cited) <= known


def test_hero_evidence_ids_sequential_and_unique(hero_env):
    _, _, report = hero_env
    ids = [e["id"] for e in report["evidence"]]
    assert ids == [f"ev-{i:04d}" for i in range(1, len(ids) + 1)]
    assert report["stats"]["evidence_records"] == len(ids)

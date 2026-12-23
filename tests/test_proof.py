"""Acceptance tests T2.1-T2.4: causal proof on identical inputs, exact defect plus healthy control,
retrieved code executed only inside a verified OS sandbox (otherwise discrepancy-only)."""
from __future__ import annotations

import hashlib
import json

import pytest

from investigator import replay
from investigator.graph import investigate
from investigator.proof import _defect, judge_outcome
from chronicle_platform.runtime import Runtime
from chronicle_platform.scenarios import run_scenario

SANDBOX, WHY = replay.os_sandbox()
needs_sandbox = pytest.mark.skipif(not SANDBOX, reason=f"no OS sandbox here: {WHY}")


def _bundle(rt, report):
    p = report["root_causes"][0]["proof"]
    return p, json.loads((rt.root / p["bundle_path"]).read_text())


def test_t2_1_bundle_is_self_contained_and_hashed(hero_env):
    rt, _, report = hero_env
    proof, bundle = _bundle(rt, report)
    spec = bundle["spec"]
    assert spec["faulty_version"] != spec["control_version"]
    assert spec["observed_defect"]["lost"] and spec["observed_defect"]["duplicated"]
    assert proof["inputs_sha256"] == bundle["replay"]["inputs_sha256"]
    # every artifact hash in the report matches the file on disk, and is in the evidence chain
    for rel, digest in proof["artifacts"].items():
        assert hashlib.sha256((rt.root / rel).read_bytes()).hexdigest() == digest
    ev = {e["id"]: e for e in report["evidence"]}
    assert ev[proof["artifact_evidence"]]["result"] == proof["artifacts"]


@needs_sandbox
def test_t2_1_replay_reruns_identically_from_the_bundle(hero_env):
    rt, _, report = hero_env
    _, bundle = _bundle(rt, report)
    test_file = (rt.root / report["root_causes"][0]["proof"]["test_path"]).read_text()
    ns: dict = {}
    exec(compile(test_file.split("def _run(")[0], "proof", "exec"), ns)  # constants only, no retrieved code runs here
    again = replay.python_replay(ns["FAULTY_SOURCE"], ns["PREVIOUS_SOURCE"], ns["SAMPLE_IDS"], ns["CHUNK_SIZE"],
                                 ns["MAX_RETRIES"], ns["FAIL_AT"])
    assert again["inputs_sha256"] == bundle["replay"]["inputs_sha256"]
    outcome = {k: _defect(ns["SAMPLE_IDS"], again[k]["written"]) for k in ("faulty", "control")}
    assert outcome == bundle["outcome"]


@needs_sandbox
def test_t2_2_exact_defect_and_healthy_control(hero_env):
    rt, _, report = hero_env
    proof, bundle = _bundle(rt, report)
    assert proof["kind"] == "causal_replay" and proof["reproduced"]
    assert bundle["outcome"]["faulty"] == bundle["spec"]["observed_defect"]  # same ids, not just counts
    assert bundle["outcome"]["control"] == replay.CLEAN
    assert bundle["replay"]["mode"] == "identical_inputs"
    assert proof["expected_defect"] == {"lost": 300, "duplicated": 300, "partial": 0, "extra": 0}


def _sources(rt, report):
    test_file = (rt.root / report["root_causes"][0]["proof"]["test_path"]).read_text()
    ns: dict = {}
    exec(compile(test_file.split("def _run(")[0], "proof", "exec"), ns)
    return ns


@needs_sandbox
def test_t2_3_swapped_versions_do_not_reproduce(hero_env):
    rt, _, report = hero_env
    _, bundle = _bundle(rt, report)
    ns = _sources(rt, report)
    rep = replay.python_replay(ns["PREVIOUS_SOURCE"], ns["FAULTY_SOURCE"], ns["SAMPLE_IDS"], ns["CHUNK_SIZE"],
                               ns["MAX_RETRIES"], ns["FAIL_AT"])
    outcome = {k: _defect(ns["SAMPLE_IDS"], rep[k]["written"]) for k in ("faulty", "control")}
    assert judge_outcome(rep, outcome, bundle["spec"]["observed_defect"]), "swapped versions must not count"


@needs_sandbox
def test_t2_3_a_crash_is_not_a_reproduction(hero_env):
    rt, _, report = hero_env
    _, bundle = _bundle(rt, report)
    ns = _sources(rt, report)
    broken = ns["FAULTY_SOURCE"].replace("    offset, last_committed = 0, None", "    raise RuntimeError('boom')")
    assert broken != ns["FAULTY_SOURCE"]
    rep = replay.python_replay(broken, ns["PREVIOUS_SOURCE"], ns["SAMPLE_IDS"], ns["CHUNK_SIZE"], ns["MAX_RETRIES"], ns["FAIL_AT"])
    outcome = {k: (_defect(ns["SAMPLE_IDS"], rep[k]["written"]) if rep[k]["error"] is None else {"error": rep[k]["error"]})
               for k in ("faulty", "control")}
    reasons = judge_outcome(rep, outcome, bundle["spec"]["observed_defect"])
    assert reasons and "RuntimeError" in reasons[0]


def test_t2_3_comment_only_commit_is_never_blamed(tmp_path_factory):
    rt = Runtime(tmp_path_factory.mktemp("decoy") / "rt")
    inc = run_scenario("no_trail_decoy", seed=1, runtime=rt)
    r = json.loads((rt.root / "reports" / f"{inc}.json").read_text())
    truth = json.loads((rt.root / "ground_truth.json").read_text())
    decoy = next(f["commit"] for f in truth["faults"] if f["fault"] == "decoy_comment")
    assert r["verdict"] == "insufficient_evidence"
    assert not any(c.get("commit") == decoy and c.get("establishes_cause", True) for c in r["root_causes"])
    rej = [h for h in r["rejected_hypotheses"] if "changes no behaviour" in h["reason"]]
    assert rej, "the comment-only commit should be considered and explicitly rejected"


@needs_sandbox
def test_t2_4_sandbox_blocks_filesystem_and_network():
    src = ("import socket\nclass TransientWriteError(Exception): pass\n"
           "def write_in_chunks(events, writer, chunk_size, max_retries, log):\n"
           "    s = socket.socket(); s.settimeout(1); s.connect(('1.1.1.1', 443))\n")
    files = ("class TransientWriteError(Exception): pass\n"
             "def write_in_chunks(events, writer, chunk_size, max_retries, log):\n"
             "    open('/home/user/.bashrc').read()\n")
    rep = replay.python_replay(src, files, ["a"], 1, 1, 99)
    assert rep["executed"] and all(rep["isolation"].values())
    assert {"home_empty", "mnt_empty", "network_blocked", "own_pid_namespace", "no_writable_path"} <= set(rep["isolation"])
    assert rep["faulty"]["error"].startswith("OSError") or "unreachable" in rep["faulty"]["error"]
    assert rep["control"]["error"].startswith("FileNotFoundError")


def test_t2_4_without_a_sandbox_retrieved_code_is_never_run(hero_env, monkeypatch):
    rt, _, report = hero_env
    monkeypatch.setenv("CHRONICLE_DISABLE_SANDBOX", "1")
    replay.os_sandbox.cache_clear()
    try:
        r2 = investigate(report["alert"], runtime_root=rt.root, label="nosandbox")
    finally:
        monkeypatch.delenv("CHRONICLE_DISABLE_SANDBOX")
        replay.os_sandbox.cache_clear()
    cause = next(c for c in r2["root_causes"] if c["category"] == "retry_replay_bug")
    assert cause["proof"]["kind"] == "discrepancy_only"
    assert cause["proof"]["reproduced"] is False
    assert cause["proof"]["faulty_result"] == "not executed"
    assert cause["confidence"] <= 0.75
    assert any("not executed" in lim for lim in cause["limitations"])


def test_signature_counts_every_multiplicity():
    sig = replay.signature
    assert sig(["a", "b"], ["a", "x", "x"]) != sig(["a", "b"], ["a", "x"])  # extra copies count
    assert sig(["a", "a", "b"], ["a", "b"])["partial"] == {"a": 1}            # partially missing
    assert sig(["a"], ["a", "a", "a"])["duplicated"] == {"a": 2}
    assert sig(["a"], ["a"]) == replay.CLEAN


def test_observed_defect_covers_retained_rows(hero_env):
    rt, _, report = hero_env
    _, bundle = _bundle(rt, report)
    obs = bundle["spec"]["observed_defect"]
    assert set(obs) == {"lost", "partial", "duplicated", "extra"}
    assert len(obs["lost"]) == 300 and len(obs["duplicated"]) == 300 and set(obs["duplicated"].values()) == {1}


def test_row_dependent_sql_is_detected():
    from investigator.proof import _set_dependent
    assert _set_dependent("select * from t qualify row_number() over (partition by a order by b) = 1")
    assert _set_dependent("select distinct event_id from t")
    assert _set_dependent("select a, count(*) from t group by a")
    assert not _set_dependent("select * from t where a = 1 -- group by in a comment")

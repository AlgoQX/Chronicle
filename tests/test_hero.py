"""The hero incident end to end: equal counts at ingest, 300 lost + 300 duplicated, traced to the
retry refactor, with a proof test that fails on the faulty code and passes on the previous one."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
import sys


def test_verdict_is_incident(hero_env):
    _, incident_id, report = hero_env
    assert incident_id == "INC-20261220-hero"
    assert report["verdict"] == "incident"


def test_first_finding_is_ingest(hero_env):
    _, _, report = hero_env
    f = report["findings"][0]
    assert f["stage"] == "ingest"
    assert f["boundary"].endswith("raw.ingested_events")
    assert f["missing"] == 300
    assert f["duplicated"] == 300
    assert f["first_violated"] is True
    # equal counts: the corruption is invisible to row-count checks
    assert f["upstream_rows"] == f["downstream_rows"] == 10_000


def test_top_root_cause_is_retry_replay(hero_env):
    _, _, report = hero_env
    top = report["root_causes"][0]
    assert top["category"] == "retry_replay_bug"
    assert top["stage"] == "ingest"
    from investigator.replay import os_sandbox
    if os_sandbox()[0]:
        assert top["proof"]["reproduced"] is True
        assert top["confidence"] >= 0.8
    else:  # no OS sandbox on this machine: retrieved code is never run, the proof is discrepancy-only
        assert top["proof"]["kind"] == "discrepancy_only" and top["proof"]["reproduced"] is False
        assert 0.5 <= top["confidence"] <= 0.75
    assert top["supporting"]


def test_rival_hypotheses_rejected(hero_env):
    _, _, report = hero_env
    rejected = {h["category"] for h in report["rejected_hypotheses"]}
    assert {"transient_network", "source_under_delivery"} <= rejected
    assert all(h["reason"] for h in report["rejected_hypotheses"])


def test_dashboards_green(hero_env):
    _, _, report = hero_env
    assert report["alert"]["dashboards"]["ingest_rowcount_match"] == "green"


def _run_proof(path, k, cwd):
    return subprocess.run([sys.executable, "-m", "pytest", str(path), "-q", "-p", "no:cacheprovider", "-k", k],
                          cwd=cwd, capture_output=True, text=True, timeout=180,
                          env={**os.environ, "CHRONICLE_HOME": str(Path(__file__).resolve().parents[1])})


def test_proof_test_fails_on_faulty_and_passes_on_control(hero_env, tmp_path):
    rt, _, report = hero_env
    path = rt.root / report["root_causes"][0]["proof"]["test_path"]
    assert path.is_file()
    faulty = _run_proof(path, "faulty", tmp_path)
    from investigator import replay
    if not replay.os_sandbox()[0]:
        # without an OS sandbox the exported proof never executes retrieved code: every test skips
        assert faulty.returncode == 0 and "skipped" in faulty.stdout, faulty.stdout + faulty.stderr
        assert "failed" not in faulty.stdout and "passed" not in faulty.stdout
        return
    assert faulty.returncode == 1, faulty.stdout + faulty.stderr
    assert "1 failed, 1 passed" in faulty.stdout, faulty.stdout  # contract fails; matches production
    assert "event-id contract violated" in faulty.stdout
    control = _run_proof(path, "control", tmp_path)
    assert control.returncode == 0, control.stdout + control.stderr

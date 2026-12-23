"""API tests: listing, fetching, path traversal, proof serving, and the demo-harness gate."""

from __future__ import annotations

import json
import os
import re
import sys
import time
import types

import pytest
from fastapi.testclient import TestClient

from api import app as app_module
from api.app import app

INCIDENT = "INC-20261220-hero"


def _report(incident_id: str, test_path: str) -> dict:
    return {
        "incident_id": incident_id,
        "scenario": "hero",
        "alert": {
            "name": "shipment_update_integrity",
            "dataset": "fct_shipment_events",
            "batch_date": "2026-12-20",
            "message": "Distinct shipments with updates dropped below expected",
        },
        "verdict": "incident",
        "summary": "300 events lost and 300 duplicated at ingest.",
        "findings": [
            {
                "boundary": "landing -> raw.ingested_events",
                "stage": "ingest",
                "missing": 300,
                "duplicated": 300,
                "extra": 0,
                "first_violated": True,
                "evidence": ["ev-0001"],
            }
        ],
        "root_causes": [
            {
                "id": "H1",
                "category": "retry_replay_bug",
                "stage": "ingest",
                "statement": "Retry replays the wrong chunk.",
                "confidence": 0.93,
                "supporting": ["ev-0001"],
                "contradicting": [],
                "critic": [
                    {
                        "check": "asiddha",
                        "name": "unretrieved evidence",
                        "result": "pass",
                        "detail": "all cited evidence exists",
                        "evidence": "ev-0001",
                    }
                ],
                "proof": {
                    "reproduced": True,
                    "sql": "SELECT 1",
                    "sql_result": "1",
                    "test_path": test_path,
                    "command": f"pytest {test_path}",
                    "detail": "reproduced",
                },
                "limitations": [],
            },
            {
                "id": "H9",
                "category": "evil",
                "stage": "ingest",
                "statement": "points outside proofs",
                "confidence": 0.1,
                "supporting": [],
                "contradicting": [],
                "critic": [],
                "proof": {"reproduced": False, "test_path": "reports/" + incident_id + ".json"},
                "limitations": [],
            },
            {
                "id": "H10",
                "category": "evil2",
                "stage": "ingest",
                "statement": "dot-dot escape",
                "confidence": 0.1,
                "supporting": [],
                "contradicting": [],
                "critic": [],
                "proof": {"reproduced": False, "test_path": "proofs/../../secret.txt"},
                "limitations": [],
            },
        ],
        "rejected_hypotheses": [],
        "evidence": [
            {
                "id": "ev-0001",
                "tool": "sql",
                "args": {},
                "query": "SELECT count(*) FROM raw.ingested_events",
                "ts": "2026-12-20T10:00:00+05:30",
                "sha256": "a" * 64,
                "summary": "10000 rows",
            }
        ],
        "stats": {"tool_calls": 1, "llm_calls": 0, "latency_s": 1.2, "planner": "deterministic"},
    }


@pytest.fixture()
def client(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    (runtime / "reports").mkdir(parents=True)
    proof_dir = runtime / "proofs" / INCIDENT
    proof_dir.mkdir(parents=True)
    test_path = f"proofs/{INCIDENT}/test_proof.py"
    (runtime / test_path).write_text("def test_proof():\n    assert True\n", encoding="utf-8")
    (runtime / "reports" / f"{INCIDENT}.json").write_text(
        json.dumps(_report(INCIDENT, test_path)), encoding="utf-8"
    )
    (tmp_path / "secret.txt").write_text("TOP SECRET", encoding="utf-8")
    monkeypatch.setenv("CHRONICLE_RUNTIME", str(runtime))
    return TestClient(app)


def test_list_incidents(client):
    r = client.get("/api/incidents")
    assert r.status_code == 200
    items = r.json()
    assert len(items) == 1
    item = items[0]
    assert item["incident_id"] == INCIDENT
    assert item["scenario"] == "hero"
    assert item["verdict"] == "incident"
    assert item["top_cause"] == "retry_replay_bug"
    assert item["confidence"] == pytest.approx(0.93)
    assert "T" in item["created"]


def test_list_empty_when_no_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("CHRONICLE_RUNTIME", str(tmp_path / "nothing"))
    r = TestClient(app).get("/api/incidents")
    assert r.status_code == 200
    assert r.json() == []


def test_get_incident(client):
    r = client.get(f"/api/incidents/{INCIDENT}")
    assert r.status_code == 200
    body = r.json()
    assert body["incident_id"] == INCIDENT
    assert body["findings"][0]["missing"] == 300


def test_get_missing_incident(client):
    assert client.get("/api/incidents/INC-nope").status_code == 404


@pytest.mark.parametrize(
    "bad",
    ["..%2Fx", "../x", "..%2F..%2Fsecret", "%2E%2E", "..", "a%00b", "x%20y"],
)
def test_traversal_ids_rejected(client, bad):
    r = client.get(f"/api/incidents/{bad}")
    assert r.status_code in (404, 422)
    r = client.get(f"/api/incidents/{bad}/proof")
    assert r.status_code in (404, 422)


def test_proof_served(client):
    r = client.get(f"/api/incidents/{INCIDENT}/proof")
    assert r.status_code == 200
    assert "def test_proof" in r.text
    r0 = client.get(f"/api/incidents/{INCIDENT}/proof", params={"i": 0})
    assert r0.text == r.text


def test_proof_outside_proofs_refused(client):
    # H9 points at a report file (inside runtime, outside proofs)
    r = client.get(f"/api/incidents/{INCIDENT}/proof", params={"i": 1})
    assert r.status_code == 404
    # H10 uses ../ to escape the runtime directory
    r = client.get(f"/api/incidents/{INCIDENT}/proof", params={"i": 2})
    assert r.status_code == 404
    assert "TOP SECRET" not in r.text


def test_proof_bad_index(client):
    assert client.get(f"/api/incidents/{INCIDENT}/proof", params={"i": 9}).status_code == 404
    assert client.get(f"/api/incidents/{INCIDENT}/proof", params={"i": -1}).status_code == 422


def test_index_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Chronicle" in r.text


def test_scenarios_endpoint(client):
    r = client.get("/api/scenarios")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_unknown_job(client):
    assert client.get("/api/jobs/doesnotexist").status_code == 404


def test_list_entries_carry_run(client):
    assert client.get("/api/incidents").json()[0]["run"] == "main"


def test_health_reports_demo_off_by_default(client, monkeypatch):
    monkeypatch.delenv("CHRONICLE_DEMO", raising=False)
    assert client.get("/api/health").json() == {"demo_mode": False}


# ---------------------------------------------------------------- demo harness gate

TOKEN = "s3cret-demo-token-0123456789"
JOB_RE = r"^[0-9a-f]{32}$"


@pytest.fixture()
def stub_scenarios(monkeypatch):
    """Replace chronicle_platform.scenarios with a stub that records the runtime it was handed."""
    calls: list[dict] = []
    stub = types.ModuleType("chronicle_platform.scenarios")
    stub.list_scenarios = lambda: [
        {"name": "hero", "description": "stub hero"},
        {"name": "random", "description": "stub random"},
    ]

    def run_scenario(name, seed=None, runtime=None, investigate=True, fault_list=None):
        calls.append({"name": name, "seed": seed, "root": getattr(runtime, "root", None)})
        return f"INC-stub-{len(calls)}"

    stub.run_scenario = run_scenario
    monkeypatch.setitem(sys.modules, "chronicle_platform.scenarios", stub)
    with app_module._jobs_lock:
        app_module._active_job["id"] = None
    return calls


@pytest.fixture()
def demo_env(client, monkeypatch, stub_scenarios):
    monkeypatch.setenv("CHRONICLE_DEMO", "1")
    monkeypatch.setenv("CHRONICLE_DEMO_TOKEN", TOKEN)
    monkeypatch.delenv("CHRONICLE_DEMO_ALLOW_REMOTE", raising=False)
    return client


def _auth(token: str = TOKEN) -> dict:
    return {"X-Chronicle-Token": token}


def _wait_job(client, job_id: str, timeout: float = 5.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/jobs/{job_id}", headers=_auth()).json()
        if job["status"] != "running":
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} did not finish")


def test_unauthenticated_run_is_not_reachable(client, monkeypatch, stub_scenarios):
    """Review finding: POST /api/run with no credentials used to rebuild the shared runtime."""
    monkeypatch.delenv("CHRONICLE_DEMO", raising=False)
    monkeypatch.delenv("CHRONICLE_DEMO_TOKEN", raising=False)
    r = client.post("/api/run", json={"scenario": "hero"})
    assert r.status_code == 404
    time.sleep(0.1)
    assert stub_scenarios == []


def test_demo_routes_404_when_demo_unset(client, monkeypatch, stub_scenarios):
    monkeypatch.delenv("CHRONICLE_DEMO", raising=False)
    monkeypatch.setenv("CHRONICLE_DEMO_TOKEN", TOKEN)
    assert client.post("/api/run", json={"scenario": "hero"}, headers=_auth()).status_code == 404
    assert client.get("/api/jobs/" + "a" * 32, headers=_auth()).status_code == 404
    # gate runs before body validation: a junk body still gets a plain 404
    assert client.post("/api/run", content=b"not json", headers=_auth()).status_code == 404
    assert client.get("/api/scenarios").json() == []
    assert client.get("/api/health").json() == {"demo_mode": False}
    assert stub_scenarios == []


@pytest.mark.parametrize("token", [None, "", "short-token"])
def test_demo_routes_404_when_token_unset_or_short(client, monkeypatch, stub_scenarios, token):
    monkeypatch.setenv("CHRONICLE_DEMO", "1")
    if token is None:
        monkeypatch.delenv("CHRONICLE_DEMO_TOKEN", raising=False)
    else:
        monkeypatch.setenv("CHRONICLE_DEMO_TOKEN", token)
    hdr = _auth(token or "x")
    assert client.post("/api/run", json={"scenario": "hero"}, headers=hdr).status_code == 404
    assert client.get("/api/jobs/" + "a" * 32, headers=hdr).status_code == 404
    assert client.get("/api/health").json() == {"demo_mode": False}
    assert stub_scenarios == []


@pytest.mark.parametrize("headers", [{}, {"X-Chronicle-Token": "wrong-token-wrong-token"},
                                     {"X-Chronicle-Token": TOKEN[:-1]}, {"X-Chronicle-Token": ""}])
def test_demo_routes_401_bad_token(demo_env, stub_scenarios, headers):
    assert demo_env.post("/api/run", json={"scenario": "hero"}, headers=headers).status_code == 401
    assert demo_env.get("/api/jobs/" + "a" * 32, headers=headers).status_code == 401
    assert stub_scenarios == []


def test_demo_routes_403_from_non_loopback_client(tmp_path, monkeypatch, stub_scenarios):
    monkeypatch.setenv("CHRONICLE_RUNTIME", str(tmp_path / "rt"))
    monkeypatch.setenv("CHRONICLE_DEMO", "1")
    monkeypatch.setenv("CHRONICLE_DEMO_TOKEN", TOKEN)
    monkeypatch.delenv("CHRONICLE_DEMO_ALLOW_REMOTE", raising=False)
    remote = TestClient(app, client=("203.0.113.7", 50000))
    r = remote.post("/api/run", json={"scenario": "hero"}, headers=_auth())
    assert r.status_code == 403
    assert remote.get("/api/jobs/" + "a" * 32, headers=_auth()).status_code == 403
    assert stub_scenarios == []
    # explicit opt-in lets a remote client through (token still required)
    monkeypatch.setenv("CHRONICLE_DEMO_ALLOW_REMOTE", "1")
    assert remote.post("/api/run", json={"scenario": "hero"}).status_code == 401
    r = remote.post("/api/run", json={"scenario": "hero"}, headers=_auth())
    assert r.status_code == 200
    _wait_job(remote, r.json()["job_id"])


@pytest.mark.parametrize("host,ok", [("127.0.0.1", True), ("127.0.0.53", True), ("::1", True),
                                      ("::ffff:127.0.0.1", True), ("testclient", True),
                                      ("10.0.0.5", False), ("192.168.1.2", False), ("::2", False),
                                      ("localhost.evil.com", False), ("", False), (None, False)])
def test_is_loopback_host(host, ok):
    assert app_module.is_loopback_host(host) is ok


def test_run_with_token_uses_isolated_runtime(demo_env, stub_scenarios, tmp_path):
    main_rt = (tmp_path / "runtime").resolve()
    assert demo_env.get("/api/health").json() == {"demo_mode": True}
    assert [s["name"] for s in demo_env.get("/api/scenarios").json()] == ["hero", "random"]

    r = demo_env.post("/api/run", json={"scenario": "hero", "seed": 7}, headers=_auth())
    assert r.status_code == 200, r.text
    job1 = r.json()["job_id"]
    assert re.match(JOB_RE, job1)
    done1 = _wait_job(demo_env, job1)
    assert done1["status"] == "done" and done1["incident_id"] == "INC-stub-1"
    assert done1["run"] == job1

    r = demo_env.post("/api/run", json={"scenario": "random"}, headers=_auth())
    assert r.status_code == 200, r.text
    job2 = r.json()["job_id"]
    _wait_job(demo_env, job2)

    assert job1 != job2
    roots = [c["root"].resolve() for c in stub_scenarios]
    assert roots == [main_rt / "runs" / job1, main_rt / "runs" / job2]
    assert roots[0] != roots[1]
    assert main_rt not in roots
    assert stub_scenarios[0]["seed"] == 7 and stub_scenarios[1]["seed"] is None
    # the main runtime's report survived both runs
    assert (main_rt / "reports" / f"{INCIDENT}.json").is_file()


def test_run_conflict_409(demo_env, monkeypatch):
    with app_module._jobs_lock:
        app_module._active_job["id"] = "b" * 32
    try:
        r = demo_env.post("/api/run", json={"scenario": "hero"}, headers=_auth())
        assert r.status_code == 409
    finally:
        with app_module._jobs_lock:
            app_module._active_job["id"] = None


@pytest.mark.parametrize("body", [
    {"scenario": "nope"},
    {"scenario": "../etc"},
    {"scenario": ""},
    {"scenario": 5},
    {"scenario": "hero", "seed": -1},
    {"scenario": "hero", "seed": 1_000_001},
    {"scenario": "hero", "seed": "7"},
    {"scenario": "hero", "seed": 1.5},
    {"scenario": "hero", "seed": True},
    {"scenario": "hero", "extra": 1},
])
def test_run_rejects_bad_input(demo_env, stub_scenarios, body):
    r = demo_env.post("/api/run", json=body, headers=_auth())
    assert r.status_code in (400, 422), (body, r.status_code, r.text)
    assert stub_scenarios == []


def test_job_lookup_needs_valid_id(demo_env):
    assert demo_env.get("/api/jobs/doesnotexist", headers=_auth()).status_code == 404
    assert demo_env.get("/api/jobs/" + "c" * 32, headers=_auth()).status_code == 404


# ---------------------------------------------------------------- reports from isolated runs

RUN_A = "1" * 32
RUN_B = "2" * 32


def _write_run(runtime, run_id, incident_id, test_path=None, mtime=None):
    root = runtime / "runs" / run_id
    (root / "reports").mkdir(parents=True)
    tp = test_path or f"proofs/{incident_id}/test_proof.py"
    proof_file = root / f"proofs/{incident_id}/test_proof.py"
    proof_file.parent.mkdir(parents=True)
    proof_file.write_text(f"# proof from run {run_id}\n", encoding="utf-8")
    rep = _report(incident_id, tp)
    rep["summary"] = f"from run {run_id}"
    path = root / "reports" / f"{incident_id}.json"
    path.write_text(json.dumps(rep), encoding="utf-8")
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return root


def test_reports_from_runs_listed(client, tmp_path):
    runtime = tmp_path / "runtime"
    _write_run(runtime, RUN_A, "INC-run-a")
    (runtime / "runs" / "not-a-job").mkdir()  # ignored
    items = client.get("/api/incidents").json()
    by_id = {(i["incident_id"], i["run"]) for i in items}
    assert (INCIDENT, "main") in by_id
    assert ("INC-run-a", RUN_A) in by_id
    assert len(items) == 2
    body = client.get("/api/incidents/INC-run-a").json()
    assert body["summary"] == f"from run {RUN_A}"
    r = client.get("/api/incidents/INC-run-a/proof", params={"run": RUN_A})
    assert r.status_code == 200 and f"run {RUN_A}" in r.text


def test_colliding_ids_resolved_by_run(client, tmp_path):
    runtime = tmp_path / "runtime"
    _write_run(runtime, RUN_A, INCIDENT, mtime=2_000_000_000)  # newest
    _write_run(runtime, RUN_B, INCIDENT, mtime=1_000_000_000)
    items = client.get("/api/incidents").json()
    assert sorted(i["run"] for i in items if i["incident_id"] == INCIDENT) == sorted(["main", RUN_A, RUN_B])
    assert client.get(f"/api/incidents/{INCIDENT}").json()["summary"] == f"from run {RUN_A}"
    assert client.get(f"/api/incidents/{INCIDENT}", params={"run": RUN_B}).json()["summary"] == f"from run {RUN_B}"
    main = client.get(f"/api/incidents/{INCIDENT}", params={"run": "main"}).json()
    assert main["summary"].startswith("300 events")
    assert "def test_proof" in client.get(f"/api/incidents/{INCIDENT}/proof", params={"run": "main"}).text
    assert f"run {RUN_B}" in client.get(f"/api/incidents/{INCIDENT}/proof", params={"run": RUN_B}).text
    assert client.get(f"/api/incidents/{INCIDENT}", params={"run": "3" * 32}).status_code == 404


@pytest.mark.parametrize("run", ["../x", "MAIN", "1" * 31, "g" * 32, "runs", "%2e%2e"])
def test_bad_run_param_rejected(client, run):
    r = client.get(f"/api/incidents/{INCIDENT}", params={"run": run})
    assert r.status_code in (404, 422)


def test_run_proof_confined_to_that_runs_proofs(client, tmp_path):
    runtime = tmp_path / "runtime"
    # points at the main runtime's proof: inside runtime/, but outside this run's proofs/
    _write_run(runtime, RUN_A, "INC-escape-main", test_path=f"../../proofs/{INCIDENT}/test_proof.py")
    r = client.get("/api/incidents/INC-escape-main/proof", params={"run": RUN_A})
    assert r.status_code == 404
    # points at another run's proofs via an absolute path
    other = _write_run(runtime, RUN_B, "INC-other")
    _write_run(runtime, "3" * 32, "INC-abs", test_path=str(other / "proofs/INC-other/test_proof.py"))
    assert client.get("/api/incidents/INC-abs/proof", params={"run": "3" * 32}).status_code == 404
    # the run's own H9/H10 escapes are refused as well
    for i in (1, 2):
        r = client.get("/api/incidents/INC-other/proof", params={"run": RUN_B, "i": i})
        assert r.status_code == 404
        assert "TOP SECRET" not in r.text


def test_run_dir_symlink_outside_runs_ignored(client, tmp_path):
    runtime = tmp_path / "runtime"
    outside = tmp_path / "outside"
    (outside / "reports").mkdir(parents=True)
    (outside / "reports" / "INC-sym.json").write_text(json.dumps(_report("INC-sym", "proofs/x")), encoding="utf-8")
    (runtime / "runs").mkdir()
    (runtime / "runs" / ("4" * 32)).symlink_to(outside, target_is_directory=True)
    assert all(i["incident_id"] != "INC-sym" for i in client.get("/api/incidents").json())
    assert client.get("/api/incidents/INC-sym", params={"run": "4" * 32}).status_code == 404

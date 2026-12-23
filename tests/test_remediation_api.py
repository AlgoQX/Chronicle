"""Level 2 is verified, read-only and scoped to one incident/runtime."""
import json

import pytest
from fastapi.testclient import TestClient

from api.app import app
from investigator.evidence import EvidenceStore, seal

client = TestClient(app)


def _write(tmp_path, verdict, incident="incident-example"):
    directory = tmp_path / "reports"
    directory.mkdir(exist_ok=True)
    path = directory / f"{incident}.json"
    log = path.with_suffix(".evidence.jsonl")
    log.touch()
    report = {"incident_id": incident, "verdict": verdict, "root_causes": [],
              "evidence": [], "findings": []}
    result = seal(report, EvidenceStore(log))
    path.write_text(json.dumps(result))
    return path


def test_verified_hero_package(hero_env, monkeypatch):
    runtime, incident, _ = hero_env
    monkeypatch.setenv("CHRONICLE_RUNTIME", str(runtime.root))
    route = f"/api/incidents/{incident}/remediation"
    result = client.get(route, params={"run": "main"})
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["status"] == "awaiting_human_review"
    assert body["gate"] == {"human_decision_required": True, "execution_enabled": False}
    assert body["recommendations"]
    assert result.headers["cache-control"] == "no-store"
    exported = client.get(route, params={"format": "markdown", "run": "main"})
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("text/plain")
    assert body["sha256"] in exported.text


@pytest.mark.parametrize("verdict,status", [("false_alarm", "no_change"),
                                           ("insufficient_evidence", "insufficient_evidence")])
def test_verified_no_action(tmp_path, monkeypatch, verdict, status):
    _write(tmp_path, verdict)
    monkeypatch.setenv("CHRONICLE_RUNTIME", str(tmp_path))
    result = client.get("/api/incidents/incident-example/remediation")
    assert result.status_code == 200, result.text
    assert result.json()["status"] == status
    assert result.json()["recommendations"] == []


def test_no_writes_or_unverified_packages(tmp_path, monkeypatch):
    path = _write(tmp_path, "false_alarm")
    monkeypatch.setenv("CHRONICLE_RUNTIME", str(tmp_path))
    route = "/api/incidents/incident-example/remediation"
    package = json.loads(path.read_text())
    package["summary"] = "tampered"
    path.write_text(json.dumps(package))
    assert client.get(route).status_code == 422
    assert client.get(route, params={"run": "../../escape"}).status_code == 422
    assert client.get(route.replace("incident-example", "missing")).status_code == 404
    link = path.with_name("alias.json")
    link.symlink_to(path)
    assert client.get(route.replace("incident-example", "alias")).status_code == 422
    assert client.post(route).status_code == 405
    assert client.post(route + "/apply").status_code == 404
    assert client.post(route + "/approve").status_code == 404

"""Shared fixtures.

Building a scenario runs dbt four times (~20 s), so the hero scenario is built once per test
session into a temporary runtime and reused. The repo's own runtime/ directory is never touched.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

# the suite exercises the opt-in Python replay sandbox; production default is off
os.environ.setdefault("CHRONICLE_PYTHON_REPLAY", "sandbox")

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@pytest.fixture(scope="session")
def hero_env(tmp_path_factory):
    """(Runtime, incident_id, report dict) for the hero scenario, seed 1."""
    from chronicle_platform.runtime import Runtime
    from chronicle_platform.scenarios import run_scenario

    base = tmp_path_factory.mktemp("hero")
    old = os.environ.get("CHRONICLE_RUNTIME")
    os.environ["CHRONICLE_RUNTIME"] = str(base / "rt")
    try:
        rt = Runtime(base / "rt")
        incident_id = run_scenario("hero", seed=1, runtime=rt)
        assert isinstance(incident_id, str), f"hero scenario raised no alert: {incident_id!r}"
        report = json.loads((rt.root / "reports" / f"{incident_id}.json").read_text())
        yield rt, incident_id, report
    finally:
        if old is None:
            os.environ.pop("CHRONICLE_RUNTIME", None)
        else:
            os.environ["CHRONICLE_RUNTIME"] = old

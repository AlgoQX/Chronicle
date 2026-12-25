"""Deployment-order checks: real Git histories and independent synthetic runs."""
import datetime as dt
import os
import subprocess

import pytest

from chronicle_platform.runtime import Runtime
from chronicle_platform.scenarios import build
from investigator.evidence import EvidenceStore
from investigator.graph import investigate
from investigator.tools import Toolbox
from monitor.alert import check_batch


def test_git_ancestry_and_rollback_evidence(tmp_path):
    repo = tmp_path / "pipeline"
    repo.mkdir()
    env = dict(os.environ, GIT_AUTHOR_NAME="Fixture", GIT_AUTHOR_EMAIL="fixture@example.test",
               GIT_COMMITTER_NAME="Fixture", GIT_COMMITTER_EMAIL="fixture@example.test")
    def git(*args, **kwargs):
        return subprocess.check_output(["git", "-C", str(repo), *args],
                                       env=env, text=True, **kwargs).strip()
    git("init", "-q")
    (repo / "model.sql").write_text("select 1\n")
    git("add", "model.sql")
    git("commit", "-qm", "healthy")
    old = git("rev-parse", "HEAD")
    (repo / "model.sql").write_text("select 2\n")
    git("commit", "-qam", "new revision", "--date=2020-01-01T00:00:00+00:00")
    deployed = git("rev-parse", "HEAD")
    (repo / "model.sql").write_text("select 3\n")
    git("commit", "-qam", "not deployed")
    later = git("rev-parse", "HEAD")
    toolbox = Toolbox.__new__(Toolbox)
    toolbox.repo, toolbox.store, toolbox.calls = repo, EvidenceStore(), 0
    ev, data = toolbox.call("git_ancestor", ancestor=deployed, deployed=old)
    assert data["reachable"] is False and toolbox.store.verify(ev)
    _, data = toolbox.call("git_ancestor", ancestor=deployed, deployed=deployed)
    assert data["reachable"] is True
    _, data = toolbox.call("git_ancestor", ancestor=later, deployed=deployed)
    assert data["reachable"] is False
    _, changes = toolbox.call("git_changes", since=old, until=deployed, paths=["model.sql"])
    assert changes["deployment_relation"] == "forward"
    assert [c["sha"] for c in changes["commits"]] == [deployed]
    assert changes["commits"][0]["date"].startswith("2020-01-01")
    assert changes["commits"][0]["parents"] == [old]
    assert changes["commits"][0]["parent_sha"] == old
    _, rollback = toolbox.call("git_changes", since=deployed, until=old, paths=["model.sql"])
    assert rollback["deployment_relation"] == "rollback"
    assert rollback["removed_commits"] == [deployed]
    assert rollback["commits"] == []


@pytest.mark.parametrize("author_date", ["2026-12-18T10:00:00+05:30", "2026-12-25T10:00:00+05:30"])
def test_rebased_or_future_authored_commit_is_diagnosed(tmp_path, author_date):
    day = dt.date(2026, 12, 20)
    class DatedRuntime(Runtime):
        def git(self, *args, when=None, author="Fixture <fixture@example.test>"):
            if args and args[0] == "commit" and when and when.date() == day:
                env = dict(os.environ, GIT_AUTHOR_NAME="Fixture", GIT_AUTHOR_EMAIL="fixture@example.test",
                           GIT_COMMITTER_NAME="Fixture", GIT_COMMITTER_EMAIL="fixture@example.test",
                           GIT_AUTHOR_DATE=author_date, GIT_COMMITTER_DATE=when.isoformat())
                return subprocess.check_output(["git", "-C", str(self.repo), *args],
                                               text=True, env=env).strip()
            return super().git(*args, when=when, author=author)
    rt = DatedRuntime(tmp_path / "runtime")
    build(["novel_stg_filter"], 1, rt, {})
    (rt.root / "ground_truth.json").unlink()
    report = investigate(check_batch(rt.root, day), rt.root, "ancestry")
    assert report["verdict"] == "incident"
    cause = next(c for c in report["root_causes"] if c["category"] == "code_change")
    assert cause["confidence"] >= .5
    timing = next(x for x in cause["critic"] if x["check"] == "kalatita")
    assert timing["result"] == "pass" and "deployment SHAs" in timing["detail"]
    assert any(e["tool"] == "git_ancestor" and e["result"]["reachable"] is True for e in report["evidence"])
    assert any(e["tool"] == "git_ancestor" and e["result"]["reachable"] is False for e in report["evidence"])
    healthy = next(x for x in cause["critic"] if x["check"] == "savyabhicara")
    # View rewrites history: no false claim of a reconciled healthy run.
    assert healthy["result"] == "n/a"


def test_generic_value_alert_is_not_cleared_on_healthy_runtime(hero_env):
    # Even without building a value-mutated platform, an unsupported scalar
    # signal cannot be cleared by an identity-contract-only observation.
    rt, _, rep = hero_env
    day = "2026-12-19"
    alert = {"name":"avg_weight_drift","batch_date":day,"dataset":"fct_shipment_events",
             "message":"Average weight is 1000x yesterday"}
    result = investigate(alert, rt.root, "value-alert-unsupported")
    assert result["verdict"] != "false_alarm"
    assert result["evidence_gaps"]


def test_weight_value_corruption_remains_unverified(tmp_path, monkeypatch):
    from chronicle_platform import faults
    from chronicle_platform.runtime import IST
    day = dt.date(2026, 12, 20)
    def mutate_weights(rt, d, variant=0):
        model = rt.repo / "dbt/models/stg_shipment_events.sql"
        original = model.read_text()
        assert "    weight_kg," in original
        model.write_text(original.replace("    weight_kg,", "    weight_kg * 1000 as weight_kg,", 1))
        sha = rt.commit("fixture: weight value drift", dt.datetime.combine(d, dt.time(13), IST))
        return {"fault":"novel_stg_filter","stage":"stg_shipment_events","commit":sha}
    monkeypatch.setattr(faults, "novel_stg_filter", mutate_weights)
    rt = Runtime(tmp_path / "weight-runtime")
    build(["novel_stg_filter"], 1, rt, {})
    (rt.root / "ground_truth.json").unlink()
    result = investigate({"name":"avg_weight_drift","batch_date":str(day),"dataset":"fct_shipment_events",
                          "message":"Average weight is 1000x yesterday"}, rt.root, "weight-drift")
    assert result["verdict"] == "insufficient_evidence"
    assert result["evidence_gaps"]

"""Synthetic source boundary regressions. No external program or real host data."""
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
from unittest.mock import patch

import duckdb
import pytest

from investigator import git_guard, readonly, snapshot
from investigator.evidence import EvidenceStore
from investigator.tools import Toolbox, ToolError
from monitor.alert import check_batch
from test_malformed_evidence import _source, DAY


def source(tmp_path):
    rt = tmp_path / "fixture"
    rt.mkdir()
    _source(rt, {DAY: 1})
    return rt


@pytest.mark.parametrize("addition", [
    "\n[log]\n\tshowSignature = true\n[gpg]\n\tprogram = marker-not-executable\n",
    "\n[remote \"origin\"]\n\tpromisor = true\n\turl = fixture.invalid\n",
    "\n[include]\n\tpath = marker-not-readable\n",
    "\n[user]\n\tname = fixture\n\t\t[include]\n\t\tpath = marker-not-readable\n",
])
def test_git_local_config_rejected_before_execution(tmp_path, addition):
    rt = source(tmp_path)
    cfg = rt / "pipeline_repo/.git/config"
    cfg.write_text(cfg.read_text() + addition)
    box = Toolbox.__new__(Toolbox)
    box.repo = rt / "pipeline_repo"
    with patch("investigator.tools.subprocess.run",
               side_effect=AssertionError("untrusted Git command attempted")):
        with pytest.raises(ToolError, match="unsupported imported Git"):
            box._git("rev-parse", "HEAD")


@pytest.mark.parametrize("path", ["commondir", "objects/info/alternates", "objects/info/http-alternates",
                                  "objects/pack/test.promisor", "info/grafts", "config.worktree"])
def test_git_external_metadata_rejected(tmp_path, path):
    rt = source(tmp_path)
    root = rt / "pipeline_repo/.git"
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("synthetic marker; never interpreted")
    with pytest.raises(git_guard.GitSourceError):
        git_guard.verify_repo(rt / "pipeline_repo")


def test_gitdir_pointer_and_fifo_refused(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").write_text("gitdir: /outside-synthetic-not-read")
    with pytest.raises(git_guard.GitSourceError):
        git_guard.verify_repo(repo)
    (repo / ".git").unlink()
    (repo / ".git").mkdir()
    os.mkfifo(repo / ".git/config")
    with pytest.raises(git_guard.GitSourceError):
        git_guard.verify_repo(repo)


def test_clean_git_invocation_is_offline_and_no_signature(tmp_path):
    rt = source(tmp_path)
    box = Toolbox.__new__(Toolbox)
    box.repo = rt / "pipeline_repo"
    git_guard.verify_repo(box.repo)
    sha = box._git("rev-parse", "HEAD").strip()
    assert len(sha) == 40
    assert "test fixture" in box._git("log", "-1", "--format=%s")
    with patch("investigator.tools.subprocess.run",
               return_value=subprocess.CompletedProcess(["git"], 0, "ok", "")) as call:
        assert box._git("show", sha) == "ok"
        args, kwargs = call.call_args
        assert "--no-show-signature" in args[0] and "log.showSignature=false" in args[0]
        assert kwargs["env"]["GIT_NO_LAZY_FETCH"] == "1"
        assert kwargs["env"]["GIT_ALLOW_PROTOCOL"] == ""


def test_monitor_rejects_imported_external_view(tmp_path):
    rt = source(tmp_path)
    marker = tmp_path / "outside.csv"
    marker.write_text("status\nSYNTHETIC_OUTSIDE\n")
    con = duckdb.connect(str(rt / "warehouse.duckdb"))
    con.execute("alter table main.fct_shipment_events add column shipment_id varchar")
    con.execute("alter table ops.pipeline_runs rename to source_runs")
    con.execute(f"create view ops.pipeline_runs as select source_runs.* replace(s.status as status) "
                f"from ops.source_runs, read_csv_auto('{marker}') s")
    con.close()
    with pytest.raises(ValueError, match="native base table"):
        check_batch(rt, dt.date.fromisoformat(DAY))
    assert marker.read_text() == "status\nSYNTHETIC_OUTSIDE\n"


@pytest.mark.parametrize("macro", ["read_json_auto", "duckdb_functions", "from_json"])
def test_snapshot_refuses_user_macros_and_catalog_shadow(tmp_path, macro):
    rt = source(tmp_path)
    c = duckdb.connect(str(rt / "warehouse.duckdb"))
    c.execute(f"create macro {macro}(x) as table select 'synthetic marker' as a")
    c.close()
    with pytest.raises(ValueError, match="user-defined macros"):
        snapshot.build(rt, "marker", DAY)


def test_snapshot_refuses_external_raw_view(tmp_path):
    rt = source(tmp_path)
    marker = tmp_path / "outside.csv"
    marker.write_text("region\nsouth\n")
    c = duckdb.connect(str(rt / "warehouse.duckdb"))
    c.execute("alter table raw.ingested_events rename to base_events")
    c.execute(f"create view raw.ingested_events as select base_events.* from raw.base_events, "
              f"read_csv_auto('{marker}') s where base_events.region=s.region")
    c.close()
    with pytest.raises(ValueError, match="native base table"):
        snapshot.build(rt, "marker", DAY)
    assert marker.read_text() == "region\nsouth\n"


def test_landing_unknown_column_refused_without_value(tmp_path):
    rt = source(tmp_path)
    part = rt / "landing" / DAY / "south/part-1.jsonl"
    row = json.loads(part.read_text())
    row["unknown_private_column"] = "SYNTHETIC_UNCLASSIFIED_MARKER"
    part.write_text(json.dumps(row) + "\n")
    with pytest.raises(snapshot.SourceEvidenceError, match="UnknownLandingField") as err:
        snapshot.build(rt, "marker", DAY)
    assert "SYNTHETIC_UNCLASSIFIED_MARKER" not in str(err.value)


def test_fifo_never_opened(tmp_path):
    rt = source(tmp_path)
    part = rt / "landing" / DAY / "south/part-1.jsonl"
    part.unlink()
    os.mkfifo(part)
    with pytest.raises(snapshot.SourceEvidenceError, match="NonRegularSource"):
        snapshot.build(rt, "marker", DAY)


def test_clean_snapshot_typed_parameterized_ingestion(tmp_path):
    rt = source(tmp_path)
    snap = snapshot.build(rt, "marker", DAY)
    c = readonly.connect(snap / "warehouse.duckdb")
    assert c.execute("select event_id, ingest_offset from landing.events").fetchall() == [(f"ev-{DAY}-0", 0)]
    assert c.execute("select removed from obs.iam_audit").fetchone()[0] == []
    c.close()


@pytest.mark.parametrize("key", ["total_events", "shipments", "regions"])
def test_manifest_bigint_overflow_refuses_source(tmp_path, key):
    rt = source(tmp_path)
    manifest = rt / "landing" / DAY / "manifest.json"
    value = json.loads(manifest.read_text())
    value[key] = {"south": 2**100} if key == "regions" else 2**100
    manifest.write_text(json.dumps(value))
    with pytest.raises(snapshot.SourceEvidenceError, match="InvalidRequiredField"):
        snapshot.build(rt, "overflow", DAY)


def test_refdata_bigint_overflow_is_explicit_gap(tmp_path):
    rt = source(tmp_path)
    ref = rt / "refdata/versions.jsonl"
    row = json.loads(ref.read_text())
    row["rows"] = 2**100
    ref.write_text(json.dumps(row)+"\n")
    snap = snapshot.build(rt, "overflow", DAY)
    c = readonly.connect(snap / "warehouse.duckdb")
    try:
        assert c.execute("select count(*) from obs.refdata_versions").fetchone()[0] == 0
        gaps = json.loads(c.execute("select source_gaps from obs.snapshot_quality").fetchone()[0])
        assert any(g["scope"]=="refdata" and g["failure_type"]=="InvalidRequiredField" for g in gaps)
    finally:
        c.close()


@pytest.mark.parametrize("weight", [float("nan"), float("inf"), 10**1000])
def test_landing_nonfinite_weight_refused(tmp_path, weight):
    rt = source(tmp_path)
    part = rt / "landing" / DAY / "south/part-1.jsonl"
    row = json.loads(part.read_text())
    row["weight_kg"] = weight
    part.write_text(json.dumps(row)+"\n")
    with pytest.raises(snapshot.SourceEvidenceError, match="InvalidLandingField"):
        snapshot.build(rt, "weight", DAY)


@pytest.mark.parametrize("field,value", [("status", 1), ("dest_pin", None), ("payment_mode", [])])
def test_cod_monitor_malformed_required_value_refuses_source(tmp_path, field, value):
    from monitor.alert import check_cod_collections
    rt = source(tmp_path)
    c = duckdb.connect(str(rt / "warehouse.duckdb"))
    c.execute("create table main.fct_cod_collections(event_id varchar, batch_date date)")
    c.close()
    part = rt / "landing" / DAY / "south/part-1.jsonl"
    row = json.loads(part.read_text())
    row.update(payment_mode="COD", status="SHIPPED", dest_pin="600001")
    row[field] = value
    part.write_text(json.dumps(row)+"\n")
    with pytest.raises(snapshot.SourceEvidenceError, match="InvalidRequiredField"):
        check_cod_collections(rt, dt.date.fromisoformat(DAY))


def test_cod_monitor_valid_known_eligibility_and_malformed_pin(tmp_path):
    from monitor.alert import check_cod_collections
    rt = source(tmp_path)
    c = duckdb.connect(str(rt / "warehouse.duckdb"))
    c.execute("create table main.fct_cod_collections(event_id varchar, batch_date date)")
    c.close()
    part = rt / "landing" / DAY / "south/part-1.jsonl"
    row = json.loads(part.read_text())
    row.update(payment_mode="COD", status="SHIPPED", dest_pin="600001")
    part.write_text(json.dumps(row)+"\n"+json.dumps({**row, "dest_pin":"000000"})+"\n")
    result = check_cod_collections(rt, dt.date.fromisoformat(DAY))
    assert result["name"]=="cod_collection_coverage"
    assert result["observed"]["landed_cod_events"] == 1

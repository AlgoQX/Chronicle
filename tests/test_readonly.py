"""Read-only guarantee: the investigator's snapshot connection cannot write, read files, attach,
load extensions or unlock its configuration, and an investigation leaves the live warehouse alone."""
from __future__ import annotations

import hashlib
import stat

import duckdb
import pytest

from investigator import readonly
from investigator.evidence import EvidenceStore
from investigator.tools import TOOLS, ToolError, Toolbox


@pytest.fixture(scope="module")
def snap_dir(hero_env):
    rt, incident_id, _ = hero_env
    return rt.root / "snapshots" / incident_id


@pytest.fixture(scope="module")
def con(snap_dir):
    c = readonly.connect(snap_dir / "warehouse.duckdb")
    yield c
    c.close()


@pytest.fixture(scope="module")
def toolbox(hero_env, snap_dir):
    rt, _, _ = hero_env
    tb = Toolbox(snap_dir, rt.repo, EvidenceStore())
    yield tb
    tb.close()


def test_select_works(con):
    n = con.execute("select count(*) from raw.ingested_events").fetchone()[0]
    assert n > 0
    assert con.execute("select count(*) from landing.events").fetchone()[0] > 0


def test_insert_fails(con):
    with pytest.raises(duckdb.Error):
        con.execute("insert into raw.ingested_events (event_id) values ('EVT-INJECTED')")
    assert con.execute("select count(*) from raw.ingested_events where event_id = 'EVT-INJECTED'").fetchone()[0] == 0


def test_create_table_fails(con):
    with pytest.raises(duckdb.Error):
        con.execute("create table raw.evil (x int)")


def test_create_temp_table_cannot_touch_snapshot(con):
    # a temp table would live in memory only; the persistent schemas must still refuse writes
    with pytest.raises(duckdb.Error):
        con.execute("create table main.evil as select 1 as x")


def test_drop_table_fails(con):
    with pytest.raises(duckdb.Error):
        con.execute("drop table raw.ingested_events")
    assert con.execute("select count(*) from raw.ingested_events").fetchone()[0] > 0


def test_update_fails(con):
    with pytest.raises(duckdb.Error):
        con.execute("update raw.ingested_events set status = 'X'")


def test_delete_fails(con):
    with pytest.raises(duckdb.Error):
        con.execute("delete from raw.ingested_events")


def test_copy_to_file_fails(con, tmp_path):
    out = tmp_path / "exfil.csv"
    with pytest.raises(duckdb.Error):
        con.execute(f"copy (select * from raw.ingested_events limit 5) to '{out}' (format csv)")
    assert not out.exists()


def test_attach_fails(con, tmp_path):
    other = tmp_path / "other.duckdb"
    with pytest.raises(duckdb.Error):
        con.execute(f"attach '{other}' as other")
    assert not other.exists()


def test_read_csv_fails(con, tmp_path):
    f = tmp_path / "secret.csv"
    f.write_text("a,b\n1,2\n")
    with pytest.raises(duckdb.Error):
        con.execute(f"select * from read_csv('{f}')").fetchall()


def test_read_json_fails(con, tmp_path):
    f = tmp_path / "secret.json"
    f.write_text('{"a": 1}\n')
    with pytest.raises(duckdb.Error):
        con.execute(f"select * from read_json('{f}')").fetchall()


def test_cannot_reenable_external_access(con):
    with pytest.raises(duckdb.Error):
        con.execute("set enable_external_access = true")
    val = con.execute("select current_setting('enable_external_access')").fetchone()[0]
    assert val in (False, "false")


@pytest.mark.parametrize("stmt", ["install httpfs", "load httpfs"])
def test_extension_install_and_load_fail(con, stmt):
    with pytest.raises(duckdb.Error):
        con.execute(stmt)


def test_snapshot_file_not_writable(snap_dir):
    mode = stat.S_IMODE((snap_dir / "warehouse.duckdb").stat().st_mode)
    assert mode & 0o222 == 0, oct(mode)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _live_count(rt) -> int:
    c = duckdb.connect(str(rt.warehouse), read_only=True)
    try:
        return c.execute("select count(*) from raw.ingested_events").fetchone()[0]
    finally:
        c.close()


def test_investigation_leaves_live_warehouse_unchanged(hero_env):
    from investigator.graph import investigate

    rt, _, report = hero_env
    before_count, before_hash = _live_count(rt), _sha256(rt.warehouse)
    rerun = investigate(report["alert"], runtime_root=rt.root, label="rerun")
    assert rerun["incident_id"].endswith("-rerun")
    assert _live_count(rt) == before_count
    assert _sha256(rt.warehouse) == before_hash


def test_toolbox_rejects_unlisted_tool(toolbox):
    assert "write_table" not in TOOLS
    with pytest.raises(ToolError):
        toolbox.call("write_table", table="raw.ingested_events")
    with pytest.raises(ToolError):
        toolbox.call("_q", sql="select 1")


@pytest.mark.parametrize("query", [
    "delete from raw.ingested_events",
    "insert into raw.ingested_events (event_id) values ('x')",
    "drop table raw.ingested_events",
    "copy raw.ingested_events to '/tmp/x.csv'",
    "attach '/tmp/x.duckdb'",
])
def test_sql_tool_rejects_non_select(toolbox, query):
    with pytest.raises(ToolError):
        toolbox.call("sql", query=query)


def test_sql_tool_select_recorded(toolbox):
    ev_id, rows = toolbox.call("sql", query="select count(*) as n from raw.ingested_events")
    assert rows[0]["n"] > 0
    assert ev_id in toolbox.store and toolbox.store.verify(ev_id)


@pytest.mark.parametrize("path", ["../secret.txt", "dbt/../../etc/passwd", "/etc/passwd"])
def test_git_show_rejects_bad_paths(toolbox, path):
    with pytest.raises(ToolError):
        toolbox.call("git_show", sha="HEAD", path=path)

def test_git_revision_arguments_cannot_write_or_act_as_options(toolbox, tmp_path):
    target = tmp_path / "must-not-exist"
    for tool, args in [
        ("git_changes", {"since": f"--output={target}", "until": "0"*40, "paths": None}),
        ("git_show", {"sha": f"--output={target}", "path": "ingest.py"}),
        ("contracts", {"sha": f"--output={target}"})
    ]:
        with pytest.raises(ToolError):
            toolbox.call(tool, **args)
    assert not list(tmp_path.iterdir())
    # Canonical full revisions are still usable.
    sha = toolbox._git("rev-parse", "HEAD").strip()
    _, data = toolbox.call("git_show", sha=sha, path="config.yaml")
    assert data["content"]
    with pytest.raises(ToolError):
        toolbox.call("git_changes", since=sha, until=sha, paths=[":(glob)*"])

def test_sql_time_budget_interrupts_and_connection_reusable(toolbox, monkeypatch):
    from investigator import tools
    monkeypatch.setattr(tools, "SQL_TIMEOUT_S", 0.05)
    with pytest.raises(ToolError, match="time budget"):
        toolbox.call("sql", query="select sum(sin(i)) from range(1000000000) t(i)")
    monkeypatch.setattr(tools, "SQL_TIMEOUT_S", 5.0)
    _, rows = toolbox.call("sql", query="select 1 as n")
    assert rows == [{"n":1}]

def test_model_result_cap_does_not_break_internal_proof(toolbox):
    query = "select repeat('a', 9000) as witness"
    with pytest.raises(ToolError, match="value limit"):
        toolbox.call("sql", _model_probe=True, query=query)
    _, rows = toolbox.call("sql", query=query)
    assert len(rows[0]["witness"]) == 9000

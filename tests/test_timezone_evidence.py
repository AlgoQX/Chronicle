"""Synthetic temporal evidence regression, independently launched host TZs."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from investigator import readonly, snapshot
from test_malformed_evidence import _source, DAY, PREV

REPO = Path(__file__).resolve().parents[1]

PROBE = r'''
import json
from investigator import readonly, replay
from investigator.tools import Toolbox
con = readonly.connect(":memory:", read_only=False)
assert con.execute("select current_setting('TimeZone'), current_setting('lock_configuration'), current_setting('enable_external_access')").fetchone() == ("UTC", True, False)
for query in ("SET TimeZone='Asia/Kolkata'", "SET enable_external_access=true"):
    try:
        con.execute(query)
    except Exception:
        pass
    else:
        raise AssertionError("configuration was not locked")
con.execute("create schema obs")
con.execute("create table obs.iam_audit(ts varchar, actor varchar, action varchar, principal varchar, resource varchar, added varchar[], removed varchar[], source_commit varchar)")
for ts in ("2026-12-20 08:00:00", "2026-12-20T13:35:00+05:30", "2026-12-20T08:45:00Z"):
    con.execute("insert into obs.iam_audit values (?, 'synthetic', 'change', 'fixture', 'fixture', [], [], '')", [ts])
box = Toolbox.__new__(Toolbox); box.con = con
# Naive marker here deliberately bypasses the stricter import boundary to
# detect a future accidental removal of the locked UTC session invariant.
_, rows, _ = box._t_iam_audit("2026-12-20T07:30:00Z", "2026-12-20T08:30:00Z")
assert len(rows) == 2
assert con.execute("select cast('2026-12-20T08:00:00Z' as timestamptz)").fetchone()[0].isoformat() == "2026-12-20T08:00:00+00:00"
con.close()
result = replay.sql_replay("upstream", [{"event_id":"fixture", "event_ts":"2026-12-20 08:00:00", "batch_date":"2026-12-20", "weight_kg":"1"}], [],
    "select event_id from upstream where cast(event_ts as timestamptz) between cast('2026-12-20T07:30:00Z' as timestamptz) and cast('2026-12-20T08:30:00Z' as timestamptz)")
assert result["error"] is None and result["signature"]["lost"] == []
print(json.dumps({"selected":[r["ts"] for r in rows],"replay":result["signature"]}, sort_keys=True))
'''


def test_locked_iam_and_replay_independent_of_host_timezone():
    results = []
    for zone in ("UTC", "Asia/Kolkata", "America/New_York"):
        env = dict(os.environ, TZ=zone, PYTHONDONTWRITEBYTECODE="1",
                   OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
        p = subprocess.run([sys.executable, "-c", PROBE], cwd=REPO, env=env,
                           capture_output=True, text=True, timeout=30)
        assert p.returncode == 0, p.stderr
        results.append(json.loads(p.stdout))
    assert results[0] == results[1] == results[2]


@pytest.mark.parametrize("value", ["2026-12-20", "2026-12-20T08:00:00", "2026-12-20T08:00:00+99:00", "2026-12-20T08:00:00+05:99"])
def test_offsetless_or_invalid_external_observation_is_scoped_gap(tmp_path, value):
    _source(tmp_path, {DAY: 1})
    for path, field in ((tmp_path / "iam/audit.jsonl", "ts"),
                        (tmp_path / "refdata/versions.jsonl", "loaded_at")):
        good = json.loads(path.read_text())
        # Append malformed row, preserving the independently valid observation.
        bad = {**good, field:value}
        with path.open("a") as stream:
            stream.write(json.dumps(bad) + "\n")
    snap = snapshot.build(tmp_path, "tz", DAY)
    c = readonly.connect(snap / "warehouse.duckdb")
    try:
        assert c.execute("select ts from obs.iam_audit").fetchall() == [(f"{PREV}T00:00:00Z",)]
        assert c.execute("select loaded_at from obs.refdata_versions").fetchall() == [(f"{PREV}T00:00:00Z",)]
        gaps = json.loads(c.execute("select source_gaps from obs.snapshot_quality").fetchone()[0])
        assert {(g["scope"],g["failure_type"],g["line"]) for g in gaps} >= {
            ("iam","InvalidRequiredField",2), ("refdata","InvalidRequiredField",2)}
    finally:
        c.close()

@pytest.mark.parametrize("fail_at", [1, 2, 3])
def test_lock_utc_closes_connection_if_setup_or_readback_fails(fail_at):
    class Broken:
        calls = 0
        closed = False
        def execute(self, query):
            self.calls += 1
            if self.calls == fail_at and fail_at != 3:
                raise RuntimeError("fixture failure")
            return self
        def fetchone(self):
            return ("Asia/Kolkata", True, False, False, False)
        def close(self):
            self.closed = True
    con = Broken()
    with pytest.raises(RuntimeError):
        readonly.lock_utc(con)
    assert con.closed and con.calls == fail_at

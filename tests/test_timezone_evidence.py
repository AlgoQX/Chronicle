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

@pytest.mark.parametrize("fail_at", [1, 2, 3, 4])
def test_lock_utc_closes_connection_if_setup_or_readback_fails(fail_at):
    class Broken:
        calls = 0
        closed = False
        def execute(self, query):
            self.calls += 1
            if self.calls == fail_at and fail_at != 4:
                raise RuntimeError("fixture failure")
            return self
        def fetchone(self):
            return ("Asia/Kolkata", False, False, False, False) if self.calls == 1 else ("Asia/Kolkata", True, False, False, False)
        def close(self):
            self.closed = True
    con = Broken()
    with pytest.raises(RuntimeError):
        readonly.lock_utc(con)
    assert con.closed and con.calls == fail_at


@pytest.mark.parametrize("settings", [
    ("Asia/Kolkata", True, False, False, False),
    ("UTC", True, True, False, False),
    ("UTC", False, False, True, False),
    ("UTC", False, False, False, True),
    ("UTC", False, True, False, False),
])
def test_lock_utc_rejects_mismatch_before_any_set(settings):
    class Mismatch:
        calls = []
        closed = False
        def execute(self, query):
            self.calls.append(query)
            return self
        def fetchone(self):
            return settings
        def close(self):
            self.closed = True
    con = Mismatch()
    with pytest.raises(RuntimeError):
        readonly.lock_utc(con)
    assert con.closed
    assert con.calls == [readonly._SETUP_READBACK]


DUAL_PROBE = r'''
import hashlib
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import duckdb
from investigator import readonly
p=Path(sys.argv[1])
with duckdb.connect(str(p)) as writer:
    writer.execute("create table synthetic(i int); insert into synthetic values (1)")
before=hashlib.sha256(p.read_bytes()).hexdigest()
with ThreadPoolExecutor(max_workers=2) as pool:
    a,b=list(pool.map(lambda _:readonly.connect(p),range(2)))
try:
    for c in (a,b):
        assert c.execute(readonly._SETUP_READBACK).fetchone()==readonly._LOCKED_UTC
        assert c.execute("select i from synthetic").fetchall()==[(1,)]
        for sql in ("SET GLOBAL TimeZone='Asia/Kolkata'", "SET enable_external_access=true",
                    "insert into synthetic values (2)"):
            try: c.execute(sql)
            except duckdb.Error: pass
            else: raise AssertionError("locked read-only connection admitted mutation")
    assert hashlib.sha256(p.read_bytes()).hexdigest()==before
finally:
    a.close();b.close()
# Independently prelocked wrong global timezone is never reconfigured or
# silently accepted. The existing connection stays locked and unchanged.
bad=duckdb.connect(str(p),read_only=True,config=readonly.CONFIG.copy())
try:
    bad.execute("SET GLOBAL TimeZone='Asia/Kolkata'")
    bad.execute("SET lock_configuration=true")
    try: readonly.connect(p)
    except RuntimeError: pass
    else: raise AssertionError("mismatching locked instance was accepted")
    assert bad.execute(readonly._SETUP_READBACK).fetchone()==("Asia/Kolkata",True,False,False,False)
finally:
    bad.close()
'''


@pytest.mark.parametrize("zone", ["UTC", "Asia/Kolkata", "America/Los_Angeles"])
def test_two_connections_share_locked_utc_and_remain_readonly(tmp_path,zone):
    env=dict(os.environ,TZ=zone,PYTHONDONTWRITEBYTECODE="1",
             OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1")
    p=subprocess.run([sys.executable,"-c",DUAL_PROBE,str(tmp_path/"dual.duckdb")],
                     cwd=REPO,env=env,capture_output=True,text=True,timeout=30)
    assert p.returncode==0,p.stderr


PROFILE_PROBE = r'''
import json
import sys
from pathlib import Path
from investigator.evidence import EvidenceStore
from investigator.snapshot import build
from investigator.tools import Toolbox
root=Path(sys.argv[1])
snap=build(root, "profile-"+sys.argv[2], "2026-12-20")
store=EvidenceStore()
box=Toolbox(snap, root/"pipeline_repo", store)
try:
    assert box.con.execute("select distinct typeof(event_ts) from landing.events").fetchall() == [("VARCHAR",)]
    result={}
    for day in ("2026-12-19","2026-12-20"):
        eid, prof=box.call("profile",boundary="ingest",batch_date=day)
        assert store.verify(eid)
        result[day]={"missing":prof["missing"]["n"],
                     "before":prof["missing"]["n_before_0530_ist"],
                     "baseline":prof["upstream_baseline"]["n_before_0530_ist"],
                     "time_flag":"time_window_00_0530_ist" in prof["flags"]}
    print(json.dumps(result,sort_keys=True))
finally:
    box.close()
'''


def test_snapshot_ingest_profile_evening_vs_morning_independent_of_host_tz(tmp_path):
    import duckdb

    _source(tmp_path,{PREV:3,DAY:3})
    con=duckdb.connect(str(tmp_path/"warehouse.duckdb"))
    try:
        con.execute("SET TimeZone='UTC'")
        con.execute("create table ref.pincodes(pincode varchar); insert into ref.pincodes values ('600001')")
        # Two independent dates, each containing IST 01:30, 20:00 and 12:00.
        # The first loses evening, the second morning. Write UTC Z strings, as
        # the generated landing source does, then exercise the real importer.
        for day, lost in ((PREV,1),(DAY,0)):
            import datetime as dt
            prev=(dt.date.fromisoformat(day)-dt.timedelta(days=1)).isoformat()
            timestamps=[prev+"T20:00:00Z",day+"T14:30:00Z",day+"T06:30:00Z"]
            part=tmp_path/"landing"/day/"south/part-1.jsonl"
            rows=[{**json.loads(s),"event_ts":ts,"dest_pin":"600001"}
                  for s,ts in zip(part.read_text().splitlines(),timestamps,strict=True)]
            part.write_text("".join(json.dumps(r)+"\n" for r in rows))
            con.execute("delete from raw.ingested_events where event_id=?", [rows[lost]["event_id"]])
    finally:
        con.close()
    expected={PREV:{"missing":1,"before":0,"baseline":1,"time_flag":False},
              DAY:{"missing":1,"before":1,"baseline":1,"time_flag":True}}
    for i, zone in enumerate(("UTC","Asia/Kolkata","America/Los_Angeles")):
        env=dict(os.environ,TZ=zone,PYTHONDONTWRITEBYTECODE="1",
                 OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1")
        p=subprocess.run([sys.executable,"-c",PROFILE_PROBE,str(tmp_path),str(i)],
                         cwd=REPO,env=env,capture_output=True,text=True,timeout=30)
        assert p.returncode==0,p.stderr
        assert json.loads(p.stdout)==expected

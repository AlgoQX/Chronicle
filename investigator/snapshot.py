"""Build the read-only snapshot an investigation runs against.

The live platform is only read: files are copied, the warehouse is copied, and the investigator
then opens the copy through readonly.connect(). Landing files, run logs, IAM audit entries and
reference-data versions are loaded into the copy so they can be queried like any other evidence.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
from pathlib import Path

import duckdb


def build(runtime_root: Path, incident_id: str) -> Path:
    root = Path(runtime_root)
    snap_dir = root / "snapshots" / incident_id
    if snap_dir.exists():
        for p in snap_dir.rglob("*"):
            if p.is_file():
                p.chmod(stat.S_IWUSR | stat.S_IRUSR)
        shutil.rmtree(snap_dir)
    snap_dir.mkdir(parents=True)
    db = snap_dir / "warehouse.duckdb"
    shutil.copy2(root / "warehouse.duckdb", db)
    shutil.copy2(root / "dbt_target" / "manifest.json", snap_dir / "manifest.json")

    # Ingest order skips regions the ingest couldn't read. Which regions those were is taken from the
    # data (a region with landed events but no ingested rows), not from log lines, which can lie.
    log_rows = []
    for log in sorted((root / "logs").glob("*.jsonl")):
        for line in log.read_text().splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue  # an unparseable log line is missing telemetry, not a reason to stop
            if not isinstance(rec, dict):
                continue
            log_rows.append({"ts": rec.get("ts"), "level": rec.get("level"), "run_id": rec.get("run_id"),
                             "stage": rec.get("stage"), "event": rec.get("event"),
                             "fields": json.dumps({k: v for k, v in rec.items()
                                                   if k not in ("ts", "level", "run_id", "stage", "event")})})

    landing_rows, manifests = [], []
    for day in sorted(p for p in (root / "landing").iterdir() if p.is_dir()):
        manifests.append(json.loads((day / "manifest.json").read_text()))
        landing_offset = 0
        for region_dir in sorted(p for p in day.iterdir() if p.is_dir()):
            for part in sorted(region_dir.glob("part-*.jsonl")):
                for line_no, line in enumerate(part.read_text().splitlines(), 1):
                    if not line.strip():
                        continue
                    e = json.loads(line)
                    landing_rows.append({**e, "batch_date": day.name, "source_file": f"{region_dir.name}/{part.name}",
                                         "line_no": line_no, "landing_offset": landing_offset})
                    landing_offset += 1

    dbt_fail = []
    for f in sorted((root / "dbt_logs").glob("failed-*.txt")) if (root / "dbt_logs").exists() else []:
        dbt_fail.append({"batch_date": f.stem.replace("failed-", ""), "output": f.read_text()[-4000:]})
    audit = [json.loads(l) for l in (root / "iam" / "audit.jsonl").read_text().splitlines() if l.strip()]
    refv = [json.loads(l) for l in (root / "refdata" / "versions.jsonl").read_text().splitlines() if l.strip()]

    staging = snap_dir / "_staging"
    staging.mkdir()
    con = duckdb.connect(str(db))
    try:
        con.execute("create schema landing; create schema obs;")
        for name, rows in [("landing.events", landing_rows), ("landing.manifests", manifests),
                           ("obs.run_logs", log_rows), ("obs.iam_audit", audit), ("obs.refdata_versions", refv),
                           ("obs.dbt_failures", dbt_fail or [{"batch_date": None, "output": None}])]:
            f = staging / f"{name}.jsonl"
            f.write_text("".join(json.dumps(r) + "\n" for r in rows) or "{}\n")
            if name == "landing.manifests":
                con.execute(f"create table {name} as select batch_date::date as batch_date, total_events, "
                            f"shipments, to_json(regions)::varchar as regions from read_json_auto('{f}')")
            elif name == "landing.events":
                con.execute(f"create temp table _le as select * replace (batch_date::date as batch_date) "
                            f"from read_json('{f}', format='newline_delimited', sample_size=-1)")
                con.execute("""create table landing.events as
                    with ingested as (select distinct batch_date, region from raw.ingested_events),
                    l as (select _le.*, (i.region is not null) as region_ingested from _le
                          left join ingested i on i.batch_date = _le.batch_date and i.region = _le.region)
                    select * exclude (region_ingested),
                           case when region_ingested then row_number() over (partition by batch_date, region_ingested
                                order by landing_offset) - 1 end as ingest_offset
                    from l""")
            else:
                con.execute(f"create table {name} as select * from read_json_auto('{f}', format='newline_delimited', sample_size=-1)")
    finally:
        con.close()
    shutil.rmtree(staging)
    db.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    (snap_dir / "manifest.json").chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    return snap_dir

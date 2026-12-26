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


# JSON inference cannot infer columns from zero records. These empty-table
# schemas describe known observation types, not synthetic observations.
EMPTY_SCHEMAS = {
    "landing.events": "event_id varchar, shipment_id varchar, status varchar, event_ts varchar, "
                      "origin_pin varchar, dest_pin varchar, region varchar, weight_kg double, "
                      "payment_mode varchar, shipper_gstin varchar, consignee_mobile varchar, "
                      "consignee_kyc varchar, batch_date date, source_file varchar, line_no bigint, "
                      "landing_offset bigint, ingest_offset bigint",
    "landing.manifests": "batch_date date, total_events bigint, shipments bigint, regions varchar",
    "obs.run_logs": "ts varchar, level varchar, run_id varchar, stage varchar, event varchar, fields varchar",
    "obs.iam_audit": "ts varchar, actor varchar, action varchar, principal varchar, resource varchar, "
                     "added varchar, removed varchar, source_commit varchar",
    "obs.refdata_versions": "dataset varchar, version varchar, loaded_at varchar, rows bigint, source varchar",
    "obs.dbt_failures": "batch_date varchar, output varchar",
}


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
    malformed_log_lines = 0
    for log in sorted((root / "logs").glob("*.jsonl")):
        for line in log.read_text().splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                malformed_log_lines += 1
                continue
            if not isinstance(rec, dict) or any(not isinstance(rec.get(k), str) or not rec[k]
                                                for k in ("ts", "level", "run_id", "stage", "event")):
                malformed_log_lines += 1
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
        con.execute("create table obs.snapshot_quality(malformed_log_lines bigint)")
        con.execute("insert into obs.snapshot_quality values (?)", [malformed_log_lines])
        for name, rows in [("landing.events", landing_rows), ("landing.manifests", manifests),
                           ("obs.run_logs", log_rows), ("obs.iam_audit", audit), ("obs.refdata_versions", refv),
                           ("obs.dbt_failures", dbt_fail)]:
            if not rows:
                con.execute(f"create table {name} ({EMPTY_SCHEMAS[name]})")
                continue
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

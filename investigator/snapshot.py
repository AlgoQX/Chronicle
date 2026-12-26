"""Build the read-only snapshot an investigation runs against.

The live platform is only read: files are copied, the warehouse is copied, and the investigator
then opens the copy through readonly.connect(). Landing files, run logs, IAM audit entries and
reference-data versions are loaded into the copy so they can be queried like any other evidence.
"""
from __future__ import annotations

import json
import os
import datetime as dt
import shutil
import re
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


class SourceEvidenceError(ValueError):
    """A source read failed. Store only a safe relative locator, never payload/error text."""
    def __init__(self, root: Path, path: Path, failure_type: str, line: int | None = None):
        parts = path.relative_to(root).parts
        self.source = "/".join(p if re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", p) else "[redacted]" for p in parts)
        self.failure_type = failure_type
        self.line = line
        self.source_date = next((p.removesuffix(".jsonl") for p in parts
                                 if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:\.jsonl)?", p)), None)
        if self.source_date is None:
            for part in parts:
                match = re.fullmatch(r"run-([0-9]{4})([0-9]{2})([0-9]{2})-[0-9]{4}\.jsonl", part)
                if match:
                    self.source_date = "-".join(match.groups())
                    break
        super().__init__(failure_type)


def _no_links(root: Path, path: Path, *, tree: bool = False) -> None:
    """Never follow linked source paths or linked files inside the snapshot tree."""
    current = root
    if current.is_symlink():
        raise SourceEvidenceError(root, root, "SymlinkSource")
    for part in path.relative_to(root).parts:
        current /= part
        if current.is_symlink():
            raise SourceEvidenceError(root, current, "SymlinkSource")
    if tree and path.is_dir():
        for base, dirs, files in os.walk(path, followlinks=False):
            for name in dirs + files:
                entry = Path(base) / name
                if entry.is_symlink():
                    raise SourceEvidenceError(root, entry, "SymlinkSource")


def _required_directory(root: Path, path: Path) -> None:
    _no_links(root, path)
    if not path.is_dir():
        raise SourceEvidenceError(root, path, "FileNotFoundError" if not path.exists() else "NotADirectoryError")


def _read_object(root, path):
    _no_links(root, path)
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SourceEvidenceError(root, path, type(exc).__name__, getattr(exc, "lineno", None)) from None
    if not isinstance(obj, dict):
        raise SourceEvidenceError(root, path, "NonObjectJSON", 1)
    return obj


def _read_jsonl(root, path, *, required_keys=(), nonempty=False, on_bad_record=None):
    _no_links(root, path)
    try:
        with path.open("rb") as stream:
            count = 0
            for line_no, raw in enumerate(stream, 1):
                if not raw.strip():
                    continue
                try:
                    row = json.loads(raw.decode("utf-8"))
                    if not isinstance(row, dict):
                        raise SourceEvidenceError(root, path, "NonObjectJSON", line_no)
                    if any(k not in row for k in required_keys):
                        raise SourceEvidenceError(root, path, "MissingRequiredField", line_no)
                except UnicodeError as exc:
                    # Invalid text encoding makes the source undecodable; fail closed.
                    raise SourceEvidenceError(root, path, type(exc).__name__, line_no) from None
                except (json.JSONDecodeError, SourceEvidenceError) as exc:
                    issue = exc if isinstance(exc, SourceEvidenceError) else SourceEvidenceError(root, path, type(exc).__name__, line_no)
                    if on_bad_record is None:
                        raise issue from None
                    # Only run logs opt into partial retrieval. The gap is sealed
                    # as metadata, never fabricated as a valid source row.
                    on_bad_record(issue)
                    continue
                count += 1
                yield line_no, row
            if nonempty and not count:
                raise SourceEvidenceError(root, path, "EmptySource")
    except OSError as exc:
        raise SourceEvidenceError(root, path, type(exc).__name__) from None


def _copy_source(root, path, dest):
    _no_links(root, path)
    try:
        shutil.copy2(path, dest)
    except OSError as exc:
        raise SourceEvidenceError(root, path, type(exc).__name__) from None


def build(runtime_root: Path, incident_id: str, batch_date: str | None = None) -> Path:
    root = Path(runtime_root)
    # Validate all selected input trees before reading any payload. In particular,
    # do not let a linked landing directory escape the supplied platform root.
    for name in ("warehouse.duckdb", "dbt_target", "landing", "logs", "iam", "refdata", "dbt_logs", "pipeline_repo"):
        _no_links(root, root / name, tree=True)
    snap_dir = root / "snapshots" / incident_id
    _no_links(root, snap_dir, tree=True)
    if snap_dir.exists():
        for p in snap_dir.rglob("*"):
            if p.is_file():
                p.chmod(stat.S_IWUSR | stat.S_IRUSR)
        shutil.rmtree(snap_dir)
    snap_dir.mkdir(parents=True)
    db = snap_dir / "warehouse.duckdb"
    _copy_source(root, root / "warehouse.duckdb", db)
    manifest_path = root / "dbt_target" / "manifest.json"
    _read_object(root, manifest_path)
    _copy_source(root, manifest_path, snap_dir / "manifest.json")

    # Ingest order skips regions the ingest couldn't read. Which regions those were is taken from the
    # data (a region with landed events but no ingested rows), not from log lines, which can lie.
    _required_directory(root, root / "logs")
    log_rows = []
    log_gaps = []
    def note_log_gap(exc):
        log_gaps.append({"source": exc.source, "batch_date": exc.source_date or batch_date,
                         "line": exc.line, "failure_type": exc.failure_type, "completed": False})
    for log in sorted((root / "logs").glob("*.jsonl")):
        for line_no, rec in _read_jsonl(root, log, required_keys=("ts", "level", "run_id", "stage", "event"), on_bad_record=note_log_gap):
            if any(not isinstance(rec[k], str) or not rec[k] for k in ("ts", "level", "run_id", "stage", "event")):
                note_log_gap(SourceEvidenceError(root, log, "InvalidRequiredField", line_no))
                continue
            log_rows.append({"ts": rec.get("ts"), "level": rec.get("level"), "run_id": rec.get("run_id"),
                             "stage": rec.get("stage"), "event": rec.get("event"),
                             "fields": json.dumps({k: v for k, v in rec.items()
                                                   if k not in ("ts", "level", "run_id", "stage", "event")})})

    _required_directory(root, root / "landing")
    if batch_date is not None and not (root / "landing" / batch_date / "manifest.json").is_file():
        raise SourceEvidenceError(root, root / "landing" / batch_date / "manifest.json", "FileNotFoundError")
    landing_rows, manifests = [], []
    for day in sorted(p for p in (root / "landing").iterdir() if p.is_dir()):
        manifest = _read_object(root, day / "manifest.json")
        if any(k not in manifest for k in ("batch_date", "total_events", "shipments", "regions")):
            raise SourceEvidenceError(root, day / "manifest.json", "MissingRequiredField")
        # A malformed count cannot become either a false zero or a raw string in
        # an operational statement. Reject inconsistent dates and typed counts.
        try:
            valid_day = dt.date.fromisoformat(day.name).isoformat() == day.name
        except ValueError:
            valid_day = False
        if (not valid_day or manifest["batch_date"] != day.name
                or any(type(manifest[k]) is not int or manifest[k] < 0 for k in ("total_events", "shipments"))
                or not isinstance(manifest["regions"], dict)
                or any(not isinstance(k, str) or type(v) is not int or v < 0 for k, v in manifest["regions"].items())):
            raise SourceEvidenceError(root, day / "manifest.json", "InvalidRequiredField")
        manifests.append(manifest)
        landing_offset = 0
        for region_dir in sorted(p for p in day.iterdir() if p.is_dir()):
            for part in sorted(region_dir.glob("part-*.jsonl")):
                for line_no, e in _read_jsonl(root, part, required_keys=("event_id", "region")):
                    landing_rows.append({**e, "batch_date": day.name, "source_file": f"{region_dir.name}/{part.name}",
                                         "line_no": line_no, "landing_offset": landing_offset})
                    landing_offset += 1

    dbt_fail = []
    for f in sorted((root / "dbt_logs").glob("failed-*.txt")) if (root / "dbt_logs").exists() else []:
        dbt_fail.append({"batch_date": f.stem.replace("failed-", ""), "output": f.read_text()[-4000:]})
    audit = [r for _, r in _read_jsonl(root, root / "iam" / "audit.jsonl", nonempty=True,
             required_keys=("ts", "actor", "action", "principal", "resource", "added", "removed", "source_commit"))]
    refv = [r for _, r in _read_jsonl(root, root / "refdata" / "versions.jsonl", nonempty=True,
            required_keys=("dataset", "version", "loaded_at", "rows", "source"))]

    staging = snap_dir / "_staging"
    staging.mkdir()
    con = duckdb.connect(str(db))
    try:
        con.execute("create schema landing; create schema obs;")
        con.execute("create table obs.snapshot_quality(malformed_log_lines bigint, log_source_gaps varchar)")
        con.execute("insert into obs.snapshot_quality values (?, ?)", [len(log_gaps), json.dumps(log_gaps)])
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

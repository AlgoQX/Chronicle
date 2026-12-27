"""Build the read-only snapshot an investigation runs against.

The live platform is only read: files are copied, the warehouse is copied, and the investigator
then opens the copy through readonly.connect(). Landing files, run logs, IAM audit entries and
reference-data versions are loaded into the copy so they can be queried like any other evidence.
"""
from __future__ import annotations

import json
import math
import os
import datetime as dt
import shutil
import re
import stat
from pathlib import Path

from . import readonly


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
                     "added varchar[], removed varchar[], source_commit varchar",
    "obs.refdata_versions": "dataset varchar, version varchar, loaded_at varchar, rows bigint, source varchar",
    "obs.dbt_failures": "batch_date varchar, output varchar",
}


# Scope is the declared shipment fixture schema, not arbitrary private fields.
# Derive fixed JSON struct types from the explicit internal schemas rather than
# letting JSON inference expose columns supplied by an imported file.
TYPED_FIELDS = {
    table: dict(field.split(" ", 1) for field in schema.split(", "))
    for table, schema in EMPTY_SCHEMAS.items()
}
LANDING_FIELDS = frozenset(TYPED_FIELDS["landing.events"]) - {
    "batch_date", "source_file", "line_no", "landing_offset", "ingest_offset",
}


MAX_BIGINT = 2**63 - 1


def nonnegative_bigint(value):
    return type(value) is int and 0 <= value <= MAX_BIGINT


def valid_weight(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except (OverflowError, ValueError):
        return False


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
        if current.exists():
            mode = current.lstat().st_mode
            if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                raise SourceEvidenceError(root, current, "NonRegularSource")
    if tree and path.is_dir():
        for base, dirs, files in os.walk(path, followlinks=False):
            for name in dirs + files:
                entry = Path(base) / name
                if entry.is_symlink():
                    raise SourceEvidenceError(root, entry, "SymlinkSource")
                mode = entry.lstat().st_mode
                if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                    raise SourceEvidenceError(root, entry, "NonRegularSource")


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
                    # Logs and optional typed audit sources opt into partial retrieval. The gap is sealed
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
    # Required sources and Git metadata remain fail-closed. Working-tree links
    # are never followed: the investigator reads committed objects, not files.
    for name in ("warehouse.duckdb", "dbt_target", "logs", "dbt_logs"):
        _no_links(root, root / name, tree=True)
    _no_links(root, root / "landing")
    _no_links(root, root / "pipeline_repo")
    _no_links(root, root / "pipeline_repo" / ".git", tree=True)
    source_gaps = []
    def note_gap(scope, exc, date=None):
        source_gaps.append({"scope": scope, "source": exc.source,
                            "batch_date": exc.source_date or date or batch_date,
                            "line": exc.line, "failure_type": exc.failure_type, "completed": False})
    for base, dirs, files in os.walk(root / "pipeline_repo", followlinks=False):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in dirs + files:
            entry = Path(base) / name
            if entry.is_symlink():
                note_gap("repository_worktree", SourceEvidenceError(root, entry, "SymlinkSource"))
        dirs[:] = [d for d in dirs if not (Path(base) / d).is_symlink()]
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
    if batch_date is not None:
        current_manifest = root / "landing" / batch_date / "manifest.json"
        _no_links(root, current_manifest)
        if not current_manifest.is_file():
            raise SourceEvidenceError(root, current_manifest, "FileNotFoundError")
    landing_rows, manifests = [], []
    # A failed prior-day read invalidates that whole day's landing observation,
    # not the independently retrieved alert day. Do not publish partial rows.
    for day in sorted((root / "landing").iterdir()):
        try:
            valid_day = dt.date.fromisoformat(day.name).isoformat() == day.name
        except ValueError:
            valid_day = False
        if not valid_day:
            note_gap("landing_layout", SourceEvidenceError(root, day, "UnexpectedLandingEntry"))
            continue
        try:
            _no_links(root, day, tree=True)
            _required_directory(root, day)
            manifest = _read_object(root, day / "manifest.json")
            if any(k not in manifest for k in ("batch_date", "total_events", "shipments", "regions")):
                raise SourceEvidenceError(root, day / "manifest.json", "MissingRequiredField")
            if (manifest["batch_date"] != day.name
                    or any(not nonnegative_bigint(manifest[k]) for k in ("total_events", "shipments"))
                    or not isinstance(manifest["regions"], dict)
                    or any(not isinstance(k, str) or not nonnegative_bigint(v) for k, v in manifest["regions"].items())):
                raise SourceEvidenceError(root, day / "manifest.json", "InvalidRequiredField")
            day_rows = []
            for region_dir in sorted(p for p in day.iterdir() if p.is_dir()):
                for part in sorted(region_dir.glob("part-*.jsonl")):
                    for line_no, e in _read_jsonl(root, part, required_keys=("event_id", "region")):
                        if set(e) - LANDING_FIELDS:
                            raise SourceEvidenceError(root, part, "UnknownLandingField", line_no)
                        for k, v in e.items():
                            if v is not None and (not valid_weight(v) if k == "weight_kg" else type(v) is not str):
                                raise SourceEvidenceError(root, part, "InvalidLandingField", line_no)
                        day_rows.append({**e, "batch_date": day.name, "source_file": f"{region_dir.name}/{part.name}",
                                         "line_no": line_no, "landing_offset": len(day_rows)})
        except SourceEvidenceError as exc:
            if batch_date is None or day.name == batch_date:
                raise
            note_gap("landing", exc, day.name)
            continue
        manifests.append(manifest)
        landing_rows.extend(day_rows)

    dbt_fail = []
    for f in sorted((root / "dbt_logs").glob("failed-*.txt")) if (root / "dbt_logs").exists() else []:
        dbt_fail.append({"batch_date": f.stem.replace("failed-", ""), "output": f.read_text()[-4000:]})

    def optional_rows(scope, path, required_keys, valid):
        rows = []
        try:
            for line_no, row in _read_jsonl(root, path, required_keys=required_keys, nonempty=True,
                                            on_bad_record=lambda exc: note_gap(scope, exc)):
                if not valid(row):
                    note_gap(scope, SourceEvidenceError(root, path, "InvalidRequiredField", line_no))
                    continue
                rows.append({k: row[k] for k in required_keys})
        except SourceEvidenceError as exc:
            note_gap(scope, exc)
        return rows

    def valid_timestamp(value):
        # IAM and reference load timestamps are source-event instants. The
        # generated ops.pipeline_runs TIMESTAMP is a distinct UTC-naive
        # contract, but an external audit/reference row without an explicit
        # offset cannot be interpreted as an instant. Record a scoped gap.
        if not isinstance(value, str) or not re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}"
                r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])", value):
            return False
        try:
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.utcoffset() is not None
        except (ValueError, OverflowError):
            return False

    audit_keys = ("ts", "actor", "action", "principal", "resource", "added", "removed", "source_commit")
    audit = optional_rows("iam", root / "iam" / "audit.jsonl", audit_keys,
        lambda r: valid_timestamp(r["ts"]) and all(isinstance(r[k], str) and r[k] for k in audit_keys[1:5])
        and all(isinstance(r[k], list) and all(isinstance(v, str) for v in r[k]) for k in ("added", "removed"))
        and isinstance(r["source_commit"], str))
    ref_keys = ("dataset", "version", "loaded_at", "rows", "source")
    refv = optional_rows("refdata", root / "refdata" / "versions.jsonl", ref_keys,
        lambda r: valid_timestamp(r["loaded_at"]) and all(isinstance(r[k], str) and r[k] for k in ("dataset", "version", "source"))
        and nonnegative_bigint(r["rows"]))

    # The copied warehouse may contain catalog objects supplied by the source.
    # Disable external access before evaluating anything; refuse user macros
    # and computed raw sources. JSON is parsed above and passed as parameters,
    # never loaded from a filesystem path on this connection.
    con = readonly.connect(db, read_only=False)
    try:
        readonly.reject_user_macros(con)
        readonly.require_native_table(con, "raw", "ingested_events")
        con.execute("create schema landing; create schema obs;")
        con.execute("create table obs.snapshot_quality(malformed_log_lines bigint, log_source_gaps varchar, source_gaps varchar)")
        con.execute("insert into obs.snapshot_quality values (?, ?, ?)", [len(log_gaps), json.dumps(log_gaps), json.dumps(source_gaps)])
        for name, rows in [("landing.events", landing_rows), ("landing.manifests", manifests),
                           ("obs.run_logs", log_rows), ("obs.iam_audit", audit), ("obs.refdata_versions", refv),
                           ("obs.dbt_failures", dbt_fail)]:
            if not rows:
                con.execute(f"create table {name} ({EMPTY_SCHEMAS[name]})")
                continue
            if name == "landing.manifests":
                rows = [{k: (json.dumps(r[k]) if k == "regions" else r[k])
                         for k in TYPED_FIELDS[name]} for r in rows]
            # Preserve fixture schema when optional landing fields are absent.
            present = set().union(*(r.keys() for r in rows))
            fields = {k: v for k, v in TYPED_FIELDS[name].items()
                      if k in present and k != "ingest_offset"}
            relation = "_le" if name == "landing.events" else name
            mode = "temp table" if name == "landing.events" else "table"
            sql = "select unnest(from_json_strict(?, ?), recursive:=true)"
            descriptor = json.dumps([fields])
            # Bounded batches also avoid a giant single JSON parameter.
            for start in range(0, len(rows), 5000):
                prefix = f"create {mode} {relation} as " if start == 0 else f"insert into {relation} "
                batch = [{k: r.get(k) for k in fields} for r in rows[start:start+5000]]
                con.execute(prefix + sql, [json.dumps(batch, allow_nan=False), descriptor])
            if name == "landing.events":
                con.execute("""create table landing.events as
                    with ingested as (select distinct batch_date, region from raw.ingested_events),
                    l as (select _le.*, (i.region is not null) as region_ingested from _le
                          left join ingested i on i.batch_date = _le.batch_date and i.region = _le.region)
                    select * exclude (region_ingested),
                           case when region_ingested then row_number() over (partition by batch_date, region_ingested
                                order by landing_offset) - 1 end as ingest_offset
                    from l""")
    finally:
        con.close()
    db.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    (snap_dir / "manifest.json").chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    return snap_dir

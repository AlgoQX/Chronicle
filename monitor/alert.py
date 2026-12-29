"""Independent monitoring for the demo platform.

Two layers, on purpose:
- "Dashboards": what conventional observability checks (rows in == rows out at ingest, freshness,
  dbt run status). These stay green in the hero incident.
- Business-integrity checks: shipment coverage (manifested shipments that got a status update in
  fct_shipment_events) and a volume anomaly check. These raise the abnormal signal CHRONICLE receives.
- A second, independent business check on the COD collections mart (fct_cod_collections): every
  landed cash-on-delivery event (excluding TEST pings and malformed PINs) must reach it. It runs
  only once every check above passes, so it never changes the alert of an incident they catch.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import re

from investigator import readonly, snapshot

COVERAGE_THRESHOLD = 0.99
COD_COVERAGE_THRESHOLD = 0.99
VOLUME_RATIO = 2.0


def check_batch(runtime_root: Path, batch_date: dt.date) -> dict | None:
    root = Path(runtime_root)
    mpath = root / "landing" / str(batch_date) / "manifest.json"
    snapshot._no_links(root, mpath)
    manifest = snapshot._read_object(root, mpath) if mpath.exists() else {"total_events": 0, "shipments": 0, "missing": True}
    snapshot._no_links(root, root / "warehouse.duckdb")
    con = readonly.connect(root / "warehouse.duckdb")
    try:
        readonly.reject_user_macros(con)
        readonly.require_native_table(con, "ops", "pipeline_runs")
        readonly.require_native_table(con, "main", "fct_shipment_events")
        run = con.execute("select rows_landed, rows_ingested, status, finished_at from ops.pipeline_runs "
                          "where batch_date = ? order by started_at desc limit 1", [batch_date]).fetchone()
        fct_rows, fct_ships, fct_events = con.execute(
            "select count(*), count(distinct shipment_id), count(distinct event_id) from fct_shipment_events "
            "where batch_date = ?", [batch_date]).fetchone()
        trailing = con.execute(
            "select avg(rows_landed) from ops.pipeline_runs where batch_date < ? and batch_date >= ?",
            [batch_date, batch_date - dt.timedelta(days=7)]).fetchone()[0]
    finally:
        con.close()
    dashboards = {
        "ingest_rowcount_match": "green" if run and run[0] == run[1] else "red",
        "freshness": "green" if run else "red",
        "dbt_run": run[2] if run else "missing",
        "fct_rowcount_vs_manifest": f"{fct_rows} / {manifest['total_events']}",
    }
    coverage = fct_ships / manifest["shipments"] if manifest["shipments"] else 1.0
    base = {"batch_date": str(batch_date), "dataset": "fct_shipment_events", "dashboards": dashboards,
            "observed": {"manifest_events": manifest["total_events"], "manifest_shipments": manifest["shipments"],
                         "fct_rows": fct_rows, "fct_shipments": fct_ships, "coverage": round(coverage, 4)}}
    # operational signals first: a failed, missing or empty run must never look healthy
    if run is None:
        return {**base, "name": "pipeline_run_missing",
                "message": f"No pipeline run is recorded for {batch_date}; fct_shipment_events has {fct_rows} rows for it."}
    if run[2] != "success":
        return {**base, "name": "pipeline_run_failed",
                "message": f"The pipeline run for {batch_date} ended with status '{run[2]}'; fct_shipment_events has {fct_rows} rows for it."}
    if manifest.get("missing") or manifest["total_events"] == 0:
        return {**base, "name": "empty_batch",
                "message": f"The {batch_date} batch landed no events" + (" and no manifest" if manifest.get("missing") else "") + "."}
    if trailing and manifest["total_events"] < 0.2 * trailing:
        return {**base, "name": "volume_drop",
                "message": f"Shipment event volume for {batch_date} is {manifest['total_events']} against a trailing average of {trailing:.0f}."}
    if coverage < COVERAGE_THRESHOLD:
        missing = manifest["shipments"] - fct_ships
        return {**base, "name": "shipment_update_coverage",
                "message": (f"{missing} manifested shipments ({1 - coverage:.1%}) have no status update in "
                            f"fct_shipment_events for {batch_date}. Coverage {coverage:.2%} is below "
                            f"{COVERAGE_THRESHOLD:.0%}.")}
    if fct_rows > fct_events:
        # an event appears more than once: coverage and volume can both look normal
        return {**base, "name": "duplicate_events",
                "message": (f"{fct_rows - fct_events} rows of fct_shipment_events for {batch_date} repeat an event_id "
                            f"({fct_rows} rows, {fct_events} distinct events).")}
    if trailing and manifest["total_events"] > VOLUME_RATIO * trailing:
        ratio = manifest["total_events"] / trailing
        return {**base, "name": "volume_anomaly",
                "message": (f"Shipment event volume for {batch_date} is {ratio:.1f}x the trailing 7-day "
                            f"average ({manifest['total_events']} vs {trailing:.0f}).")}
    return check_cod_collections(root, batch_date, base)


def check_cod_collections(root: Path, batch_date: dt.date, base: dict | None = None) -> dict | None:
    """COD coverage: landed COD events (no TEST pings, well-formed PINs) vs rows in fct_cod_collections."""
    files = sorted((root / "landing" / str(batch_date)).glob("*/part-*.jsonl"))
    if not files:
        return None
    snapshot._no_links(root, root / "warehouse.duckdb")
    con = readonly.connect(root / "warehouse.duckdb")
    try:
        readonly.reject_user_macros(con)
        has_mart = con.execute("select count(*) from system.main.duckdb_tables() "
                               "where schema_name='main' and table_name='fct_cod_collections' and not internal").fetchone()[0]
        if not has_mart and con.execute("select count(*) from system.main.duckdb_views() where schema_name='main' and view_name='fct_cod_collections' and not internal").fetchone()[0]:
            raise ValueError("COD mart is not a native base table")
        if not has_mart:
            return None
        readonly.require_native_table(con, "main", "fct_cod_collections")
        landed = 0
        for f in files:
            for line, row in snapshot._read_jsonl(
                    root, f, required_keys=("payment_mode", "status", "dest_pin")):
                if set(row) - snapshot.LANDING_FIELDS:
                    raise snapshot.SourceEvidenceError(root, f, "UnknownLandingField", line)
                mode, status, pin = row["payment_mode"], row["status"], row["dest_pin"]
                if not isinstance(mode, str) or not mode or not isinstance(status, str) or not status or not isinstance(pin, str):
                    raise snapshot.SourceEvidenceError(root, f, "InvalidRequiredField", line)
                if mode == "COD" and status.upper() != "TEST" and re.fullmatch(r"[1-9][0-9]{5}", pin):
                    landed += 1
        mart = con.execute("select count(*), count(distinct event_id) from fct_cod_collections where batch_date = ?",
                           [batch_date]).fetchone()
    finally:
        con.close()
    if not landed:
        return None
    coverage = mart[1] / landed
    if coverage >= COD_COVERAGE_THRESHOLD:
        return None
    base = dict(base or {"batch_date": str(batch_date), "dashboards": {}, "observed": {}})
    return {**base, "dataset": "fct_cod_collections", "name": "cod_collection_coverage",
            "observed": {**base.get("observed", {}), "landed_cod_events": landed, "cod_mart_rows": mart[0],
                         "cod_mart_events": mart[1], "cod_coverage": round(coverage, 4)},
            "message": (f"{landed - mart[1]} landed cash-on-delivery events ({1 - coverage:.1%}) are missing from "
                        f"fct_cod_collections for {batch_date}. COD coverage {coverage:.2%} is below "
                        f"{COD_COVERAGE_THRESHOLD:.0%}.")}

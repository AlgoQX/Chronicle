"""Ingest landed shipment status events into raw.ingested_events.

Reads runtime/landing/<batch_date>/<region>/part-*.jsonl in sorted order, checks the ingestion
service account's read grants, and writes events to the warehouse in chunks, retrying chunks that
hit a transient write error.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import duckdb
import yaml


COLUMNS = ["event_id", "shipment_id", "status", "event_ts", "origin_pin", "dest_pin", "region",
           "weight_kg", "payment_mode", "shipper_gstin", "consignee_mobile", "consignee_kyc"]
COLUMN_TYPES = "{" + ", ".join(f"'{c}': '{'DOUBLE' if c == 'weight_kg' else 'VARCHAR'}'" for c in COLUMNS) + "}"


class TransientWriteError(Exception):
    """A retryable write failure (connection reset, lock timeout)."""


class ChunkWriter:
    """Writes chunks of events to raw.ingested_events. `flaky_offsets` simulates network blips."""

    def __init__(self, con, batch_date, run_id, flaky_offsets=()):
        self.con, self.batch_date, self.run_id = con, batch_date, run_id
        self._flaky = set(flaky_offsets)
        self.rows_written = 0

    def write(self, rows, offset):
        if offset in self._flaky:
            self._flaky.discard(offset)
            raise TransientWriteError(f"connection reset by peer while writing offset {offset}")
        fd, tmp = tempfile.mkstemp(suffix=".jsonl")
        with os.fdopen(fd, "w") as f:
            for r in rows:
                f.write(json.dumps({c: r.get(c) for c in COLUMNS}) + "\n")
        try:
            self.con.execute(
                f"insert into raw.ingested_events select {', '.join(COLUMNS)}, ?::date, ? "
                f"from read_json(?, format='newline_delimited', columns={COLUMN_TYPES})",
                [str(self.batch_date), self.run_id, tmp])
        finally:
            os.unlink(tmp)
        self.rows_written += len(rows)


def write_in_chunks(events, writer, chunk_size, max_retries, log):
    """Write events in fixed-size chunks; retry a chunk that fails with a transient error."""
    offset = 0
    while offset < len(events):
        chunk = events[offset:offset + chunk_size]
        for attempt in range(1, max_retries + 2):
            try:
                writer.write(chunk, offset)
                break
            except TransientWriteError as exc:
                if attempt > max_retries:
                    raise
                log("warning", "retry", failed_offset=offset, replayed_offset=offset,
                    rows=len(chunk), attempt=attempt, error=str(exc))
        offset += chunk_size


def readable_regions(landing_day: Path, grants: dict, service_account: str, log):
    allowed = set(grants.get(service_account, []))
    regions = []
    for region_dir in sorted(p for p in landing_day.iterdir() if p.is_dir()):
        prefix = f"landing/{region_dir.name}/"
        if prefix in allowed:
            regions.append(region_dir)
        else:
            log("warning", "list_failed", prefix=prefix,
                error=f"AccessDenied: {service_account} lacks objectViewer on {prefix}")
    return regions


def run(*, batch_date, landing_root, warehouse, run_id, grants_path, flaky_offsets, log):
    repo = Path(__file__).resolve().parent
    cfg = yaml.safe_load((repo / "config.yaml").read_text())["ingest"]
    grants = json.loads(Path(grants_path).read_text())
    landing_day = Path(landing_root) / str(batch_date)

    events = []
    for region_dir in readable_regions(landing_day, grants, cfg["service_account"], log):
        for part in sorted(region_dir.glob("part-*.jsonl")):
            with part.open() as f:
                events.extend(json.loads(line) for line in f if line.strip())
    log("info", "read_complete", events=len(events))

    con = duckdb.connect(str(warehouse))
    try:
        writer = ChunkWriter(con, batch_date, run_id, flaky_offsets)
        write_in_chunks(events, writer, cfg["chunk_size"], cfg["max_retries"], log)
    finally:
        con.close()
    log("info", "write_complete", rows=writer.rows_written)
    return {"rows_read": len(events), "rows_written": writer.rows_written}

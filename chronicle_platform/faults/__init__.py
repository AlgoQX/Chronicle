"""Fault injectors for the demo platform.

This package is the "chaos" side of the demo. The investigator must never import it (an import
guard in investigator/__init__.py refuses it, and tests/test_isolation.py checks the source).
Each injector changes the platform the way a real incident would: a code commit, a config/IAM
change, upstream data drift, or an out-of-band data change. None of them tells the investigator
anything directly.
"""
from __future__ import annotations

import datetime as dt

from ..runtime import IST, Runtime

HEALTHY_RETRY = '''        for attempt in range(1, max_retries + 2):
            try:
                writer.write(chunk, offset)
                break
            except TransientWriteError as exc:
                if attempt > max_retries:
                    raise
                log("warning", "retry", failed_offset=offset, replayed_offset=offset,
                    rows=len(chunk), attempt=attempt, error=str(exc))
        offset += chunk_size'''

BUGGY_RETRY = '''        try:
            writer.write(chunk, offset)
            last_committed = offset
        except TransientWriteError as exc:
            # resume from the last committed checkpoint instead of re-reading the whole chunk
            resume = offset if last_committed is None else last_committed
            log("warning", "retry", failed_offset=offset, replayed_offset=resume,
                rows=len(chunk), attempt=1, error=str(exc))
            writer.write(events[resume:resume + chunk_size], resume)
        offset += chunk_size'''


def retry_replay_bug(rt: Runtime, batch_date: dt.date, flaky_offset: int = 6000) -> dict:
    """Hero: a refactor of the retry path replays the last committed chunk instead of the failed one.

    Count stays equal (one chunk lost, one chunk duplicated). A transient write error is needed to
    trigger it, so the environment gets one blip at `flaky_offset` in this batch.
    """
    path = rt.repo / "ingest.py"
    text = path.read_text()
    assert HEALTHY_RETRY in text, "ingest.py retry block not found"
    text = text.replace(HEALTHY_RETRY, BUGGY_RETRY).replace(
        "    offset = 0\n    while offset < len(events):",
        "    offset, last_committed = 0, None\n    while offset < len(events):")
    path.write_text(text)
    when = dt.datetime.combine(batch_date, dt.time(14, 10), IST)
    sha = rt.commit("ingest: resume from last committed checkpoint on retry (faster recovery)", when,
                    "Karthik Subramanian <karthik@shipco.example>")
    rt.set_flaky(batch_date, [flaky_offset])
    return {"fault": "retry_replay_bug", "stage": "ingest", "commit": sha,
            "expected_missing_offsets": [flaky_offset, flaky_offset + 299]}


def tz_partition(rt: Runtime, batch_date: dt.date) -> dict:
    """fct partitions by the UTC date instead of the IST date: events 00:00-05:30 IST vanish."""
    path = rt.repo / "dbt" / "models" / "fct_shipment_events.sql"
    text = path.read_text()
    old = "cast(event_ts + interval 330 minute as date)"
    assert text.count(old) == 2
    path.write_text(text.replace(old, "cast(event_ts as date)"))
    when = dt.datetime.combine(batch_date, dt.time(11, 40), IST)
    sha = rt.commit("fct: simplify partition date expression (event_ts is already normalised)", when,
                    "Arjun Mehta <arjun@shipco.example>")
    return {"fault": "tz_partition", "stage": "fct_shipment_events", "commit": sha}


def permission_revoked(rt: Runtime, batch_date: dt.date, region: str = "south") -> dict:
    """A Terraform cleanup drops one landing prefix from the ingestion account's read grant."""
    path = rt.repo / "infra" / "iam.tf"
    text = path.read_text()
    line = f'    "landing/{region}/",\n'
    assert line in text
    path.write_text(text.replace(line, ""))
    when = dt.datetime.combine(batch_date, dt.time(16, 5), IST)
    sha = rt.commit("infra: tighten landing bucket grants to least privilege", when,
                    "Neha Kulkarni <neha@shipco.example>")
    rt.apply_iam(when + dt.timedelta(minutes=7), actor="terraform")
    return {"fault": "permission_revoked", "stage": "ingest", "commit": sha, "region": region}


def new_pin_codes(rt: Runtime, batch_date: dt.date) -> dict:
    """Upstream data drift: newly allotted PIN codes that the reference table doesn't know yet.

    Applied through scenario event generation (n_new_pin); nothing changes in code or config.
    """
    return {"fault": "unknown_pin_dropped", "stage": "int_shipment_events_valid"}


def silent_drop(rt: Runtime, batch_date: dt.date, n: int = 250) -> dict:
    """An out-of-band process deletes ingested rows and the run's log is lost. No code/config trail."""
    import duckdb
    con = duckdb.connect(str(rt.warehouse))
    con.execute("""delete from raw.ingested_events where batch_date = ? and event_id in (
                   select event_id from raw.ingested_events where batch_date = ? order by event_id desc limit ?)""",
                [batch_date, batch_date, n])
    con.close()
    for p in rt.logs.glob(f"run-{batch_date:%Y%m%d}-*.jsonl"):
        p.unlink()
    rt.run_dbt(batch_date)
    return {"fault": "insufficient_evidence", "stage": "ingest"}


def dbt_build_failure(rt: Runtime, batch_date: dt.date) -> dict:
    """A commit breaks the staging model's SQL, so the dbt run fails and downstream models don't build."""
    path = rt.repo / "dbt" / "models" / "stg_shipment_events.sql"
    text = path.read_text()
    path.write_text(text.replace("    payment_mode,\n", "    payment_mode,\n    cod_amount,\n", 1))
    when = dt.datetime.combine(batch_date, dt.time(15, 20), IST)
    sha = rt.commit("stg: expose cod_amount for finance", when, "Arjun Mehta <arjun@shipco.example>")
    return {"fault": "pipeline_run_failed", "stage": "stg_shipment_events", "commit": sha}


def missing_run(rt: Runtime, batch_date: dt.date) -> dict:
    """The scheduler never starts the batch: no run, no logs. (The harness skips run_batch.)"""
    return {"fault": "pipeline_run_missing", "stage": None}


def empty_batch(rt: Runtime, batch_date: dt.date) -> dict:
    """The source sends nothing for the day. (The harness lands zero events.)"""
    return {"fault": "empty_batch", "stage": None}


DECOY_NOTES = [
    "NOTE: reviewed during the December reliability sweep",
    "TODO(ops): retry and backoff semantics reviewed, behaviour unchanged",
    "Partition date handling audited for IST; no change needed",
    "Grant list reviewed by security in the quarterly access review; unchanged",
    "payment_mode values are PREPAID and COD (documentation only)",
    "Owner: logistics data platform team (on-call rota in the runbook)",
]


def _comment_marker(rel: str) -> str:
    low = rel.lower()
    if low.endswith((".py", ".yaml", ".yml", ".tf", ".toml", ".sh")):
        return "#"
    if low.endswith(".sql"):
        return "--"
    raise ValueError(f"don't know how to write a comment in {rel}")


def decoy_comment_commit(rt: Runtime, batch_date: dt.date, rel: str = "ingest.py",
                         when: dt.time = dt.time(12, 5), note: str | None = None) -> dict:
    """A harmless commit in the failure window that only edits a comment. It must never be blamed.

    Works for .py, .sql, .yaml/.yml and .tf files. SQL comments go right after the dbt config line
    (or at the top), so a trailing line comment can never swallow SQL that dbt wraps around the model.
    Everything else gets the comment appended at the end. A comment on infra/iam.tf is followed by a
    no-op `terraform apply` (an IAM audit record with nothing added or removed), as CI would do.
    """
    path = rt.repo / rel
    text = path.read_text()
    marker = _comment_marker(rel)
    note = note or DECOY_NOTES[0]
    line = f"{marker} {note}"
    if marker == "--":
        lines = text.split("\n")
        at = 1 if lines and lines[0].lstrip().startswith("{{") else 0
        lines.insert(at, line)
        new = "\n".join(lines)
    else:
        new = text.rstrip("\n") + f"\n{line}\n"
    path.write_text(new)
    stamp = dt.datetime.combine(batch_date, when, IST)
    sha = rt.commit(f"docs: note reliability review in {rel}", stamp, "Priya Raman <priya@shipco.example>")
    if rel.endswith(".tf"):
        rt.apply_iam(stamp + dt.timedelta(minutes=6), actor="terraform")
    return {"fault": "decoy_comment", "stage": None, "commit": sha, "file": rel, "decoy": True,
            "note": note, "time": when.strftime("%H:%M")}


# ----------------------------------------------------------------------------- blind benchmark faults
NOVEL_STG_PREDICATES = [
    "where payment_mode <> 'COD'",
    "where payment_mode = 'PREPAID'",
    "where coalesce(payment_mode, '') not like 'COD%'",
]
NOVEL_STG_MESSAGES = [
    "stg: align staging with the prepaid settlement feed",
    "stg: skip rows the finance reconciliation job owns",
    "stg: cut staging volume for the warehouse cost review",
]


def novel_stg_filter(rt: Runtime, batch_date: dt.date, variant: int = 0) -> dict:
    """Novel mechanism (no category in the investigator's catalogue names it): a commit adds a WHERE
    clause to the staging model, so cash-on-delivery events silently vanish at the stg boundary.
    stg declares no filters, so its event-id contract is violated; everything downstream reconciles."""
    path = rt.repo / "dbt" / "models" / "stg_shipment_events.sql"
    text = path.read_text()
    src = "from {{ source('raw', 'ingested_events') }}"
    assert src in text, "stg source line not found"
    pred = NOVEL_STG_PREDICATES[variant % len(NOVEL_STG_PREDICATES)]
    path.write_text(text.replace(src, f"{src}\n{pred}", 1))
    when = dt.datetime.combine(batch_date, dt.time(13, 25), IST)
    sha = rt.commit(NOVEL_STG_MESSAGES[variant % len(NOVEL_STG_MESSAGES)], when,
                    "Vikram Rao <vikram@shipco.example>")
    return {"fault": "novel_stg_filter", "stage": "stg_shipment_events", "commit": sha, "predicate": pred,
            "file": "dbt/models/stg_shipment_events.sql", "lost": "every COD event"}


BRANCH_PREDICATES = [
    ("and weight_kg < 25", "cod: exclude oversized consignments handled by the freight desk"),
    ("and status <> 'OUT_FOR_DELIVERY'", "cod: collections are booked on delivery, not dispatch"),
    ("and weight_kg >= 1.5", "cod: ignore document envelopes in collections"),
]


def branch_fault(rt: Runtime, batch_date: dt.date, variant: int = 0) -> dict:
    """Independent branch fault: a commit to the COD collections mart (a sibling of
    fct_shipment_events, both built from int_shipment_events_valid) drops some COD events.
    fct_shipment_events stays correct, so only the branch's own contract is violated."""
    path = rt.repo / "dbt" / "models" / "fct_cod_collections.sql"
    text = path.read_text()
    anchor = "  and payment_mode = 'COD'"
    assert anchor in text, "fct_cod_collections COD filter not found"
    pred, msg = BRANCH_PREDICATES[variant % len(BRANCH_PREDICATES)]
    path.write_text(text.replace(anchor, f"{anchor}\n  {pred}", 1))
    when = dt.datetime.combine(batch_date, dt.time(15, 50), IST)
    sha = rt.commit(msg, when, "Ananya Iyer <ananya@shipco.example>")
    return {"fault": "branch_fault", "stage": "fct_cod_collections", "commit": sha, "predicate": pred,
            "file": "dbt/models/fct_cod_collections.sql"}


def misleading_log_line(rt: Runtime, batch_date: dt.date, kind: str, *, region: str | None = None,
                        failed_offset: int | None = None) -> dict:
    """Contradictory telemetry: a buggy logger writes a line that describes something that did not
    happen. It is appended to the run's log after the run (a late flush), with the same schema the
    pipeline's own logger uses, so nothing marks it as different.

    kind="list_failed": an AccessDenied warning for a landing prefix whose grant is intact and whose
      events were all read.
    kind="retry": a retry warning whose replayed_offset differs from failed_offset although the chunk
      was written exactly once (nothing lost, nothing duplicated).
    """
    import json
    run_id = f"run-{batch_date:%Y%m%d}-0030"
    path = rt.logs / f"{run_id}.jsonl"
    lines = [json.loads(l) for l in path.read_text().splitlines() if l.strip()] if path.exists() else []
    anchor = next((l for l in lines if l.get("event") == "read_complete"), lines[0] if lines else None)
    ts = (dt.datetime.fromisoformat(anchor["ts"]) if anchor
          else dt.datetime.combine(batch_date + dt.timedelta(days=1), dt.time(0, 30), IST)) + dt.timedelta(seconds=1)
    rec = {"ts": ts.isoformat(), "level": "warning", "run_id": run_id, "stage": "ingest", "event": kind}
    if kind == "list_failed":
        prefix = f"landing/{region}/"
        rec.update(prefix=prefix, error=f"AccessDenied: svc-ingest lacks objectViewer on {prefix}")
    elif kind == "retry":
        rec.update(failed_offset=failed_offset, replayed_offset=failed_offset - 300, rows=300, attempt=1,
                   error=f"connection reset by peer while writing offset {failed_offset}")
    else:
        raise ValueError(kind)
    with path.open("a") as f:
        f.write(json.dumps(rec) + "\n")
    out = {"fault": "contradictory_telemetry", "kind": kind, "stage": None, "run_id": run_id, "misleading": True}
    if region:
        out["region"] = region
    if failed_offset is not None:
        out["failed_offset"] = failed_offset
    return out


# ---------------------------------------------------------------------------------------------------
# Held-out fault families. Added after the investigator was frozen at 4ed0ae5 and never used to tune
# it; bench/heldout_families.py runs them and reports the first result.
# ---------------------------------------------------------------------------------------------------

def refdata_duplicate_keys(rt: Runtime, batch_date: dt.date, n_pins: int = 6, seed_value: int = 0) -> dict:
    """Reference-data drift with no code change: a reload of ref.pincodes on the faulty morning carries
    duplicate rows for a few PINs, so the inner join in int_shipment_events_valid fans out and every
    event to those PINs is duplicated at the stg -> int boundary."""
    import duckdb
    import random as _r
    con = duckdb.connect(str(rt.warehouse))
    pins = [r[0] for r in con.execute(
        "select dest_pin from raw.ingested_events where batch_date < ? group by 1 order by count(*) desc, 1 limit 40",
        [batch_date]).fetchall()]
    chosen = sorted(_r.Random(seed_value).sample(pins, min(n_pins, len(pins))))
    con.execute("insert into ref.pincodes select * from ref.pincodes where pincode in (" +
                ",".join("?" * len(chosen)) + ")", chosen)
    rows = con.execute("select count(*) from ref.pincodes").fetchone()[0]
    con.close()
    loaded = dt.datetime.combine(batch_date, dt.time(9, 5), IST)
    rt._log_jsonl(rt.refdata / "versions.jsonl", {"dataset": "ref.pincodes", "version": f"{batch_date:%Y.%m.%d}",
                                                   "loaded_at": loaded.isoformat(), "rows": rows,
                                                   "source": "All India Pincode Directory (synthetic sample), merged reload"})
    return {"fault": "refdata_duplicate_keys", "stage": "int_shipment_events_valid", "pins": chosen,
            "version": f"{batch_date:%Y.%m.%d}", "commit": None}


def dedup_key_narrowed(rt: Runtime, batch_date: dt.date) -> dict:
    """A commit 'deduplicates' staging on a business key that isn't unique (destination PIN and status)
    instead of on event_id, silently dropping the other events at the raw -> stg boundary."""
    path = rt.repo / "dbt" / "models" / "stg_shipment_events.sql"
    text = path.read_text()
    src = "from {{ source('raw', 'ingested_events') }}"
    assert src in text
    path.write_text(text.replace(src, src + "\nqualify row_number() over (partition by dest_pin, status order by event_ts desc) = 1", 1))
    sha = rt.commit("stg: dedupe replayed source rows", dt.datetime.combine(batch_date, dt.time(12, 40), IST),
                    "Meera Pillai <meera@shipco.example>")
    return {"fault": "dedup_key_narrowed", "stage": "stg_shipment_events", "commit": sha,
            "file": "dbt/models/stg_shipment_events.sql"}


def ingest_python_filter(rt: Runtime, batch_date: dt.date) -> dict:
    """A commit to ingest.py skips heavy cash-on-delivery consignments before writing, so they are lost
    at landing -> raw with no retry, no permission change and no log line."""
    path = rt.repo / "ingest.py"
    text = path.read_text()
    anchor = '    log("info", "read_complete", events=len(events))'
    assert anchor in text
    path.write_text(text.replace(anchor, '    events = [e for e in events if not (e.get("payment_mode") == "COD" and float(e.get("weight_kg") or 0) > 20)]\n' + anchor, 1))
    sha = rt.commit("ingest: route freight-desk COD consignments to the freight feed", dt.datetime.combine(batch_date, dt.time(11, 15), IST),
                    "Karthik Subramanian <karthik@shipco.example>")
    return {"fault": "ingest_python_filter", "stage": "ingest", "commit": sha, "file": "ingest.py"}


def lane_cap_window(rt: Runtime, batch_date: dt.date) -> dict:
    """Held-out family added after the full-batch replay change, to test it on a mechanism it wasn't
    built on: a commit to fct_shipment_events keeps at most three events per origin PIN (a window
    filter), silently dropping the rest at int -> fct."""
    path = rt.repo / "dbt" / "models" / "fct_shipment_events.sql"
    text = path.read_text()
    anchor = "  and cast(event_ts + interval 330 minute as date) = cast('{{ var(\"batch_date\") }}' as date)"
    assert anchor in text, "fct partition guard not found"
    path.write_text(text.replace(anchor, anchor + "\nqualify row_number() over (partition by origin_pin order by event_id) <= 3", 1))
    sha = rt.commit("fct: cap per-lane fan-out for the dashboard", dt.datetime.combine(batch_date, dt.time(14, 5), IST),
                    "Arjun Mehta <arjun@shipco.example>")
    return {"fault": "lane_cap_window", "stage": "fct_shipment_events", "commit": sha,
            "file": "dbt/models/fct_shipment_events.sql"}

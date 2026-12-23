# Chronicle design (Level 1)

Chronicle is a read-only incident investigator for data platforms. It treats every
event as an obligation: each event id that enters a stage must leave it as an output row, a
declared filter, a declared rejection, a declared fan-out, or a declared pending state. Anything
else is a discrepancy. The alert says something is off; Chronicle says which stage, why, and proves it.

## Repository layout

```
chronicle_platform/            The demo data platform that gets investigated (Indian shipment pipeline)
  seed.py                   Synthetic PIN directory + shipment event generator
  pipeline_template/        Source of the pipeline git repo (ingest.py, config.yaml, dbt/, infra/iam.tf)
  runtime.py                Builds runtime/ (pipeline git repo, landing zone, warehouse) and runs batches
  faults/                   Fault injectors. A separate package; the investigator can never import it.
  scenarios.py              Demo scenarios (hero, timezone, new_pins, permission, diwali, no_trail, random);
                            writes ground truth for the benchmark, never passes it to the investigator
monitor/alert.py            Independent business-integrity monitor that raises the abnormal signal
investigator/               Chronicle itself
  __init__.py               Import guard: investigator code may not import chronicle_platform.faults or .scenarios
  engine.py                 The deterministic engine, in one file:
                              reconcile_all / healthy_baseline   event-id reconciliation at every boundary,
                                                                 on the faulty batch and on earlier batches
                              localise                           first violated contract along the lineage
                              correlate                          profile, git changes, logs, IAM audit, landing
                                                                 totals, reference-data history for a finding
                              generate_hypotheses                candidate causes from the profile + changes
                              critic / counterbalance            five evidence validation checks
                              confidence                         score from check results (never model self-report)
  proof.py                  Builds the proof: faulty vs healthy version on identical masked inputs, run in an OS sandbox (replay.py)
  llm.py                    OpenAI-compatible client (llama.cpp / vLLM); disabled unless CHRONICLE_LLM_BASE_URL is set
  graph.py                  LangGraph workflow: triage -> snapshot -> reconcile -> localise -> operational
                            -> (operational failure or evidence gap) assess_operational -> report
                            -> (no violation, no gap) assess_false_alarm -> report
                            -> correlate -> hypothesise -> critic -> adaptive -> prove -> score -> report
  snapshot.py               Builds the per-incident DuckDB snapshot copy (chmod 0444)
  readonly.py               Read-only connection (read_only=True, external access off, config locked)
  evidence.py               Evidence store: every tool call -> id, tool, args, query, ts, sha256
  masking.py                Masks Aadhaar, PAN, GSTIN, mobiles, emails, credentials; scoped pseudonyms keep equality
  whynot.py                 Why-not witness: admissible paths, then each join/WHERE step of the model on one lost row
  tools/__init__.py         Allowlisted read-only tools (contracts, reconcile, profile, runs, logs, git_changes,
                            git_show, iam_audit, refdata_versions, holidays, sql)
api/app.py                  FastAPI: run scenarios, list incidents, fetch reports and proof files
api/static/index.html       One page: incident, evidence chain, proof test
scripts/run_scenario.py     Run one scenario end to end and print the verdict
bench/run_benchmark.py      Random unseen fault combinations scored against ground truth -> bench/RESULTS_latest.md (generated)
tests/                      Guarantee and unit tests (read-only, isolation, evidence, masking, hero, API)
```

## The investigated platform

Batches are IST days. For each batch date:

1. A source system lands shipment status events as JSONL under
   `runtime/landing/<batch_date>/<region>/part-NNN.jsonl` plus `manifest.json` (control totals).
2. `ingest.py` (from the pipeline git repo) reads the landing zone, checks the simulated IAM grants,
   and writes events to `raw.ingested_events` in chunks with retry on transient write errors.
   It writes JSON log lines to `runtime/logs/<run_id>.jsonl`.
3. `dbt run --vars batch_date` builds:
   - `stg_shipment_events` (view, one-to-one with raw.ingested_events)
   - `rej_shipment_events` (view, events with malformed PIN codes)
   - `int_shipment_events_valid` (view, drops TEST events, joins the PIN directory)
   - `fct_shipment_events` (incremental per batch, partitioned by IST event date)
4. `ops.pipeline_runs` records run id, batch date, git sha, config version, rows in/out, retries.

Each dbt model declares its event-id contract under `meta.chronicle`:

```yaml
meta:
  chronicle:
    event_key: event_id
    upstream: stg_shipment_events
    cardinality: one_to_one          # or fan_out
    filters: ["status = 'TEST'"]     # declared legitimate filters (SQL predicates on upstream)
    rejections: [rej_shipment_events] # declared rejection models
```

The ingest boundary (landing -> raw.ingested_events) has the same contract, declared in
`config.yaml` under `contracts.ingest`.

## Report schema (what the investigator emits; the UI and benchmark read this)

```json
{
  "incident_id": "INC-20261220-hero",
  "scenario": "hero",
  "alert": {"name": "...", "dataset": "fct_shipment_events", "batch_date": "2026-12-20", "message": "..."},
  "verdict": "incident | false_alarm | insufficient_evidence",
  "summary": "one paragraph",
  "findings": [
    {"boundary": "landing -> raw.ingested_events", "stage": "ingest", "missing": 300,
     "duplicated": 300, "extra": 0, "first_violated": true, "evidence": ["ev-0005"]}
  ],
  "root_causes": [
    {"id": "H1", "category": "retry_replay_bug", "stage": "ingest", "statement": "...",
     "confidence": 0.93, "supporting": ["ev-..."], "contradicting": [],
     "critic": [{"check": "<schema check identifier>", "name": "evidence validity", "result": "pass|fail", "detail": "...", "evidence": "ev-..."}],
     "proof": {"reproduced": true, "sql": "...", "sql_result": "...", "test_path": "proofs/INC-.../test_proof.py",
               "command": "pytest proofs/INC-.../test_proof.py", "detail": "..."},
     "limitations": []}
  ],
  "rejected_hypotheses": [{"id": "H2", "category": "...", "statement": "...", "reason": "...", "critic": []}],
  "evidence": [{"id": "ev-0001", "tool": "sql", "args": {}, "query": "...", "ts": "...", "sha256": "...", "summary": "..."}],
  "stats": {"tool_calls": 0, "llm_calls": 0, "llm_tokens": {"prompt": 0, "completion": 0}, "latency_s": 0.0,
            "planner": "deterministic|llm:<model>", "evidence_records": 0}
}
```

## Guarantees

- Read-only: the investigator only ever opens a snapshot copy, through `duckdb.connect(read_only=True)`
  with `enable_external_access=false` and `lock_configuration=true`. Tools are allowlisted.
  `tests/test_readonly.py` proves INSERT, CREATE, COPY, ATTACH and file reads fail.
- Isolation: `investigator` installs an import guard that refuses `chronicle_platform.faults`;
  `tests/test_isolation.py` checks this and scans the source.
- Evidence: a claim that cites an evidence id not in the store is rejected in code.
- Masking: every tool result is masked before it reaches the model or the report.
- Confidence: computed from check results; the model's own confidence is never used.

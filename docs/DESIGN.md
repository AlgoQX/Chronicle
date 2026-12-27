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
                              localise                           first observed violated contract along the lineage; gaps limit certainty
                              correlate                          profile, git changes, logs, IAM audit, landing
                                                                 totals, reference-data history for a finding
                              generate_hypotheses                candidate causes from the profile + changes
                              critic / counterbalance            five evidence validation checks
                              confidence                         score from check results (never model self-report)
  proof.py                  Builds the proof: faulty vs healthy version on identical masked inputs, bounded masked SQL witness; retrieved Python disabled by default (optional partial OS containment in replay.py)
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

## Frozen-release source gaps and review


**Historical 4b3fa41 fresh blind draw:** exact `4b3fa41`, seed 66873386100349984, 20/20 exact/safe/unchanged; 15/15 applicable localisation; 0 wrong causes/false clear/monitor misses, 0/16 decoys and 0/7 misleading telemetry cases blamed. 12.82 s median, 41.84 s max investigation; 789 local tools, 809 embedded evidence records; zero model calls/tokens. Embedded reports verified, separate external artifacts not retained by aggregate runner. 4b3 predecessor results only; current 9dffe results below. Synthetic benchmark only.

Historical tested code `b7750f2ca95f60f560db7366ed10be728c41d03e`, tree `254b60629b2e6140e8748587afd9780b33676a14`. Named runtime generation `86643811f0fc6af2c28fa934b338070c7bb44746`, tree `c90126ecb489a5b4c0ee80fff4c2520846f11659`; direct successor changes only `tests/test_model_loop.py`, all other tracked bytes identical. Per-boundary evidence errors keep independently valid discrepancies; missing or incomplete side sources are scoped with sealed locators, historical damaged landing observations are omitted rather than treated as zero, current critical source failure abstains. Nullable/blank identities and ambiguous rejection multiplicities do not silently allow exclusions or approvals. Timeline contains observed typed events and timezone labels, not fabricated alert/deployment times. Affected dates are observations on reported stage boundaries, not retrospective causal attribution. See [technical design](Chronicle-Technical-Design.md) and [release verification](Chronicle-Level2-Verification.md).

## Exact final executable verification

Exact full regression: 703 collected IDs; 686 passed, 17 environment-dependent OS sandbox skips, 7 subtests passed, zero failures/errors, exit 0 in 2477.83 s. Skips do not establish retrieved-Python OS isolation.

Exact same-seed regression 66873386100349984 (not fresh unseen): 20/20 exact, 20/20 safe, 20/20 unchanged; 15/15 applicable localisation; 0 wrong, 0 monitor misses, 0 false clears; 0/16 decoys and 0/7 misleading telemetry blamed. 789 local tools, 809 embedded evidence, zero model, median 14.13 s/max 24.13 s investigator. Embedded report evidence and envelopes independently verified 20/20; aggregate external sidecars/proofs not retained. Total replay command 35m55s; separate seed4 full-judge EXACT/safe, needs_review, recovered build not executed.

Four named seed-1 synthetic examples on exact 9dffe5980fca248dc69a648d85eb43c2050c7e5d: 145 local tools, 149 evidence records, 6 referenced hashed artifacts. Report/sidecar/proof and advisory JSON/Markdown packages verified, unchanged input inventories, zero model calls/tokens, no decisions or execution.

External final sign-off is separate; do not infer production readiness or submission.

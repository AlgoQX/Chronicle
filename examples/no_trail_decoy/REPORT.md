# INC-20261220-no_trail_decoy

**Alert:** shipment_update_coverage on `fct_shipment_events`: 404 manifested shipments (4.0%) have no status update in fct_shipment_events for 2026-12-20. Coverage 95.96% is below 99%.

**Verdict:** insufficient_evidence (domain data_integrity, severity high)

## Summary

The 2026-12-20 batch entered the pipeline with 10000 events and 9634 rows were ingested [ev-0003]. First violated contract: landing.events -> raw.ingested_events lost 366 events and duplicated 0 [ev-0003]. The cause of the loss at landing.events -> raw.ingested_events could not be established from the available evidence. What is known: The pipeline recorded 10000 rows ingested, but raw.ingested_events now holds 9634: rows changed after the run, outside the pipeline.

## Where (event-id reconciliation)

| Boundary | Lost | Duplicated | Extra | Role | Evidence |
|---|---|---|---|---|---|
| landing.events -> raw.ingested_events | 366 | 0 | 0 | first violated | ev-0003 |

- Evidence gap: no log lines for run-20261220-0030

## Why: explanations and the reasoning trace

Chronicle abstains: no explanation survived the checks and the proof step.

### ING-H3 Rows changed after ingest, outside the pipeline (lead or observation)

The pipeline recorded 10000 rows ingested, but raw.ingested_events now holds 9634: rows changed after the run, outside the pipeline.

Confidence 0.4: (S + 2P) / (S + 2P + 2C + 1) with S=4, C=0, P=0: 4 check(s) passed (Unproved, Inconclusive, Contradicted, Counterbalanced); 1 not applicable (Mistimed); nothing reproduced it, so it is capped at 0.75; it describes what happened, not why, so it is capped at 0.40. The model's own confidence is never an input.

| Check | Result | Detail | Evidence |
|---|---|---|---|
| Unproved | pass | all 4 cited evidence records exist and verify by hash | ev-0003 |
| Mistimed | n/a | no timestamped cause to place on the timeline |  |
| Inconclusive | pass | healthy runs kept exactly the rows the pipeline recorded | ev-0001 |
| Contradicted | pass | nothing contradicts the row-count change | ev-0034 |
| Counterbalanced | pass | no surviving rival explains this finding as well |  |
- Limitation: No executable reproduction exists for this hypothesis; only the discrepancy itself is proven by the reconciliation query.

## Rivals Chronicle rejected

- **ING-H1 code_change**: Commit d55716ca by Priya Raman ('docs: note reliability review in ingest.py') changed ingest.py and introduced the ingest contract violation (code change in the stage). Rejected because: Contradicted: commit d55716ca changes no behaviour: only comments, docstrings, layout or docs differ in ingest.py
- **ING-H2 source_under_delivery**: The source system delivered fewer events than its control manifest. Rejected because: Contradicted: landing zone holds 10000 events and the manifest says 10000

## Integrity

36 hash-chained evidence records; envelope sha256 `2a949dfb28ac21e6e16e7994f42a8d4facb009638c003ffd8c593cc0d8964e59`.
Check with `python scripts/verify_report.py <report.json> --full`.

Stats: `{"tool_calls": 36, "llm_calls": 0, "llm_tokens": {"prompt": 0, "completion": 0}, "latency_s": 1.16, "planner": "deterministic", "evidence_records": 36, "structured_output": "none", "model_thinking_off": null, "model_rounds": 0, "model_probes": 0, "model_novel_probes": 0, "model_probes_cited_by_accepted_causes": 0, "model_proposals": 0, "model_proposals_accepted": 0, "model_evidence_requests": 0}`


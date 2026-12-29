# INC-20261220-no_trail_decoy

**Alert:** shipment_update_coverage on `fct_shipment_events`: 404 manifested shipments (4.0%) have no status update in fct_shipment_events for 2026-12-20. Coverage 95.96% is below 99%.

**Verdict:** insufficient_evidence (domain data_integrity, severity high)

## Summary

The 2026-12-20 batch entered the pipeline with 10000 events and 9634 rows were ingested [ev-0004]. First violated contract: landing.events -> raw.ingested_events lost 366 events and duplicated 0; partial multiplicity loss 0, unexpected identities 0; unaccountable rows upstream NULL 0, blank 0, downstream NULL 0, blank 0; rejection NULL 0, blank 0, rogue 0, over-count 0, partial-count 0 identities [ev-0004]. The cause of the contract discrepancy at landing.events -> raw.ingested_events could not be established from the available evidence. What is known: The pipeline recorded 10000 rows ingested, but raw.ingested_events now holds 9634: rows changed after the run, outside the pipeline.

## Timeline (recorded observations)

Offset-aware observations are normalized to UTC; timezone-unknown and unavailable times are separate.

| Time | Basis | Event / context | Evidence |
|---|---|---|---|
| `2026-12-20T06:35:00+00:00` | `explicit_offset` | `{"kind": "git_author_time", "commit": "d55716ca774c4bfe8dbd663e6d0dfcfd01a3eb41", "observation": "Git metadata, not deployment time"}` | `["ev-0028"]` |
| `2026-12-20T06:35:00+00:00` | `explicit_offset` | `{"kind": "git_committer_time", "commit": "d55716ca774c4bfe8dbd663e6d0dfcfd01a3eb41", "observation": "Git metadata, not deployment time"}` | `["ev-0028"]` |
| `2026-12-27T12:49:20.451000+00:00` | `explicit_offset` | `{"kind": "alert_received", "alert_name": "shipment_update_coverage", "observation": "investigator intake, not alert occurrence"}` | `["ev-0001"]` |
| `2026-12-20T19:00:00` | `timezone_unknown` | `{"kind": "run_started", "run_id": "run-20261220-0030", "recorded_status": "success", "git_sha": "d55716ca774c4bfe8dbd663e6d0dfcfd01a3eb41"}` | `["ev-0002"]` |
| `2026-12-20T19:00:08` | `timezone_unknown` | `{"kind": "run_finished", "run_id": "run-20261220-0030", "recorded_status": "success", "git_sha": "d55716ca774c4bfe8dbd663e6d0dfcfd01a3eb41"}` | `["ev-0002"]` |
| Time unavailable | `unavailable` | `{"kind": "alert_occurrence", "alert_name": "shipment_update_coverage", "observation": "source alert occurrence time, if supplied"}` | `["ev-0001"]` |

## Affected dates (observed violations and identity gaps)

Dates are observed in captured evidence; historical causation and unobserved dates are not established.

- `2026-12-20`: `["ev-0004"]`

## Where (event-id reconciliation)

| Boundary | Lost | Duplicated | Partial loss | Extra | Role | Evidence |
|---|---|---|---|---|---|---|
| landing.events -> raw.ingested_events | 366 | 0 | 0 | 0 | first violated | ev-0004 |

- Evidence gap: no log lines for run-20261220-0030

## Why: explanations and the reasoning trace

Chronicle abstains: no explanation survived the checks and the proof step.

### ING-H3 Rows changed after ingest, outside the pipeline (lead or observation)

The pipeline recorded 10000 rows ingested, but raw.ingested_events now holds 9634: rows changed after the run, outside the pipeline.

Confidence 0.4: (S + 2P) / (S + 2P + 2C + 1) with S=4, C=0, P=0: 4 check(s) passed (Unproved, Inconclusive, Contradicted, Counterbalanced); 1 not applicable (Mistimed); nothing reproduced it, so it is capped at 0.75; it describes what happened, not why, so it is capped at 0.40. The model's own confidence is never an input.

| Check | Result | Detail | Evidence |
|---|---|---|---|
| Unproved | pass | all 4 cited evidence records exist and verify by hash | ev-0004 |
| Mistimed | n/a | no timestamped cause to place on the timeline |  |
| Inconclusive | pass | healthy runs kept exactly the rows the pipeline recorded | ev-0002 |
| Contradicted | pass | nothing contradicts the row-count change | ev-0035 |
| Counterbalanced | pass | no surviving rival explains this finding as well |  |
- Limitation: No executable reproduction exists for this hypothesis; only the discrepancy itself is proven by the reconciliation query.

## Rivals Chronicle rejected

- **ING-H1 code_change**: Commit d55716ca by Priya Raman ('docs: note reliability review in ingest.py') changed ingest.py and introduced the ingest contract violation (code change in the stage). Rejected because: Contradicted: commit d55716ca changes no behaviour: only comments, docstrings, layout or docs differ in ingest.py
- **ING-H2 source_under_delivery**: The source system delivered fewer events than its control manifest. Rejected because: Contradicted: landing zone holds 10000 events and the manifest says 10000

## Integrity

37 hash-chained evidence records; envelope sha256 `37dd6f0532a6d00172f2f4c1f43dd4b43343a7f18db96a00f7c822c855312ec0`.
Check with `python scripts/verify_report.py <report.json> --full`.

Stats: `{"tool_calls": 36, "llm_calls": 0, "llm_tokens": {"prompt": 0, "completion": 0}, "llm_logical_calls": 0, "llm_transport_calls": 0, "llm_usage_missing_attempts": 0, "latency_s": 14.48, "planner": "deterministic", "evidence_records": 37, "structured_output": "none", "model_thinking_off": null, "model_rounds": 0, "model_probes": 0, "model_novel_probes": 0, "model_probes_cited_by_accepted_causes": 0, "model_proposals": 0, "model_proposals_accepted": 0, "model_evidence_requests": 0}`


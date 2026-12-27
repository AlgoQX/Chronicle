# INC-20261220-novel_stg

**Alert:** shipment_update_coverage on `fct_shipment_events`: 4991 manifested shipments (49.9%) have no status update in fct_shipment_events for 2026-12-20. Coverage 50.09% is below 99%.

**Verdict:** incident (domain data_integrity, severity critical)

## Summary

The 2026-12-20 batch entered the pipeline with 10000 events and 10000 rows were ingested [ev-0004]. First violated contract: raw.ingested_events -> main.stg_shipment_events lost 4971 events and duplicated 0; partial multiplicity loss 0, unexpected identities 0; unaccountable rows upstream NULL 0, blank 0, downstream NULL 0, blank 0; rejection NULL 0, blank 0, rogue 0, over-count 0, partial-count 0 identities [ev-0005]. Cause (83%): Commit 8ef4d4fc by Vikram Rao ('stg: cut staging volume for the warehouse cost review') changed dbt/models/stg_shipment_events.sql and introduced the stg_shipment_events contract violation (code change in the stage). A sandboxed test reproduces it.

## Timeline (recorded observations)

Offset-aware observations are normalized to UTC; timezone-unknown and unavailable times are separate.

| Time | Basis | Event / context | Evidence |
|---|---|---|---|
| `2026-12-20T07:55:00+00:00` | `explicit_offset` | `{"kind": "git_author_time", "commit": "8ef4d4fcdae01b2ede4275384604f852abda5c7d", "observation": "Git metadata, not deployment time"}` | `["ev-0028"]` |
| `2026-12-20T07:55:00+00:00` | `explicit_offset` | `{"kind": "git_committer_time", "commit": "8ef4d4fcdae01b2ede4275384604f852abda5c7d", "observation": "Git metadata, not deployment time"}` | `["ev-0028"]` |
| `2026-12-20T19:00:02+00:00` | `explicit_offset` | `{"kind": "run_log", "run_id": "run-20261220-0030", "event": "run_started", "stage": "ingest", "level": "info"}` | `["ev-0025"]` |
| `2026-12-20T19:00:08+00:00` | `explicit_offset` | `{"kind": "run_log", "run_id": "run-20261220-0030", "event": "dbt_run", "stage": "ingest", "level": "info"}` | `["ev-0025"]` |
| `2026-12-27T12:46:28.320000+00:00` | `explicit_offset` | `{"kind": "alert_received", "alert_name": "shipment_update_coverage", "observation": "investigator intake, not alert occurrence"}` | `["ev-0001"]` |
| `2026-12-20T19:00:00` | `timezone_unknown` | `{"kind": "run_started", "run_id": "run-20261220-0030", "recorded_status": "success", "git_sha": "8ef4d4fcdae01b2ede4275384604f852abda5c7d"}` | `["ev-0002"]` |
| `2026-12-20T19:00:08` | `timezone_unknown` | `{"kind": "run_finished", "run_id": "run-20261220-0030", "recorded_status": "success", "git_sha": "8ef4d4fcdae01b2ede4275384604f852abda5c7d"}` | `["ev-0002"]` |
| Time unavailable | `unavailable` | `{"kind": "alert_occurrence", "alert_name": "shipment_update_coverage", "observation": "source alert occurrence time, if supplied"}` | `["ev-0001"]` |

## Affected dates (observed violations and identity gaps)

Dates are observed in captured evidence; historical causation and unobserved dates are not established.

- `2026-12-17`: `["ev-0010"]`
- `2026-12-18`: `["ev-0015"]`
- `2026-12-19`: `["ev-0020"]`
- `2026-12-20`: `["ev-0005"]`

## Causal chain (evidence-linked claims)

- `{"stage": "stg_shipment_events", "claim": "Commit 8ef4d4fc by Vikram Rao ('stg: cut staging volume for the warehouse cost review') changed dbt/models/stg_shipment_events.sql and introduced the stg_shipment_events contract violation (code change in the stage).", "evidence": ["ev-0005", "ev-0027", "ev-0028", "ev-0031", "ev-0032"], "reproduced": true, "role": "cause"}`

## Where (event-id reconciliation)

| Boundary | Lost | Duplicated | Partial loss | Extra | Role | Evidence |
|---|---|---|---|---|---|---|
| raw.ingested_events -> main.stg_shipment_events | 4971 | 0 | 0 | 0 | first violated | ev-0005 |

- Evidence gap: no fully reconciled run in the previous 7 days to compare against

## Why: explanations and the reasoning trace

### STG-H1 Code change in the stage (cause)

Commit 8ef4d4fc by Vikram Rao ('stg: cut staging volume for the warehouse cost review') changed dbt/models/stg_shipment_events.sql and introduced the stg_shipment_events contract violation (code change in the stage).

Confidence 0.83: (S + 2P) / (S + 2P + 2C + 1) with S=3, C=0, P=1: 3 check(s) passed (Unproved, Mistimed, Counterbalanced); 2 not applicable (Inconclusive, Contradicted); a sandboxed replay reproduced the exact defect with a healthy control. The model's own confidence is never an input.

| Check | Result | Detail | Evidence |
|---|---|---|---|
| Unproved | pass | all 3 cited evidence records exist and verify by hash | ev-0005 |
| Mistimed | pass | commit 8ef4d4fc is reachable from failing run run-20261220-0030 and absent from previous recorded run (not verified healthy) run-20261219-0030; deployment SHAs establish the observed window, not author timestamps | ev-0031 |
| Inconclusive | n/a | no fully reconciled healthy deployment with conclusive ancestry to compare | ev-0002 |
| Contradicted | n/a | the change has no specific prediction to test |  |
| Counterbalanced | pass | no rival explanation survived the checks |  |

Proof: causal_replay, reproduced=True, scope sample, expected {'lost': 30, 'duplicated': 0, 'partial': 0, 'extra': 0}, faulty {'lost': 30, 'duplicated': 0, 'partial': 0, 'extra': 0}, control {'lost': 0, 'duplicated': 0, 'partial': 0, 'extra': 0}.
- `proofs/INC-20261220-novel_stg/STG-H1_test_proof.py` sha256 `8de8a373c0d7588bc13f286db63027bd9e006d9d9d31270a169917def3817455`
- `proofs/INC-20261220-novel_stg/STG-H1_bundle.json` sha256 `9d63c06d07ad4da69647142c0b84d9920082a6d536d8a7e665a670d22f9329f4`
- `proofs/INC-20261220-novel_stg/STG-H1_discrepancy.sql` sha256 `06afb05e03b5c079ceab52ef3d9a0731a28c3a8b9c0b347a311cc065a1be218a`

## Integrity

39 hash-chained evidence records; envelope sha256 `24d74280b4c7e6c8bf74977698fdd7d972f6aa0d05b48b7b9927fd5ad2b85a64`.
Check with `python scripts/verify_report.py <report.json> --full`.

Stats: `{"tool_calls": 38, "llm_calls": 0, "llm_tokens": {"prompt": 0, "completion": 0}, "llm_logical_calls": 0, "llm_transport_calls": 0, "llm_usage_missing_attempts": 0, "latency_s": 15.03, "planner": "deterministic", "evidence_records": 39, "structured_output": "none", "model_thinking_off": null, "model_rounds": 0, "model_probes": 0, "model_novel_probes": 0, "model_probes_cited_by_accepted_causes": 0, "model_proposals": 0, "model_proposals_accepted": 0, "model_evidence_requests": 0}`


# INC-20261220-novel_stg

**Alert:** shipment_update_coverage on `fct_shipment_events`: 4991 manifested shipments (49.9%) have no status update in fct_shipment_events for 2026-12-20. Coverage 50.09% is below 99%.

**Verdict:** incident (domain data_integrity, severity critical)

## Summary

The 2026-12-20 batch entered the pipeline with 10000 events and 10000 rows were ingested [ev-0003]. First violated contract: raw.ingested_events -> main.stg_shipment_events lost 4971 events and duplicated 0 [ev-0004]. Cause (86%): Commit 8ef4d4fc by Vikram Rao ('stg: cut staging volume for the warehouse cost review') changed dbt/models/stg_shipment_events.sql and introduced the stg_shipment_events contract violation (code change in the stage). A sandboxed test reproduces it.

## Where (event-id reconciliation)

| Boundary | Lost | Duplicated | Extra | Role | Evidence |
|---|---|---|---|---|---|
| raw.ingested_events -> main.stg_shipment_events | 4971 | 0 | 0 | first violated | ev-0004 |

- Evidence gap: no fully reconciled run in the previous 7 days to compare against

## Why: explanations and the reasoning trace

### STG-H1 Code change in the stage (cause)

Commit 8ef4d4fc by Vikram Rao ('stg: cut staging volume for the warehouse cost review') changed dbt/models/stg_shipment_events.sql and introduced the stg_shipment_events contract violation (code change in the stage).

Confidence 0.86: (S + 2P) / (S + 2P + 2C + 1) with S=4, C=0, P=1: 4 check(s) passed (Unproved, Mistimed, Inconclusive, Counterbalanced); 1 not applicable (Contradicted); a sandboxed replay reproduced the exact defect with a healthy control. The model's own confidence is never an input.

| Check | Result | Detail | Evidence |
|---|---|---|---|
| Unproved | pass | all 3 cited evidence records exist and verify by hash | ev-0004 |
| Mistimed | pass | cause at 2026-12-20 13:25 IST, after the last healthy run (00:30 IST Dec 20) and before the failing run (00:30 IST Dec 21) | ev-0027 |
| Inconclusive | pass | no run reconciles (the stage rewrites history), but the previous run executed an earlier sha without this change | ev-0001 |
| Contradicted | n/a | the change has no specific prediction to test |  |
| Counterbalanced | pass | no rival explanation survived the checks |  |

Proof: causal_replay, reproduced=True, scope sample, expected {'lost': 30, 'duplicated': 0, 'partial': 0, 'extra': 0}, faulty {'lost': 30, 'duplicated': 0, 'partial': 0, 'extra': 0}, control {'lost': 0, 'duplicated': 0, 'partial': 0, 'extra': 0}.
- `proofs/INC-20261220-novel_stg/STG-H1_test_proof.py` sha256 `d045ffbb484121dc7319bfc58cf301bcd32d4f280bc0bdab57979922f76c73bc`
- `proofs/INC-20261220-novel_stg/STG-H1_bundle.json` sha256 `dc2c8e0fb446bc49bcca20a36173a006b0c66fbdb4ff7c8c445863b2b802de33`
- `proofs/INC-20261220-novel_stg/STG-H1_discrepancy.sql` sha256 `68a9eb33fdd57734467d6292fbc747a23314ca6278ce8a8c65dc6637cd9cae29`

## Integrity

36 hash-chained evidence records; envelope sha256 `ad70c93988cc73cac92147c96834c3174a2c0953d4cfa86450853cae75bfac18`.
Check with `python scripts/verify_report.py <report.json> --full`.

Stats: `{"tool_calls": 36, "llm_calls": 0, "llm_tokens": {"prompt": 0, "completion": 0}, "latency_s": 1.45, "planner": "deterministic", "evidence_records": 36, "structured_output": "none", "model_thinking_off": null, "model_rounds": 0, "model_probes": 0, "model_novel_probes": 0, "model_probes_cited_by_accepted_causes": 0, "model_proposals": 0, "model_proposals_accepted": 0, "model_evidence_requests": 0}`


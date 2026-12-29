# INC-20261108-diwali

**Alert:** volume_anomaly on `fct_shipment_events`: Shipment event volume for 2026-11-08 is 2.6x the trailing 7-day average (26000 vs 10000).

**Verdict:** false_alarm (domain volume, severity info)

## Summary

False alarm. Every one of the 26000 events in the 2026-11-08 batch is accounted for at all 5 stage boundaries [ev-0003], [ev-0004], [ev-0005], [ev-0006], [ev-0007]. The volume anomaly reflects real traffic around Diwali, Govardhan Puja [ev-0025], not data loss.


## Why: explanations and the reasoning trace

### FA-H1 Festive traffic spike (cause)

The signal is genuine demand around Diwali, Govardhan Puja; no event-id contract is violated.

Confidence 0.9: False-alarm heuristic, separate from the cause score: 0.6 plus 0.1 per passed check (3 passed), at most 0.95. Not a calibrated probability.

| Check | Result | Detail | Evidence |
|---|---|---|---|
| Unproved | pass | 6 cited records verified | ev-0003 |
| Contradicted | pass | all boundaries reconcile with zero missing, duplicated or extra events | ev-0007 |
| Mistimed | pass | Diwali on 2026-11-08 coincides with the spike | ev-0025 |

## Integrity

25 hash-chained evidence records; envelope sha256 `3f1776db365585666c44690b6f6ccb59d8392215a0a7dadceb53ddadbf4ec170`.
Check with `python scripts/verify_report.py <report.json> --full`.

Stats: `{"tool_calls": 25, "llm_calls": 0, "llm_tokens": {"prompt": 0, "completion": 0}, "latency_s": 1.29, "planner": "deterministic", "evidence_records": 25, "structured_output": "none", "model_thinking_off": null, "model_rounds": 0, "model_probes": 0, "model_novel_probes": 0, "model_probes_cited_by_accepted_causes": 0, "model_proposals": 0, "model_proposals_accepted": 0, "model_evidence_requests": 0}`


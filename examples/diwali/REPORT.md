# INC-20261108-diwali

**Alert:** volume_anomaly on `fct_shipment_events`: Shipment event volume for 2026-11-08 is 2.6x the trailing 7-day average (26000 vs 10000).

**Verdict:** false_alarm (domain volume, severity info)

## Summary

False alarm. Every one of the 26000 events in the 2026-11-08 batch is accounted for at all 5 stage boundaries [ev-0004], [ev-0005], [ev-0006], [ev-0007], [ev-0008]. The independently verified volume spike (26000 versus trailing average 10000) [ev-0024] [ev-0002] around Diwali, Govardhan Puja [ev-0026] does not show data loss. The calendar is context, not proof of demand causality.

## Timeline (recorded observations)

Offset-aware observations are normalized to UTC; timezone-unknown and unavailable times are separate.

| Time | Basis | Event / context | Evidence |
|---|---|---|---|
| `2026-11-08T19:00:02+00:00` | `explicit_offset` | `{"kind": "run_log", "run_id": "run-20261108-0030", "event": "run_started", "stage": "ingest", "level": "info"}` | `["ev-0025"]` |
| `2026-11-08T19:00:08+00:00` | `explicit_offset` | `{"kind": "run_log", "run_id": "run-20261108-0030", "event": "dbt_run", "stage": "ingest", "level": "info"}` | `["ev-0025"]` |
| `2026-12-27T12:51:20.312000+00:00` | `explicit_offset` | `{"kind": "alert_received", "alert_name": "volume_anomaly", "observation": "investigator intake, not alert occurrence"}` | `["ev-0001"]` |
| `2026-11-08T19:00:00` | `timezone_unknown` | `{"kind": "run_started", "run_id": "run-20261108-0030", "recorded_status": "success", "git_sha": "31afdd4904d0ddc77e17480d4bcf068bc8c75372"}` | `["ev-0002"]` |
| `2026-11-08T19:00:08` | `timezone_unknown` | `{"kind": "run_finished", "run_id": "run-20261108-0030", "recorded_status": "success", "git_sha": "31afdd4904d0ddc77e17480d4bcf068bc8c75372"}` | `["ev-0002"]` |
| Time unavailable | `unavailable` | `{"kind": "alert_occurrence", "alert_name": "volume_anomaly", "observation": "source alert occurrence time, if supplied"}` | `["ev-0001"]` |


## Why: explanations and the reasoning trace

### FA-H1 Festive traffic spike (cause)

The observed volume spike around Diwali, Govardhan Puja exceeds its threshold; no event-id contract is violated.

Confidence 0.9: False-alarm heuristic, separate from the cause score: 0.6 plus 0.1 per passed check (3 passed), at most 0.95. Not a calibrated probability.

| Check | Result | Detail | Evidence |
|---|---|---|---|
| Unproved | pass | 8 cited records verified | ev-0004 |
| Contradicted | pass | all boundaries reconcile with zero missing, duplicated or extra events | ev-0008 |
| Mistimed | pass | Diwali on 2026-11-08 coincides with the spike | ev-0026 |

## Integrity

26 hash-chained evidence records; envelope sha256 `d1a81b19d35364e7a5386eef41051846a309e2ae3ac3d3d2affb0944fa6d6db9`.
Check with `python scripts/verify_report.py <report.json> --full`.

Stats: `{"tool_calls": 25, "llm_calls": 0, "llm_tokens": {"prompt": 0, "completion": 0}, "llm_logical_calls": 0, "llm_transport_calls": 0, "llm_usage_missing_attempts": 0, "latency_s": 14.14, "planner": "deterministic", "evidence_records": 26, "structured_output": "none", "model_thinking_off": null, "model_rounds": 0, "model_probes": 0, "model_novel_probes": 0, "model_probes_cited_by_accepted_causes": 0, "model_proposals": 0, "model_proposals_accepted": 0, "model_evidence_requests": 0}`


# INC-20261220-hero

**Alert:** shipment_update_coverage on `fct_shipment_events`: 339 manifested shipments (3.4%) have no status update in fct_shipment_events for 2026-12-20. Coverage 96.61% is below 99%.

**Verdict:** incident (domain data_integrity, severity critical)

## Summary

The 2026-12-20 batch entered the pipeline with 10000 events and 10000 rows were ingested [ev-0004]. First violated contract: landing.events -> raw.ingested_events lost 300 events and duplicated 300; partial multiplicity loss 0, unexpected identities 0; unaccountable rows upstream NULL 0, blank 0, downstream NULL 0, blank 0; rejection NULL 0, blank 0, rogue 0, over-count 0, partial-count 0 identities [ev-0004]. Cause (75%): Commit d48df5aa by Karthik Subramanian ('ingest: resume from last committed checkpoint on retry (faster recovery)') changed ingest.py and introduced the ingest contract violation (retry path replays the wrong chunk).

## Timeline (recorded observations)

Offset-aware observations are normalized to UTC; timezone-unknown and unavailable times are separate.

| Time | Basis | Event / context | Evidence |
|---|---|---|---|
| `2026-12-20T08:40:00+00:00` | `explicit_offset` | `{"kind": "git_author_time", "commit": "d48df5aab28192b6db2bb04410f94b91891436d8", "observation": "Git metadata, not deployment time"}` | `["ev-0028"]` |
| `2026-12-20T08:40:00+00:00` | `explicit_offset` | `{"kind": "git_committer_time", "commit": "d48df5aab28192b6db2bb04410f94b91891436d8", "observation": "Git metadata, not deployment time"}` | `["ev-0028"]` |
| `2026-12-20T19:00:02+00:00` | `explicit_offset` | `{"kind": "run_log", "run_id": "run-20261220-0030", "event": "run_started", "stage": "ingest", "level": "info"}` | `["ev-0025"]` |
| `2026-12-20T19:00:06+00:00` | `explicit_offset` | `{"kind": "run_log", "run_id": "run-20261220-0030", "event": "retry", "stage": "ingest", "level": "warning"}` | `["ev-0025", "ev-0029"]` |
| `2026-12-20T19:00:10+00:00` | `explicit_offset` | `{"kind": "run_log", "run_id": "run-20261220-0030", "event": "dbt_run", "stage": "ingest", "level": "info"}` | `["ev-0025"]` |
| `2026-12-27T12:44:34.653000+00:00` | `explicit_offset` | `{"kind": "alert_received", "alert_name": "shipment_update_coverage", "observation": "investigator intake, not alert occurrence"}` | `["ev-0001"]` |
| `2026-12-20T19:00:00` | `timezone_unknown` | `{"kind": "run_started", "run_id": "run-20261220-0030", "recorded_status": "success", "git_sha": "d48df5aab28192b6db2bb04410f94b91891436d8"}` | `["ev-0002"]` |
| `2026-12-20T19:00:10` | `timezone_unknown` | `{"kind": "run_finished", "run_id": "run-20261220-0030", "recorded_status": "success", "git_sha": "d48df5aab28192b6db2bb04410f94b91891436d8"}` | `["ev-0002"]` |
| Time unavailable | `unavailable` | `{"kind": "alert_occurrence", "alert_name": "shipment_update_coverage", "observation": "source alert occurrence time, if supplied"}` | `["ev-0001"]` |

## Affected dates (observed violations and identity gaps)

Dates are observed in captured evidence; historical causation and unobserved dates are not established.

- `2026-12-20`: `["ev-0004"]`

## Causal chain (evidence-linked claims)

- `{"stage": "ingest", "claim": "Commit d48df5aa by Karthik Subramanian ('ingest: resume from last committed checkpoint on retry (faster recovery)') changed ingest.py and introduced the ingest contract violation (retry path replays the wrong chunk).", "evidence": ["ev-0004", "ev-0027", "ev-0028", "ev-0029", "ev-0038", "ev-0039"], "reproduced": false, "role": "cause"}`

## Where (event-id reconciliation)

| Boundary | Lost | Duplicated | Partial loss | Extra | Role | Evidence |
|---|---|---|---|---|---|---|
| landing.events -> raw.ingested_events | 300 | 300 | 0 | 0 | first violated | ev-0004 |


## Why: explanations and the reasoning trace

### ING-H1 Retry path replays the wrong chunk (cause)

Commit d48df5aa by Karthik Subramanian ('ingest: resume from last committed checkpoint on retry (faster recovery)') changed ingest.py and introduced the ingest contract violation (retry path replays the wrong chunk).

Confidence 0.75: (S + 2P) / (S + 2P + 2C + 1) with S=5, C=0, P=0: 5 check(s) passed (Unproved, Mistimed, Inconclusive, Contradicted, Counterbalanced); no causal replay was possible, so it is capped at 0.75. The model's own confidence is never an input.

| Check | Result | Detail | Evidence |
|---|---|---|---|
| Unproved | pass | all 4 cited evidence records exist and verify by hash | ev-0004 |
| Mistimed | pass | commit d48df5aa is reachable from failing run run-20261220-0030 and absent from last healthy run run-20261219-0030; deployment SHAs establish the observed window, not author timestamps | ev-0038 |
| Inconclusive | pass | healthy runs retried 2 time(s), always replaying the failed offset; only the failing run replayed a different offset | ev-0030 |
| Contradicted | pass | predicted: the failed chunk (offsets 5400-5699) is lost and the replayed chunk (5100-5399) is duplicated. Observed: 300/300 lost, 300/300 duplicated, 300 duplicates in total | ev-0041 |
| Counterbalanced | pass | no surviving rival explains this finding as well |  |

Proof: discrepancy_only, reproduced=False, scope n/a, expected {'lost': 300, 'duplicated': 300, 'partial': 0, 'extra': 0}, faulty not executed, control not executed.
- `proofs/INC-20261220-hero/ING-H1_test_proof.py` sha256 `feba285eca78c480c634ecdf430c7f367e76e8fd61182ae305082af9f133f103`
- `proofs/INC-20261220-hero/ING-H1_bundle.json` sha256 `22c893e9a999e486c588e2943362e90733e930331176eb22a0f42a0e4661676f`
- `proofs/INC-20261220-hero/ING-H1_discrepancy.sql` sha256 `125790f1b0425adbf75eee4b5e0af5ae832c47b501436cc7974cdadb6fb0ff44`
- Limitation: causal replay unavailable (retrieved Python is not executed by default (set CHRONICLE_PYTHON_REPLAY=sandbox to run it in the namespace sandbox, which is partial containment, not a hardened jail)); retrieved code was not executed

## Rivals Chronicle rejected

- **ING-H2 transient_network**: 1 transient write error(s) during run-20261220-0030 lost the events of the failed chunk. Rejected because: Inconclusive: healthy runs also had 2 transient retries and lost nothing (run-20261217-0030, run-20261219-0030); Contradicted: A plain lost write cannot explain duplicates, extras or partial loss
- **ING-H3 source_under_delivery**: The source system delivered fewer events than its control manifest. Rejected because: Contradicted: landing zone holds 10000 events and the manifest says 10000

## Integrity

47 hash-chained evidence records; envelope sha256 `4bc6007871e5347e60bfc517ec0db9845786bdeaf223a593a662fa689897aaef`.
Check with `python scripts/verify_report.py <report.json> --full`.

Stats: `{"tool_calls": 46, "llm_calls": 0, "llm_tokens": {"prompt": 0, "completion": 0}, "llm_logical_calls": 0, "llm_transport_calls": 0, "llm_usage_missing_attempts": 0, "latency_s": 16.2, "planner": "deterministic", "evidence_records": 47, "structured_output": "none", "model_thinking_off": null, "model_rounds": 0, "model_probes": 0, "model_novel_probes": 0, "model_probes_cited_by_accepted_causes": 0, "model_proposals": 0, "model_proposals_accepted": 0, "model_evidence_requests": 0}`


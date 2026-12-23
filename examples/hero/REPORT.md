# INC-20261220-hero

**Alert:** shipment_update_coverage on `fct_shipment_events`: 339 manifested shipments (3.4%) have no status update in fct_shipment_events for 2026-12-20. Coverage 96.61% is below 99%.

**Verdict:** incident (domain data_integrity, severity critical)

## Summary

The 2026-12-20 batch entered the pipeline with 10000 events and 10000 rows were ingested [ev-0003]. First violated contract: landing.events -> raw.ingested_events lost 300 events and duplicated 300 [ev-0003]. Cause (75%): Commit d48df5aa by Karthik Subramanian ('ingest: resume from last committed checkpoint on retry (faster recovery)') changed ingest.py and introduced the ingest contract violation (retry path replays the wrong chunk).

## Where (event-id reconciliation)

| Boundary | Lost | Duplicated | Extra | Role | Evidence |
|---|---|---|---|---|---|
| landing.events -> raw.ingested_events | 300 | 300 | 0 | first violated | ev-0003 |


## Why: explanations and the reasoning trace

### ING-H1 Retry path replays the wrong chunk (cause)

Commit d48df5aa by Karthik Subramanian ('ingest: resume from last committed checkpoint on retry (faster recovery)') changed ingest.py and introduced the ingest contract violation (retry path replays the wrong chunk).

Confidence 0.75: (S + 2P) / (S + 2P + 2C + 1) with S=5, C=0, P=0: 5 check(s) passed (Unproved, Mistimed, Inconclusive, Contradicted, Counterbalanced); no causal replay was possible, so it is capped at 0.75. The model's own confidence is never an input.

| Check | Result | Detail | Evidence |
|---|---|---|---|
| Unproved | pass | all 4 cited evidence records exist and verify by hash | ev-0003 |
| Mistimed | pass | cause at 2026-12-20 14:10 IST, after the last healthy run (00:30 IST Dec 20) and before the failing run (00:30 IST Dec 21) | ev-0027 |
| Inconclusive | pass | healthy runs retried 2 time(s), always replaying the failed offset; only the failing run replayed a different offset | ev-0029 |
| Contradicted | pass | predicted: the failed chunk (offsets 5400-5699) is lost and the replayed chunk (5100-5399) is duplicated. Observed: 300/300 lost, 300/300 duplicated, 300 duplicates in total | ev-0038 |
| Counterbalanced | pass | no surviving rival explains this finding as well |  |

Proof: discrepancy_only, reproduced=False, scope n/a, expected {'lost': 300, 'duplicated': 300, 'partial': 0, 'extra': 0}, faulty not executed, control not executed.
- `proofs/INC-20261220-hero/ING-H1_test_proof.py` sha256 `2a0cc5ee42ef9615c909352824b3589517e538143eb9d6b84fa720ad1b3e4160`
- `proofs/INC-20261220-hero/ING-H1_bundle.json` sha256 `5adffd36657d09ca8411d1e97a23aba7468017d654d90f9f66441fda5946acba`
- `proofs/INC-20261220-hero/ING-H1_discrepancy.sql` sha256 `40e94b5ba4a848a4693598eabfddf66b7ec3ca1b5b66633c2efd2a924eee1e33`
- Limitation: causal replay unavailable (retrieved Python is not executed by default (set CHRONICLE_PYTHON_REPLAY=sandbox to run it in the namespace sandbox, which is partial containment, not a hardened jail)); retrieved code was not executed

## Rivals Chronicle rejected

- **ING-H2 transient_network**: 1 transient write error(s) during run-20261220-0030 lost the events of the failed chunk. Rejected because: Inconclusive: healthy runs also had 2 transient retries and lost nothing (run-20261217-0030, run-20261219-0030); Contradicted: A plain lost write cannot explain duplicates, extras or partial loss
- **ING-H3 source_under_delivery**: The source system delivered fewer events than its control manifest. Rejected because: Contradicted: landing zone holds 10000 events and the manifest says 10000

## Integrity

44 hash-chained evidence records; envelope sha256 `a23e87d460367f12b931d4d2b8ea488a590526360f672c913a7e3492eabae3d4`.
Check with `python scripts/verify_report.py <report.json> --full`.

Stats: `{"tool_calls": 44, "llm_calls": 0, "llm_tokens": {"prompt": 0, "completion": 0}, "latency_s": 1.19, "planner": "deterministic", "evidence_records": 44, "structured_output": "none", "model_thinking_off": null, "model_rounds": 0, "model_probes": 0, "model_novel_probes": 0, "model_probes_cited_by_accepted_causes": 0, "model_proposals": 0, "model_proposals_accepted": 0, "model_evidence_requests": 0}`


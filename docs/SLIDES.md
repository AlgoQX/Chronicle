# Chronicle: eight-part speaking outline (not the ten-slide deck)


This independent eight-part speaking outline is not the ten-slide presentation or a submission receipt. Frozen verification below is separate from deck-link approval. Historical deterministic investigator
results are documented in `bench/server_validation/README.md`.

---

## 1. Green dashboards, broken data

On slide:
- Pipelines finish, row counts match, every dashboard is green. The business data is still wrong.
- An LLM can read the logs and give a plausible cause. Nobody can check it.
- The alert says something is off; Chronicle says which stage, why, and proves it.

Speaker notes:
Observability tells you whether the platform is running, not whether the data it produced is
correct. When a business check does fire, the on-call engineer still has to find the stage and the
cause by hand. An LLM explanation can be right or wrong, and it gives no way to tell which.
Chronicle builds on the Level 1 entry for the Self-Healing Platform track: from one abnormal
signal to a located, explained and proven cause when evidence allows, followed by an advisory,
human-gated remediation review.

---

## 2. 10,000 in, 10,000 out

On slide:
- Indian shipment pipeline, batch of Dec 20: 10,000 events landed, 10,000 rows ingested.
- Ingest row-count check green, freshness green, dbt run succeeded.
- Shipment coverage alert: 96.6% of manifested shipments have a status update (threshold 99%).
- Chronicle: 300 events lost and 300 duplicated at ingest. The counts cancel out.

Speaker notes:
This is the FedEx-style failure from the brief. Counting rows can't see it, because one chunk went
missing and another was written twice. The only thing that noticed was an independent
business-integrity check: 339 manifested shipments had no status update. That alert is all Chronicle
receives. It finds the equal-count corruption by comparing event ids, not totals.

---

## 3. The accounting principle

On slide:
- Double-entry for events: every event id that enters a stage must be settled.
- Settled means: output row, declared filter or declared rejection. Fan-out and pending are in the
  contract format but not implemented in this prototype.
- Anything else (missing, duplicated, extra) is a discrepancy.
- Filters and rejections are declared in the contract, so normal transforms are not flagged.

Speaker notes:
Each dbt model carries its contract under `meta.chronicle`: upstream, event key, cardinality, filters
such as `status = 'TEST'`, and rejection models such as `rej_shipment_events`. Ingest has the same
contract in `config.yaml`. Reconciliation is an anti-join per boundary that subtracts declared
filters and rejections first. In the hero batch the validation stage takes 10,000 in and puts
9,960 out: 24 TEST events filtered, 16 malformed PINs rejected, zero missing. Without declared
contracts, those 40 would look like loss. In this build every demo stage is one-to-one; fan-out and pending are in the
contract format but not used by the demo pipeline.

---

## 4. Architecture

On slide:
- LangGraph flow: triage, snapshot, reconcile, localise, operational checks, correlate, hypothesise,
  critic, adaptive model loop, prove, score, report.
- Deterministic engine decides: reconciliation, localisation, the critic, confidence.
- The model (optional) picks one strict-JSON action per round: probe, propose, request evidence,
  stop or abstain. It never sets the verdict or the score.
- Evidence store: every tool call gets an id, query, timestamp and SHA-256; uncited or internally inconsistent
  evidence is rejected in code; the unsigned chain is not tamper-proof.

Speaker notes:
If no violation is found, the graph branches to a false-alarm assessment, which is how the Diwali
traffic spike is called a false alarm with all 26,000 events accounted for. By default no model is
called at all; a llama.cpp or vLLM endpoint can be plugged in through environment variables. The
model never sets a verdict or a confidence score, and every claim it makes must cite evidence ids
that exist in the store and pass the same critic as the engine's own hypotheses.

---

## 5. The read-only boundary

On slide:
- Investigates a per-incident snapshot copy, chmod 0444. The live warehouse is never opened.
- DuckDB `read_only=True`, `enable_external_access=false`, `lock_configuration=true`.
- Allowlisted tools only; git limited to log, show, rev-parse, cat-file, merge-base. No tool writes.
- Fault injectors are a separate package behind an import guard. Tests check each of these on the
  synthetic platform (write, file read, COPY, ATTACH and extension attempts are all refused).

Speaker notes:
We did not rely on checking whether a query starts with SELECT. DuckDB itself refuses writes, file
reads, COPY, ATTACH and extension loading, and the configuration can't be switched back from inside
a query. `tests/test_readonly.py` runs each of those attacks and checks that an investigation leaves
the live warehouse unchanged. `tests/test_isolation.py` checks that investigator code can't import
the fault injectors. PII (Aadhaar, PAN, GSTIN, mobiles, emails, credentials) is masked, with per-incident pseudonyms, before anything is stored or
sent to a model.

---

## 6. Live incident walkthrough (hero)

On slide:
- Reconcile: first observed violated contract is `landing.events -> raw.ingested_events`, 300 lost, 300 duplicated.
- Correlate: the commit "ingest: resume from last committed checkpoint on retry", made between the
  last healthy run and the failing one.
- Critic rejects `transient_network` (healthy runs had the same retries and lost nothing; a retry
  can't create duplicates) and `source_under_delivery` (landing holds all 10,000 events).
- Verdict: `retry_replay_bug`, all five checks pass. By default 75%, proof marked discrepancy-only,
  because Chronicle doesn't execute Python it pulled from the pipeline; with the opt-in sandbox
  (`CHRONICLE_PYTHON_REPLAY=sandbox`) a successful independently isolated replay would score 88%.

Speaker notes:
The decisive check is contradictory evidence: the retry hypothesis predicts that the missing events are exactly the
failed chunk and the duplicates exactly the replayed one. The run log says the write failed at
offset 5400 and the code replayed offset 5100. The profile shows missing offsets 5400-5699 and
duplicated offsets 5100-5399, an exact match. Confidence is a heuristic score, not a calibrated probability and not the model's opinion: it is
(passes + 2 x reproduced) / (passes + 2 x reproduced + 2 x failures + 1), capped at 0.75 without a
reproduction: 5/6 capped to 0.75 by default, 7/8 = 0.88 with the opt-in replay. The
exact seed-1 default investigation used 46 tool calls.

---

## 7. The proof test, and how a judge challenges it

On slide:
- Same masked input rows, two versions: the faulty commit and the healthy parent. The faulty one
  must show the exact sampled signature (these 300 ids lost, these 300 duplicated, everything else
  intact); the healthy control must not. It proves the sample, not the whole batch.
- Live proof: the new staging filter (`novel_stg`). Chronicle parses both versions of the dbt SQL,
  replays them on the same rows in an in-memory DuckDB, and the faulty one alone reproduces the loss
  (83%, every proof file verifies with `verify_report.py --full`).
- Replay scope comes from the parsed SQL: row-at-a-time on a sample, cross-row SQL on the whole
  batch, joins or unparsed SQL get no causal replay. Retrieved Python isn't executed by default.
- Why-not witness for one lost shipment: rule out every admissible path (declared filter,
  rejection, present downstream), then name the model step it fails, such as the inner join to
  `ref.pincodes` or the UTC partition filter.
- Proof bundle: input sha256, both versions, observed defect, outcome. Every artifact hash is
  in the sealed, hash-chained evidence log.
- Judge mode: `generate`, `investigate`, `reveal` as separate steps. Seed, truth and an input digest
  are sealed first; reveal re-verifies the exact report and every proof file before scoring.
  Pick any synthetic seed. Do not upload real data or arbitrary external snapshots.

Speaker notes:
The hero is the discrepancy demo: 10,000 in, 10,000 out, a green dashboard, and Chronicle still
finds 300 lost and 300 duplicated by event id. The proof moment is the staging filter: the dbt SQL
from both commits is replayed on identical rows in an in-memory DuckDB with external access off, and
only the faulty version loses the events. With the opt-in sandbox, the hero's ingest.py replay
(faulty loses 5400-5699, duplicates 5100-5399; parent loses nothing) can run if independently verified isolation is available. Permission loss can't be replayed read-only, so confidence is capped at
75% and the limitation is in the report. Anyone can rerun `scripts/verify_report.py` to check that
the report and evidence log are consistent and match recorded digests. Unsigned coordinated resealing can still verify; preserve a trusted independent receipt.

## 8. Verification, limitations, and human-reviewed remediation

On slide:
- Historical deterministic investigator: **80/80 exact and safe**, 80/80 unchanged inputs, 62/62 applicable localisation; 1.25–1.34s median across four synthetic blind batches. 449 tests passed, 17 intentional sandbox-dependent skips.
- Historical Level 1 verification: judge seed 4242 EXACT/safe, four archived example reports verified, 141 evidence records and six referenced proof artifacts. Use the exact frozen-release metrics below for the final deck.
- Level 2: evidence-bound recommendation, impact and scope, risk, validation and rollback plans; supports isolated masked row-local SQL witness replay. Unsupported or uncertain cases need more evidence, not automatic approval.
- Human gate: explicit actor, reason and exact package hash. No execution path, even after approval.
- Model planning is optional and advisory. End-to-end improvement is not demonstrated. Synthetic tests are not production guarantees.

Speaker notes:
For the historical Level 1 benchmark, three seeds are regression cases and one is fresh. Retrieved Python is disabled by default. The proof hashes establish integrity, not independent source authenticity, and a package decision records a self-declared reviewer, not authenticated identity. The Level 2 package is available through CLI and read-only API; earlier verification: 95 focused tests, four subtests and four sealed packages passed; see `docs/Chronicle-Level2-Verification.md`. The validator can only establish the captured supported witness, not broader rollout safety. Chronicle finds the trace, proves what it can, and stops for human review.


## Historical metrics only: final deck requires new verified evidence

**Historical 4b3fa41 fresh blind draw:** exact `4b3fa41`, seed 66873386100349984, 20/20 exact/safe/unchanged; 15/15 applicable localisation; 0 wrong causes/false clear/monitor misses, 0/16 decoys and 0/7 misleading telemetry cases blamed. 12.82 s median, 41.84 s max investigation; 789 local tools, 809 embedded evidence records; zero model calls/tokens. Embedded reports verified, separate external artifacts not retained by aggregate runner. 4b3 predecessor results only; current 9dffe results below. Synthetic benchmark only.


Historical tested code `b7750f2ca95f60f560db7366ed10be728c41d03e`, tree `254b60629b2e6140e8748587afd9780b33676a14`. Named runtime generation `86643811f0fc6af2c28fa934b338070c7bb44746`, tree `c90126ecb489a5b4c0ee80fff4c2520846f11659`; direct successor changes only `tests/test_model_loop.py`, all other tracked bytes identical. **Historical exact code verification (b7750f2).** Four serial segmented groups covered all 649 exact pytest IDs: 632 passed, 17 explicit OS-sandbox environment skips, 7 subtests passed, zero failures/errors; all four exits 0. The earlier 8664381 monolithic run timed out and exposed a test-clock scheduling flaw; b7750f2 corrects only that test, not application logic. One previously unseen single-draw seed 21397408184509936 returned EXACT, safe: two matched causes (unknown PIN loss and UTC/IST partition), first stage int_shipment_events_valid, no wrong/missed cause or decoy/telemetry blame. 57 tools/58 evidence records, 18.63 s investigation (141 s complete judge workflow), zero provider calls/tokens, inputs unchanged. Independent static review approved the executable corrections and the test-only successor; final external Duet review of this exact package remains pending. The single judge run reverified report, sidecar, referenced proof artifacts and review package; its timezone witness was individually eligible, missing-PIN proposal needed review, no whole-package approval or decision, execution disabled. This is one synthetic case, not a 20-case accuracy claim.

Historical four named synthetic seed-1 examples generated on 8664381 (byte-identical runtime to test-only b7750f2) and verified in full (reports, sidecars and referenced artifacts, plus matching portable schema 2 packages): 149 evidence records, 6 referenced proof artifacts, 145 local evidence-tool calls; zero runtime model requests/tokens; all source inventory fingerprints unchanged; no decisions or execution.

Use actual report/package outcomes, do not present examples as live measurements, show scoped gaps and reviewer judgment honestly; final deck link remains pending.

## Exact final executable verification

Exact full regression: 703 collected IDs; 686 passed, 17 environment-dependent OS sandbox skips, 7 subtests passed, zero failures/errors, exit 0 in 2477.83 s. Skips do not establish retrieved-Python OS isolation.

Exact same-seed regression 66873386100349984 (not fresh unseen): 20/20 exact, 20/20 safe, 20/20 unchanged; 15/15 applicable localisation; 0 wrong, 0 monitor misses, 0 false clears; 0/16 decoys and 0/7 misleading telemetry blamed. 789 local tools, 809 embedded evidence, zero model, median 14.13 s/max 24.13 s investigator. Embedded report evidence and envelopes independently verified 20/20; aggregate external sidecars/proofs not retained. Total replay command 35m55s; separate seed4 full-judge EXACT/safe, needs_review, recovered build not executed.

Four named seed-1 synthetic examples on exact 9dffe5980fca248dc69a648d85eb43c2050c7e5d: 145 local tools, 149 evidence records, 6 referenced hashed artifacts. Report/sidecar/proof and advisory JSON/Markdown packages verified, unchanged input inventories, zero model calls/tokens, no decisions or execution.

External final sign-off is separate; do not infer production readiness or submission.

For subsequent fresh synthetic results and results reported by the separate AI review by Claude (an assistant that also helped on this project), including held-out mechanisms that remain unnamed, consult [fresh verification](Chronicle-Fresh-Blind-Verification.md); use the actual ten-slide deck when presenting.

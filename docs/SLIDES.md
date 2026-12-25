# Chronicle: slide outline (8 slides)

Working outline, not the final submitted presentation. Reconcile it with the integrated
Level 2 revision and new measured results before release. Historical deterministic investigator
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
9,959 out: 26 TEST events filtered, 15 malformed PINs rejected, zero missing. Without declared
contracts, those 41 would look like loss. In this build every demo stage is one-to-one; fan-out and pending are in the
contract format but not used by the demo pipeline.

---

## 4. Architecture

On slide:
- LangGraph flow: triage, snapshot, reconcile, localise, operational checks, correlate, hypothesise,
  critic, adaptive model loop, prove, score, report.
- Deterministic engine decides: reconciliation, localisation, the critic, confidence.
- The model (optional) picks one strict-JSON action per round: probe, propose, request evidence,
  stop or abstain. It never sets the verdict or the score.
- Evidence store: every tool call gets an id, query, timestamp and SHA-256; uncited or altered
  evidence is rejected in code.

Speaker notes:
If no violation is found, the graph branches to a false-alarm assessment, which is how the Diwali
traffic spike is called a false alarm with all 26,000 events accounted for. By default no model is
called at all; a llama.cpp or vLLM endpoint can be plugged in through environment variables. The
model never sets a verdict or a confidence score, and every claim it makes must cite evidence ids
that exist in the store and pass the same critic as the engine's own hypotheses.

---

## 5. The read-only guarantee

On slide:
- Investigates a per-incident snapshot copy, chmod 0444. The live warehouse is never opened.
- DuckDB `read_only=True`, `enable_external_access=false`, `lock_configuration=true`.
- Allowlisted tools only; git limited to log, show, diff, rev-parse, rev-list. No tool writes.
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
- Reconcile: first violated contract is `landing.events -> raw.ingested_events`, 300 lost, 300 duplicated.
- Correlate: the commit "ingest: resume from last committed checkpoint on retry", made between the
  last healthy run and the failing one.
- Critic rejects `transient_network` (healthy runs had the same retries and lost nothing; a retry
  can't create duplicates) and `source_under_delivery` (landing holds all 10,000 events).
- Verdict: `retry_replay_bug`, all five checks pass. By default 75%, proof marked discrepancy-only,
  because Chronicle doesn't execute Python it pulled from the pipeline; with the opt-in sandbox
  (`CHRONICLE_PYTHON_REPLAY=sandbox`) the replay reproduces it and the score is 88%.

Speaker notes:
The decisive check is contradictory evidence: the retry hypothesis predicts that the missing events are exactly the
failed chunk and the duplicates exactly the replayed one. The run log says the write failed at
offset 2100 and the code replayed offset 1800. The profile shows missing offsets 2100-2399 and
duplicated offsets 1800-2099, an exact match. Confidence is a heuristic score, not a calibrated probability and not the model's opinion: it is
(passes + 2 x reproduced) / (passes + 2 x reproduced + 2 x failures + 1), capped at 0.75 without a
reproduction: 5/6 capped to 0.75 by default, 7/8 = 0.88 with the opt-in replay. The
whole investigation took 32 tool calls and under 4 seconds.

---

## 7. The proof test, and how a judge challenges it

On slide:
- Same masked input rows, two versions: the faulty commit and the healthy parent. The faulty one
  must show the exact sampled signature (these 300 ids lost, these 300 duplicated, everything else
  intact); the healthy control must not. It proves the sample, not the whole batch.
- Live proof: the new staging filter (`novel_stg`). Chronicle parses both versions of the dbt SQL,
  replays them on the same rows in an in-memory DuckDB, and the faulty one alone reproduces the loss
  (86%, every proof file verifies with `verify_report.py --full`).
- Replay scope comes from the parsed SQL: row-at-a-time on a sample, cross-row SQL on the whole
  batch, joins or unparsed SQL get no causal replay. Retrieved Python isn't executed by default.
- Why-not witness for one lost shipment: rule out every admissible path (declared filter,
  rejection, present downstream), then name the model step it fails, such as the inner join to
  `ref.pincodes` or the UTC partition filter.
- Proof bundle: input sha256, both versions, observed defect, outcome. Every artifact hash is
  in the sealed, hash-chained evidence log.
- Judge mode: `generate`, `investigate`, `reveal` as separate steps. Seed, truth and an input digest
  are sealed first; reveal re-verifies the exact report and every proof file before scoring. Or
  point it at your own snapshot (investigated as a private copy).

Speaker notes:
The hero is the discrepancy demo: 10,000 in, 10,000 out, a green dashboard, and Chronicle still
finds 300 lost and 300 duplicated by event id. The proof moment is the staging filter: the dbt SQL
from both commits is replayed on identical rows in an in-memory DuckDB with external access off, and
only the faulty version loses the events. With the opt-in sandbox, the hero's ingest.py replay
(faulty loses 2100-2399, duplicates 1800-2099; parent loses nothing) runs too. Permission loss can't be replayed read-only, so confidence is capped at
75% and the limitation is in the report. Anyone can rerun `scripts/verify_report.py` to check that
the report and evidence log were not edited after sealing.

## 8. Verification, limitations, and human-reviewed remediation

On slide:
- Historical deterministic investigator: **80/80 exact and safe**, 80/80 unchanged inputs, 62/62 applicable localisation; 1.25–1.34s median across four synthetic blind batches. 449 tests passed, 17 intentional sandbox-dependent skips.
- Independent verification: judge seed 4242 EXACT/safe, four example reports verified, 141 evidence records and six referenced proof artifacts.
- Level 2: evidence-bound recommendation, impact and scope, risk, validation and rollback plans; supports isolated masked row-local SQL witness replay. Unsupported or uncertain cases need more evidence, not automatic approval.
- Human gate: explicit actor, reason and exact package hash. No execution path, even after approval.
- Model planning is optional and advisory. End-to-end improvement is not demonstrated. Synthetic tests are not production guarantees.

Speaker notes:
Three benchmark seeds are regression cases and one is fresh. Retrieved Python is disabled by default. The proof hashes establish integrity, not independent source authenticity, and a package decision records a self-declared reviewer, not authenticated identity. The Level 2 package is available through CLI and read-only API; earlier verification: 95 focused tests, four subtests and four sealed packages passed; see `docs/Chronicle-Level2-Verification.md`. The validator can only establish the captured supported witness, not broader rollout safety. Chronicle finds the trace, proves what it can, and stops for human review.

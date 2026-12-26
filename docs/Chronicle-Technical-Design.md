# Chronicle
## Evidence-led data incident investigation and advisory remediation

**Shaastra FedEx Hackathon 2027 | IIT Madras | Level 2**
**Team Maattraan:** Allen Joseph G (leader), Sreesanth R, Gaurrov S Narayanan, Harini G
**Repository:** https://github.com/AlgoQX/Chronicle

**Review candidate implementation: e47fa96f8342314d6d2f4d6fd3a0312fb9f8b978. Combined focused tests passed; full CI and independent review pending.**

### 1. Problem and approach

A data pipeline can report success even when the business records it processes are wrong. In our illustrative shipment incident, the input and output both contain 10,000 rows, but 300 shipment event identities are lost and 300 others duplicated. A row-count dashboard can stay green while customer-visible information is missing.

Chronicle investigates an integrity alert by accounting for event identities and their multiplicities at each declared contract boundary. It identifies the earliest evidenced break, tests explanations against retrieved evidence and provides a reproducible witness. Level 2 turns a verified diagnosis into evidence-linked remediation proposals, with validation criteria, risks, rollback and a mandatory operator decision. Chronicle never applies a fix.

The demonstration uses a synthetic Indian shipment pipeline, illustrative PIN codes and simulated configuration, IAM and reference-data changes. It does not use FedEx production data, personal shipment records or a real India Post directory dataset.

### 2. Architecture and technology

**Pipeline → independent monitor → read-only snapshot → reconcile and localise → evaluate causes → reproduce proof → sealed report → advisory package → HUMAN REVIEW (STOP)**

- **Pipeline:** Python generator, Git-versioned ingestion and configuration, dbt transformations and DuckDB warehouse. The independent monitor raises an alert; the benchmark oracle is separate from investigator inputs.
- **Investigator:** Python and LangGraph coordinate contract reconciliation, lineage analysis, read-only evidence retrieval, cause evaluation and proof generation. SQLGlot classifies supported SQL replay shapes.
- **Interface:** FastAPI, browser console and CLI expose reports, proofs and read-only review packages. The optional writable scenario generator operates only on synthetic demo state and is separately gated.
- **Model:** an optional bounded OpenAI-compatible planner may request allowlisted probes or suggest evidence-linked hypotheses. The default investigation is deterministic and does not need inference.

This architecture separates observations, causal claims and approval authority. A successful diagnosis is not permission to change a system.

<!-- pagebreak -->

## 3. Investigation: account for records, then test causes

Chronicle starts from a known batch and an explicitly supported event_id, one-to-one contract. It compares signed multisets across resolved adjacent DAG stages and respects declared filters and valid rejection records. Missing, duplicated, partial and unexpected identities become concrete observations. Unsupported keys/cardinalities, unresolved contract edges, null/inconsistent rejection evidence and malformed, missing or empty required sources produce explicit evidence gaps, never a false healthy result. A properly observed zero-event batch remains an incident; a missing source is not zero. Safe relative source/date/line markers identify unreadable evidence, not observations.

1. **Triage.** Classify the alert and distinguish an operational failure or evidence gap from a healthy volume change.
2. **Localise.** Walk declared lineage and find the first violated boundary; distinguish downstream effects and independent findings. Counts are supporting context, not proof.
3. **Correlate.** Retrieve affected-batch execution records, logs, recorded deployment ancestry, Git changes, config/IAM audits and reference versions. Compare failing and healthy batches; a nearby commit is not sufficient evidence.
4. **Challenge.** Evaluate retrieved evidence, temporal consistency, rival explanations, contradictory evidence and healthy controls. Confidence is an evidence-derived heuristic, not a calibrated probability or a model estimate. Abstain if no candidate survives.
5. **Prove.** Execute supported faulty and healthy SQL variants on bounded, masked sandbox copies. Row-local witnesses may use a sample; set-dependent replay needs a bounded whole batch. Unsupported, volatile, oversized or non-reproducing shapes remain observations or discrepancy-only.

### 4. Trust and read-only boundary

DuckDB snapshot connections are read-only, with external access disabled and configuration locked. Retrieved Python execution is disabled by default; optional namespace replay is partial containment, not a hardened production jail. Tools are allowlisted, model probe results bounded and masked, and the local demo disables the model endpoint. The model cannot retarget the recorded deployment contract or establish causes from malformed, incomplete or non-reproduced claims. Truncated telemetry is not evidence of absence. Credentials stay outside tracked files.

Each retrieved record has a canonical hash, predecessor link, tool identity, arguments/query, timestamp and summary. The report envelope seals findings, evidence references and proof-artifact digests; independent verification detects inconsistency or missing/altered artifacts. Hashes establish internal consistency, not authoritative upstream provenance or digital signatures.

Identity-preserving masking covers documented Aadhaar, PAN, GSTIN, phone, email and credential patterns. It is defensive masking, not certified privacy compliance. The benchmark's separated oracle is a reproducibility boundary, not an adversarial same-user sandbox.

<!-- pagebreak -->

## 5. Level 2: recommendation and verification, not execution

The planner consumes a sealed report and emits a narrow proposal linked to a supported incident. The package records affected stage and scope, action, evidence IDs, risks, validation result, acceptance criteria, rollback and limitations. A healthy case receives no change; insufficient evidence yields an evidence request rather than a speculative fix.

The validator permits executable tests only for its conservative row-local SQL witness subset. It checks the sealed report and proof artifacts, replays faulty and control variants in isolated in-memory DuckDB on identical masked inputs, checks the defective per-identity signature and clean control, and checks that investigation inputs did not change. This validates a captured witness, not a whole production patch. Reference-data counterfactuals, access-policy changes, unsupported SQL, unverified Python and discrepancy-only hypotheses require more validation.

**Example outcomes (archived and fresh sealed reports):**
- **Hero retry corruption — Needs review.** 300 missing and 300 duplicated identities; propose inspecting retry path and controlled replay. Default Python causal replay is not established; approval is blocked.
- **Novel staging SQL fault — Validated witness.** Faulty SELECT reproduces the defect; healthy variant accounts for witness identities. Fresh exact revision evidence is eligible for human review, but no decision was taken. Recommend narrow regression and operator-reviewed rollout/rollback. A validated archive lacks exact revision evidence and cannot be approved.
- **Insufficient evidence — No actionable recommendation.** Request missing observations rather than invent a repair.
- **Healthy volume spike — No change.** Healthy contracts and contextual spike evidence support false-alarm disposition.

### 6. Mandatory human gate

JSON and human-readable Markdown packages are separately verifiable. The CLI (scripts/remediation.py) build, verify and decide commands bind a decision to the exact package hash, explicit actor and reason. Approval requires validated recommendations, unchanged source inputs and an exact sealed before/after revision diff bound to the replay. Schema 1 packages must be rebuilt from original sealed reports with a new hash; rejection and change requests remain available. Synthetic QA actors in tests are not authenticated engineers or real approvals.

**There is no apply endpoint, production mutation or automatic rollback.** The read-only remediation API exposes the review package. The operator, outside Chronicle, owns authenticated authorization, deployment, independent provenance, broader regression tests, rollback validation and monitoring.

<!-- pagebreak -->

## 7. Evaluation, reproducibility and disclosures

**Historical baseline:** Level 2 merge 135f9da3b78c72cbed9e4ff98af4c2022d1adc86 passed 503 tests and 7 subtests (CI run 51315456541). Prior deterministic Level 1 runs measured 80/80 exact and safe synthetic cases in four 20-case batches, 80/80 unchanged snapshots and 62/62 applicable localisations; batch median latency 1.25–1.34 s. Results are seed/configuration-scoped, not real-platform or hidden-judge accuracy, production throughput or an SLA.

**Current integration:** e47fa96 integrates explicit fail-closed source-quality and schema 2 remediation review. 66 combined focused tests passed (29.43 s); all four archived packages rebuilt and verified, and all four archive approval attempts were refused, including the archived validated SQL witness. Fresh seed-1 demos: hero 46 tool calls / 7.53 s (needs review), novel staging 38 / 4.46 s (validated, exact revision eligible), failed dbt build 28 / 15.02 s (scoped cod_amount review, not validated). All three source inventories remained unchanged; 112 evidence records and six referenced artifacts verified, zero model calls/tokens, no decisions or execution. Full release CI and independent review remain pending. Earlier d96987b CI passed 545 tests + 7 subtests; Duet's independent uninterrupted seed 1798314455 scored 20/20 exact and safe, all 20 source hashes unchanged and 723 local tool calls; no model. These measurements belong to the earlier implementation, not this candidate.

**Reproduction:** pinned dependencies, loopback UI, deterministic CLI, evidence examples, report and package verifiers and judge-controlled seed/snapshot harness. See README, docs/AI_USAGE.md, scripts/judge.py, scripts/verify_report.py and scripts/remediation.py. Never present a pre-generated example as a fresh run.

### 8. AI usage declaration

Team Maattraan selected the problem and architecture, specified acceptance criteria, directed implementation and reviewed engineering tradeoffs. Claude and ChatGPT assisted coding, research, tests, review and documentation. Exact one-session Claude development counters (22–23 Dec UTC): uncached input 27,532; output 853,359; cache reads 402,562,407; cache writes 3,588,452. Separate categories, not a billable total. Other development-session and ChatGPT token counts are unavailable, not zero.

Historical model-enabled reports recorded **Qwen4** (187 reports/684 requests, 1,668,065 input + 557,625 output = 2,225,690 recorded tokens; 6,672 local evidence-tool calls) and **Muse-Glimmer** (30 reports/86 requests, 224,080 input + 36,622 output = 260,702 recorded tokens; 1,170 evidence-tool calls). Runtime IDs, run IDs, prompt versions, parameters and missing usage are detailed in docs/AI_USAGE.md. Unknown or failed calls are not assumed zero; no improvement in final diagnosis from model-on runs is established. Default demo consumes zero model tokens.

**Scope:** synthetic prototype, not a deployed production platform or proof of universal causal correctness.

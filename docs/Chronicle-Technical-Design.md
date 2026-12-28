# Chronicle

## Evidence-led incident investigation and advisory remediation

**Shaastra FedEx Hackathon 2027 | IIT Madras | Level 2**
**Team Maattraan:** Allen Joseph G (leader), Sreesanth R, Gaurrov S Narayanan, Harini G
**Repository:** https://github.com/AlgoQX/Chronicle
**Frozen executable implementation:** 9dffe5980fca248dc69a648d85eb43c2050c7e5d

### 1. Why this matters

A pipeline can report success even when the business records it processes are wrong. In the illustrative shipment incident, 10,000 records enter and 10,000 leave, but 300 event identities disappear and 300 others are duplicated. A green row-count dashboard can hide the loss.

Chronicle accounts for event identity and multiplicity at declared pipeline boundaries. It distinguishes a discrepancy, a supported causal explanation, a reproducible proof and an operator-reviewed proposal. Level 2 converts evidence into a bounded recommendation with validation criteria, risk and rollback planning. It never executes that recommendation.

The demonstration uses a synthetic Indian shipment pipeline, illustrative PIN codes and simulated reference-data and permission changes. No FedEx production records, personal shipment data or real India Post directory dataset are used.

### 2. Architecture and technology

**Pipeline → independent monitor → snapshot → reconcile and localise → challenge hypotheses → reproduce witness → sealed report → Level 2 review package → HUMAN REVIEW (STOP).**

- **Pipeline:** Python generator, Git-versioned ingestion/configuration, dbt transforms and DuckDB warehouse. An independent monitor raises alerts; the oracle is separate from investigator inputs.
- **Investigator:** Python/LangGraph orchestrate declared contracts, evidence retrieval, causal checks and proof. SQLGlot classifies the supported replay grammar.
- **Interface:** FastAPI, browser console and CLI expose reports and advisory review packages. The separately gated synthetic scenario generator is not a production mutation interface.
- **Optional model:** a bounded OpenAI-compatible planner may request allowlisted tools and propose hypotheses. Default investigations are deterministic and need no model inference.

<!-- pagebreak -->

## 3. Account for records; prove only what evidence supports

Chronicle works on declared one-to-one event_id contracts, not arbitrary keys or DAG inference. At each boundary it compares identity multiplicities while accounting for declared filters and valid rejections; missing, duplicated, partial and extra identities become separate observations.

- **Triage/localise:** identify the earliest *observed* violated boundary and independent branches. Invalid/null/blank identities and ambiguous rejection multiplicities are separate evidence gaps, not silently forgiven exclusions. A failed boundary cannot erase supported observations at another boundary; unknown intervening boundaries limit localisation certainty.
- **Collect:** retrieve recorded run and deployment identities, Git diffs, operational logs, IAM and reference versions. Unrelated damaged side files or historical landing days are scoped gaps, while missing required current-day evidence fails closed. Incomplete IAM cannot establish a retry-offset or permission cause; incomplete historical/refdata evidence limits the corresponding reference-key claim. A missing source is not zero.
- **Challenge:** compare candidate timing, retrieved/verified evidence, contradictory signals and healthy controls. An evidence-derived confidence heuristic is not a calibrated probability. If no independent mechanism survives, report the discrepancy or abstain.
- **Prove:** replay supported faulty and control variants against the same bounded masked inputs; row-local witnesses can use a sample, while set-dependent replay needs bounded complete input. Unsupported or non-reproducing changes remain discrepancies or review-only leads.

Timeline entries cite recorded typed observations: run metadata, Git metadata, alert intake, observed alert occurrence if supplied, and retrieved logs/IAM/reference history. Explicit offsets normalize to UTC; unknown timezone and unavailable occurrence remain labelled. Git metadata is not deployment time. Affected dates show observed stage-specific violations, not proof that the same diagnosis caused every historical batch.

### 4. Trust boundary

Review scope: immutable synthetic fixtures with the declared shipment schema. Monitor and private snapshot construction disable external access and extension auto-install/load before source reads. DuckDB pins global UTC before locking and verifies inherited settings on every connection; generated operational timestamps are UTC-naive, external IAM/reference observations require explicit offsets. Unknown timestamp conventions are out of scope. The investigator reads a separate locked snapshot. Restricted physical .git layouts and local configuration are preflighted; Git external programs, transports and lazy fetch are disabled. Source guards reject macros, incompatible native relations, unknown landing fields and special objects, while preserving expected dbt-stage views. These controls are defense in depth, not a sandbox for arbitrary hostile repositories, native databases, concurrent writers or unbounded inputs.

Tool records, report and proof artifacts carry linked SHA-256 digests. Independent verification detects inconsistency against retained evidence; coordinated unsigned resealing can verify. Keep the receipt digest and source provenance independently. Masking documented identifiers and credential patterns is supplemental, not complete privacy or anonymisation. Retrieved Python is off by default; optional OS replay requires independently verified isolation. No production data or systems were connected.

<!-- pagebreak -->

## 5. Level 2: validation and recommendation

The sealed-report planner emits a narrow proposal with the cause, confidence, exact faulty and single-parent Git file evidence where available, review diff, affected stage/batches, risk, impact, validation, rollback and limitations. A healthy case needs no change; insufficient evidence yields a request, not a speculative fix.

The validator executes only supported row-local SQL witnesses in isolated in-memory DuckDB. It checks the sealed report and artifact bytes, repeats the faulty and control variants on identical masked inputs, verifies the per-identity failure and clean control, and compares source inventories **during validation**. Constant integer minute offsets are allowed only in the bounded supported AST shape; arbitrary expressions, computed intervals and unsupported constructs remain refused. Validating a witness does not prove a production revision or rollback is safe.

### 6. Actual named examples (seed 1, synthetic)

- **Hero: incident.** ingest: 300 missing, 300 duplicated, 0 partial, 0 extra. Needs review; not eligible.
- **Novel staging: incident.** stg_shipment_events: 4,971 missing, 0 duplicated, 0 partial, 0 extra. Validated witness; eligible.
- **No-trail decoy: insufficient evidence.** ingest: 366 missing, 0 duplicated, 0 partial, 0 extra. No actionable recommendation.
- **Diwali: false alarm.** No reported identity violation. No actionable recommendation.

### 7. Mandatory human gate

JSON and readable Markdown packages are independently verifiable. Approval requires every actionable witness validated, unchanged inputs during validation and a matching sealed before/after revision diff bound to that witness. Schema 1 packages require rebuild and a new reviewed hash. `scripts/remediation.py` supports verify and separate advisory decisions with exact package hash, actor and reason; an actor is self-declared, not authenticated. A later live source change is not detected by this offline gate, and multiple advisory decisions do not establish an authoritative latest approval.

**There is no apply endpoint, automatic rollback or production mutation.** Engineers own authenticated authorization, rollout, independent provenance, broader regression testing, rollback validation and monitoring. No actual approval or execution occurred in these examples.

<!-- pagebreak -->

## 8. Verification, reproducibility and limits

Exact full regression: 703 collected IDs; 686 passed, 17 environment-dependent OS sandbox skips, 7 subtests passed, zero failures/errors, exit 0 in 2477.83 s. Skips do not establish retrieved-Python OS isolation.

Known-seed regression 66873386100349984: 20/20 exact, safe and unchanged, 15/15 applicable localisation. No wrong cause, monitor miss or false clear; 0/16 decoys and 0/7 misleading telemetry cases blamed. 789 local tools, 809 embedded evidence records, zero model calls/tokens. Median 14.13 s, max 24.13 s investigation; full command 35m55s. All 20 embedded envelopes verified; no external sidecars/proofs retained for aggregate. Separate seed 4 full judge EXACT/safe; recovered build untested, needs review.

Four named seed-1 examples on exact 9dffe: 145 local tools, 149 evidence records, 6 referenced hashed artifacts. Report/sidecar/proof and advisory JSON/Markdown packages verified, unchanged input inventories, zero model calls/tokens, no decisions or execution.

External final sign-off is separate; do not infer production readiness or submission.

Reproduce: pinned lockfile, make demo, verify_report --full, remediation verify, judge-controlled seed. Synthetic results are not production accuracy or SLA.

### 9. AI usage declaration

Team Maattraan selected the problem and architecture, defined acceptance criteria, directed implementation and reviewed engineering tradeoffs. Claude and ChatGPT assisted coding, research, testing, reviews and documentation. One retained Claude development session records uncached input 27,532, output 853,359, cache reads 402,562,407 and cache writes 3,588,452. These counters are not a billable total. Exact Level 2 Claude session counters and scopes are listed in AI_USAGE.md. ChatGPT and other unlisted usage are unknown, not zero.

Historical model-enabled runs recorded Qwen4: 187 reports, 684 requests, 1,668,065 prompt + 557,625 completion = 2,225,690 tokens, 6,672 local evidence-tool calls. Muse-Glimmer: 30 reports, 86 requests, 224,080 + 36,622 = 260,702 tokens, 1,170 evidence-tool calls. Exact model IDs, run IDs, settings and incomplete provider usage are separately retained in AI_USAGE.md. No model-lift claim is established. Zero measured runtime inference in the historical deterministic examples does not imply zero AI development assistance.

**Scope:** synthetic prototype only. Licensing requires team approval; authoritative deployment, provenance, production safety and certified privacy are not claimed.

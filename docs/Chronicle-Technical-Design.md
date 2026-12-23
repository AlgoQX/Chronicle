# Chronicle
## Technical design | Level 1: Self-Healing Platform

Shaastra FedEx Hackathon 2027 • IIT Madras  
Team Maattraan • Allen Joseph G (leader), Sreesanth R, Gaurrov S Narayanan, Harini G

**Repository:** https://github.com/AlgoQX/Chronicle (private)  
**Historical development revision (repository ID 1507471676):** `1f5bde662c98c30f96655062c6bc05636dcb9d4e`  

### 1. Problem and objective

A data pipeline may report success while silently corrupting business records. Equal input and output row counts can hide simultaneous losses and duplicate writes. Chronicle investigates a business-integrity alert, identifies the earliest violated data contract and its plausible causes, and produces evidence an engineer can independently check.

In the illustrative shipment incident, 10,000 input and 10,000 ingested rows hide 300 lost event identities and 300 duplicates. Chronicle compares identity and multiplicity, not merely totals. The demo uses synthetic shipment and PIN data, not FedEx production data.

### 2. Architecture and trust boundaries

**Synthetic platform → independent monitor → read-only snapshot → reconciliation and lineage → candidate hypotheses + critic → scoped proof → sealed report and UI.**

- **Platform:** Python generator and fault injectors, Git-versioned ingest/config/IAM changes, dbt models and DuckDB storage. The oracle is separate from investigator inputs; a judge harness controls scenario selection.
- **Collector:** creates a separate snapshot of pipeline data and metadata. Investigation uses a read-only DuckDB connection with external file/extension access disabled. Git history, execution logs, config, IAM audit and reference versions provide context.
- **Investigator:** Python/LangGraph orchestrates triage, contract reconciliation, lineage localisation, evidence retrieval, adaptive hypotheses, critic, proof and verdict.
- **Interface:** FastAPI and browser UI expose reports and evidence. Demo write operations are separately gated and restricted to synthetic environments; they are not investigator permissions.

**Identity accounting:** each input event must be accounted for by an output, declared filter or declared rejection. The signed multiset difference identifies lost, partial, duplicate and extra identities. Declared fan-out and pending-state schemas are not implemented in Level 1.

<!-- pagebreak -->

### 3. Investigation and reproducible reasoning

1. Triage the alert and distinguish operational failure or evidence gaps from healthy data and possible false alarms.
2. Reconcile current and historical batches using declared contracts along the DAG. Localise the first violation and independent additional findings.
3. Correlate the affected stage with relevant commits, execution versions, timestamps, logs, IAM and reference changes; propose candidate causes.
4. Apply executable evidence validation checks: retrieved/consistent evidence, causal timing, healthy controls, contradictory predictions and rival explanations. Confidence is a bounded heuristic from these checks, not a calibrated probability or a model estimate. If evidence is insufficient, abstain.
5. When possible, validate the candidate by replaying faulty and healthy versions against the observed identity signature. SQLGlot classifies both versions: row-local statements may use a masked sample; set-dependent statements require a bounded whole-batch replay; unresolved, unsupported or volatile shapes abstain. A required full batch over 50,000 rows is discrepancy-only. Counterfactual inputs are distinguished from identical-input tests.

### 4. Evidence integrity and safety

- Each tool result, query, arguments, sequence, timestamp and summary has a canonical SHA-256 record hash linked to its predecessor. The sealed report envelope binds the evidence and findings; cited IDs and proof artifact hashes are verified offline.
- Masking applies before evidence and model prompts. Scoped pseudonyms preserve identity comparisons without exposing raw sensitive values. Secrets are provided outside tracked files; no real secrets or student data are part of the demo.
- SQL replay is performed in an in-memory DuckDB with external access disabled. Retrieved Python is not executed by default; optional namespace replay is partial containment, not a hardened jail. If replay is unavailable or differs from observed defects, the report remains discrepancy-only or inconclusive.
- Optional OpenAI-compatible model planning can request bounded allowlisted probes, suggest hypotheses and draft a cited narrative. It cannot independently set verdict or confidence. The default and headline benchmark are deterministic; model configuration is external and optional.
- The investigator does not write to the source platform or execute remediation. Hashes establish consistency, not independently authenticated upstream truth. The synthetic blind harness separates its oracle from the investigation interface, but same-UID access is not a hostile-process security boundary.

<!-- pagebreak -->

### 5. Validation and evaluation

**Current deterministic validation:** four 20-case blind batches yielded 80/80 exact and safe diagnoses, 80/80 unchanged investigation inputs, and 62/62 applicable localisation checks. Median investigation latency ranged from 1.25 to 1.34 seconds across the batches. The fresh seed 20855078963797 and previously failing seed 105986028284983 each passed 20/20. These results demonstrate regression coverage on a synthetic generator, not external-platform accuracy or a production SLA.

**Runtime verification:** exact tested runtime revision `7c5e837b76b77b43fb4ecb03a26ae020d725e2f1` passed 449 tests with 17 intentional skips. The preceding validation had 59/60 exact cases; a narrowly scoped positive-evidence retry gate corrected that miss, then the failing seed was rerun and a fresh seed added. Judge mode seed 4242 scored EXACT and safe. Historical pre-rebrand evaluations remain separately disclosed in `docs/AI_USAGE.md`.

**Regenerated evidence examples:** four sealed investigations cover incident, novel SQL fault, insufficient-evidence abstention and false alarm. Independent full verification passed all 141 evidence records and six referenced proof artifacts. All four human-readable reports matched their regenerated JSON renders. Hero Python replay is discrepancy-only under the default; novel staging fault has a reproduced SQL proof.

**Model validation:** an earlier model-backed run achieved 19/20 on its synthetic benchmark. The observed failure was addressed and tested with mocked checks; no later live-model 20/20 result is claimed. No production deployment or hidden-judge score is claimed.

### 6. Deliverables and scope

- Code, reproducible setup, architecture and usage: root README, `requirements.lock`, `Makefile`, `docs/DESIGN.md`, `docs/AI_USAGE.md`.
- Machine and readable reasoning traces: `examples/hero`, `examples/novel_stg`, `examples/no_trail_decoy`, `examples/diwali`.
- Verification: `scripts/verify_report.py` checks chain/envelope, citations and referenced artifacts with `--full --root`; `scripts/render_report.py` renders readable reports. Benchmark runner and current validation results: `bench/`.
- Level 1 handoff: sealed diagnosis and evidence report for human review, including confidence, limitations and any verified proof. This is not a Level 2 remediation approval package.

**Level 2 future work:** proposed remediation with risk/blast radius, validation plan, rollback and human approval package; stop at the human approval gate; no changes applied by Chronicle. None of these write/approval paths is represented as implemented in this Level 1 build. Real-system connectors, organisational identity and provenance, external security review, and production deployment validation remain future acceptance work.

**Reference:** original source repository at the revision on page 1; hackathon Level 1 brief: https://unstop.com/hackathons/shaastra-fedex-hackathon-2027-iit-madras-1866058

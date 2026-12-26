# Chronicle

> Chronicle is Team Maattraan’s evidence-driven incident investigator and advisory remediation system for the Shaastra FedEx Hackathon 2027. See [AI usage declaration](docs/AI_USAGE.md).

**Every failure leaves a trace. Chronicle finds it, follows it and proves the cause.**

The alert says something is off; Chronicle says which stage, why, and proves it.

Chronicle is a read-only incident investigator for data platforms, built for the
Shaastra FedEx Hackathon 2027 (IIT Madras), track "Self-Healing Platform". It takes an
abnormal signal from a live data platform and works out what went wrong, where and why, with a
confidence level and evidence that an engineer can check without trusting the tool.

## The problem

A data platform can be fully operational and still produce wrong business data. Pipelines finish,
row counts match and every infrastructure dashboard stays green, while some records are lost and
others are written twice. Equal input and output counts hide this kind of corruption completely.
An LLM reading the logs can suggest a plausible cause, but a plausible cause is not a demonstrated
one, and an on-call engineer has no way to check the explanation short of redoing the
investigation by hand.

## The accounting principle

Chronicle borrows from double-entry bookkeeping: every event that enters a stage is an obligation that
must be settled. Each event id must leave the stage in exactly one of these ways:

- as an output row,
- through a declared filter (a SQL predicate in the stage's contract, for example `status = 'TEST'`),
- through a declared rejection (a rejection model that holds it, for example `rej_shipment_events`),
- through a declared fan-out (cardinality `fan_out` instead of `one_to_one`),
- as a declared pending state.

Anything else is a discrepancy: an event that is missing, duplicated, partially written, or extra.
Because filters and rejections are declared, ordinary transformations are not reported as data loss.
In the hero batch, `int_shipment_events_valid` takes 10,000 events in and puts 9,959 out: 26 TEST
events are filtered and 15 events with malformed PINs are rejected, so that boundary reconciles with
zero missing.
Contracts live next to the code they describe: `meta.chronicle` on each dbt model and
`contracts.ingest` in the pipeline's `config.yaml`.

In this build, filters and rejection models are enforced by the reconciliation query and every demo
stage is `one_to_one`. Fan-out and pending are part of the contract format, but the demo pipeline
does not use them and the reconciliation query does not yet handle them.

## Quick start

```bash
make setup                         # creates .venv and installs requirements.lock
make demo                          # hero: diagnosis, verified Level 2 package, human gate
make demo SCENARIO=novel_stg       # reproducible SQL witness + human review
```

Other targets:

```bash
make ui        # read-only incident viewer on http://127.0.0.1:8000
make demo-ui   # adds the scenario run buttons; needs CHRONICLE_DEMO_TOKEN (16+ chars), localhost only
make test      # pytest
make bench     # random unseen fault combinations, writes bench/RESULTS_latest.md
```

Manual equivalent of `make setup && make demo`:

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.lock
python scripts/level2_demo.py --scenario hero --seed 1
```

`python scripts/run_scenario.py <scenario> [seed]` runs any scenario below. Runtime state (pipeline
git repo, landing zone, warehouse, snapshots, reports, proofs) goes to `runtime/`, or to the
directory in `CHRONICLE_RUNTIME`. That lower-level scenario runner remains useful for fixture generation and
Level 1 debugging. The recommended `make demo` instead creates a fresh, private run directory under
`runtime/level2-demos/`, with separate `platform/` and `review/` directories; reruns do not overwrite an earlier
platform. It disables model calls and retrieved Python, checks the input inventory, and builds and re-verifies
`review/package.json` and `review/review.md`. The `demo_summary.json` records the actual measured report
and package hashes, evidence-use statistics and validation results. No decision is recorded or change applied.
See [Level 2 live demonstration and reproduction](docs/LEVEL2-DEMO.md).

## Judge mode

A judge picks any seed, or brings their own platform snapshot, and Chronicle starts from the alert alone:

```bash
python scripts/judge.py generate 4242      # random faults plus decoy commits and misleading log lines; prints a run id
python scripts/judge.py investigate RUN    # Chronicle investigates from the alert alone, once per run
python scripts/judge.py reveal RUN         # re-verifies that exact sealed report, then scores it
python scripts/judge.py seed 4242 --reveal # all three, each in its own process
python scripts/judge.py snapshot path/to/runtime --batch-date 2026-12-20 [--alert alert.json]
```

`generate` seals the seed, the ground truth (with the batch's new PINs) and a digest of the platform
inputs (warehouse, landing, logs, IAM, reference data, dbt manifest and artifacts, and the pipeline
repo's committed tree plus every uncommitted or untracked file's content) in a read-only `sealed/` folder outside the investigated runtime; the run id carries no seed.
`investigate` never opens `sealed/`, checks the inputs digest first and refuses to run twice. `reveal`
rebuilds nothing and reads the truth only from `sealed/`: it exits 2 if the report file, its evidence
log, chain and envelope, any proof artifact, the sealed oracle or the platform inputs differ from what
was recorded, and exits 0 with the Level 1 oracle score otherwise, right or wrong. New investigate runs also
verify a sealed Level 2 proposal in a sibling `review/` directory; `reveal` re-verifies its JSON,
Markdown and recorded seal before scoring the Level 1 diagnosis. This does not establish the accuracy
of remediation on hidden cases. `snapshot` refuses a tree with
symlinks, investigates a private copy and checks that the judge's runtime is byte-identical
afterwards, and produces the same Level 2 review when an alert is present. Without an alert,
there is no incident or proposal. The sealed folder is protected by file mode and separate processes under the same OS
user, which is not an OS-enforced boundary; a judge who needs one should run `investigate` as a
different user. The output lists every boundary that broke (and which
one broke first on the alert's lineage), each accepted explanation with its checks, evidence ids and
how its confidence was computed, the competing explanations Chronicle rejected and why (decoy commits
included), the proof or an explicit abstention, and the SHA-256 of the report envelope and of every
proof artifact. `python scripts/verify_report.py <report.json>` re-checks the whole evidence chain
offline; add `--full` to also check every proof file (path inside the proof root, no symlinks,
bounded read, sha256 equal to the one recorded in the cited evidence record).

## Scenarios

Each scenario builds a fresh platform, runs three healthy daily batches, injects its fault (or none)
into the fourth batch, lets the independent monitor raise its alert, and hands Chronicle only the alert.
Ground truth is written for the benchmark and never shown to the investigator. The numbers below come
from historical synthetic reports of the default seed, not a new integrated-release run; check current sealed output for the exact commit and metrics.

| Scenario | What is injected | What Chronicle concludes |
|---|---|---|
| `hero` | A refactor of the ingest retry path replays the last committed chunk instead of the failed one. 10,000 events in, 10,000 rows out. | Incident. First violated contract at ingest: 300 events lost, 300 duplicated. Cause `retry_replay_bug`, the retry refactor commit (its sha differs per build). By default 75% with the proof marked discrepancy-only, because retrieved Python is not executed; with `CHRONICLE_PYTHON_REPLAY=sandbox` it is reproduced by a sandboxed test and scores 88%. Rivals `transient_network` and `source_under_delivery` rejected. |
| `timezone` | A dbt change partitions `fct_shipment_events` by the UTC date instead of the IST date. | Incident. 290 events lost at `fct_shipment_events`, all of them between 00:00 and 05:30 IST. Cause `tz_partition`, evidenced commit (SHA varies per build), 88%, reproduced. |
| `new_pins` | Newly allotted PIN codes that the reference table does not know yet. No code change. | Incident. 98 events lost at `int_shipment_events_valid`: the inner join on the PIN table drops them instead of rejecting them. Cause `unknown_pin_dropped`, 88%, reproduced. |
| `permission` | A Terraform "least privilege" change removes the ingestion account's read grant on one landing region. | Incident. 2,181 events lost at ingest, exactly the east region. Cause `permission_revoked`, evidenced commit (SHA varies per build), 75%. Not reproducible: the report states that IAM state can't be replayed read-only in a sandbox, so the cause rests on change correlation. |
| `diwali` | A Diwali traffic spike (26,000 events, 2.6x the trailing average) trips the volume alert. | False alarm. All 26,000 events are accounted for at all 4 boundaries; the holiday calendar shows Diwali on the batch date. |
| `no_trail` | Rows deleted out of band after ingest, and the run log is lost. | Insufficient evidence. 366 events lost at ingest. `source_under_delivery` is contradicted by the landing totals, and the change in row count after the run can't establish a cause on its own (capped at 40%), so Chronicle reports that the cause could not be established instead of guessing. |
| `novel_stg` | A commit filters COD events out of the staging model. No named cause covers this mechanism. | Incident at `stg_shipment_events`, generic `code_change` blamed on the exact commit, reproduced by replaying the faulty and previous model on the same rows. |
| `cod_branch` | A commit to the second mart `fct_cod_collections` drops some COD events; `fct_shipment_events` is fine. | Incident on the branch, found by walking the contract DAG from the alerting dataset; exact commit, reproduced. |
| `decoy_telemetry` | The hero retry bug plus a comment-only commit and a lying AccessDenied log line. | Retry bug located; discrepancy-only with retrieved Python disabled. The comment-only commit is rejected as behaviour-neutral; no permission cause from the fake log line. |
| `no_trail_decoy` | The no-trail loss plus a comment-only commit to `ingest.py`. | Insufficient evidence; the comment-only commit is considered and rejected. |
| `dbt_failure` / `missing_run` / `empty_batch` | A broken dbt run, a batch that never ran, a batch with no events. | Never cleared: operational incident with the dbt error and the commit that introduced it; insufficient evidence with the missing run as a gap; source incident. |
| `random` | A seeded random draw: a false alarm, a no-trail loss, or one or two of the four cause faults together. | Scored against hidden ground truth by the benchmark. |

In the hero run the conventional dashboards stay green (ingest row count matches, freshness OK, dbt
run succeeded). The signal comes from a business-integrity check: 339 manifested shipments have no
status update, coverage 96.61% against a 99% threshold. The hero investigation made 32 tool calls
and took 3.8 seconds with the deterministic planner.

## How it works

### Workflow (LangGraph, `investigator/graph.py`)

```
triage -> snapshot -> reconcile -> localise -> operational
   --(run missing/failed/empty, volume drop, gaps)--> assess_operational -> report
   --(no violation, no gaps)--> assess_false_alarm -> report
   --(violation)--> correlate -> hypothesise -> critic -> adaptive -> prove -> score -> report
```

- **triage**: names the incident and opens its evidence store.
- **snapshot**: copies the warehouse and loads landing files, run logs, IAM audit entries and
  reference-data history into a read-only DuckDB snapshot.
- **reconcile**: event-id reconciliation at every stage boundary for the faulty batch, then the same
  for earlier batches to find the last healthy run.
- **localise**: walks the lineage and marks the first violated contract.
- **correlate**: profiles the missing and duplicated events (offsets, time window, region, reference
  keys) and gathers git changes since the last healthy run, run logs, IAM audit entries and landing
  totals.
- **why-not witness** (in correlate): for one lost event, first checks every way it could have been
  accounted for (declared filter, rejection model, present downstream), then evaluates the
  downstream model's own inner joins and WHERE conjuncts on that row and names the step that fails
  (for example `inner join ref.pincodes on s.dest_pin = p.pincode`). Only simple
  SELECT/JOIN/WHERE models are understood; anything else is reported as missing evidence, never as
  an assumed failure. Python stages get presence checks only.
- **hypothesise**: candidate causes from the profile and the correlated changes (plus model
  proposals, if any).
- **critic**: the five evidence validation checks below, executed against the evidence.
- **adaptive**: with a model configured, a bounded loop (CHRONICLE_LLM_ROUNDS, default 4) where the
  model picks one strict-JSON action per round: run an allowlisted probe, propose a hypothesis,
  request an uncollected observation, stop, or abstain. Every proposal goes back through the critic.
  Without a model, this step does nothing.
- **prove**: writes and runs a reproduction test for each surviving hypothesis.
- **score**: compares surviving rivals, computes confidence, sets the verdict.
- **report**: writes `runtime/reports/<incident>.json` and the evidence log.

All of reconcile, localise, correlate, hypotheses, the critic and confidence live in
`investigator/engine.py`.

### Evidence validation: five checks

Each check cites the evidence record it ran on. Machine-readable check identifiers are stable within the report schema.

| Check | Meaning | Example from the hero run |
|---|---|---|
| Evidence validity | Every cited evidence record exists, verifies by hash, and shows the claimed signal. | All 4 cited records verify. |
| Temporal precedence | The cause happened after the last healthy run and before the failing run. | Commit at 14:10 IST on Dec 20, between the two runs. |
| Baseline comparison | The same signal does not also appear in healthy runs. | Healthy runs retried twice and always replayed the failed offset. |
| Contradictory evidence | Nothing opposes what the hypothesis predicts. | Predicted missing offsets 2100-2399 and duplicated 1800-2099; observed exactly that. |
| Alternative hypotheses | No surviving rival has equal or stronger support. | No rival survived. |

A failure of any of the first four rejects the hypothesis. In the hero run, `transient_network` is
rejected because healthy runs had the same retries and lost nothing, and because a retried failed
write cannot create duplicates; `source_under_delivery` is rejected because the landing zone holds
all 10,000 events the manifest promises.

### Confidence (`engine.confidence()`)

Confidence is a heuristic score computed from executed checks, not a calibrated probability. The
model's own confidence is never an input.

```
S = number of critic checks that passed
C = number of critic checks that failed
P = 1 if the proof test reproduced the incident, else 0

confidence = (S + 2P) / (S + 2P + 2C + 1)
if P == 0:                         confidence = min(confidence, 0.75)
if the claim can't establish cause: confidence = min(confidence, 0.40)
rounded to 2 decimals
```

Checks that don't apply (`n/a`) count neither way. A surviving hypothesis below 0.5 is rejected. The
hero cause has 5 passes, 0 failures and a reproduction: 7/8 = 0.88. The permission cause has 5
passes and no reproduction: 5/6, capped at 0.75. A false-alarm verdict uses its own simple score,
0.6 plus 0.1 per passed check, at most 0.95.

### The proof

For each surviving hypothesis Chronicle replays the faulty and the previous version of the stage on
**identical, hashed inputs** taken from the snapshot (already masked), and counts it as reproduced
only when the faulty version produces exactly the defect seen in production (the same lost and
duplicated event ids, not just counts) and the previous version accounts for every event. A crash,
a timeout, swapped versions or a partial match is not a reproduction.

- A reproduction is an exact sampled signature match: it needs the faulty version's signed per-id error (lost, duplicated with excess
  count, partial, extra) to equal production's, and the control's to be empty, so correct rows must
  stay correct. A replay that changes the control's inputs (the unknown-PIN case) is labelled
  `counterfactual_input`, separately from identical-input replays.
- Production's side of that comparison is measured over the sampled ids only (rows expected in the
  sample against rows downstream plus rows in declared rejection models). Ids that appear
  downstream from outside the sample are not observed, so a proof speaks for its sample, not the
  whole batch. The replay scope comes from the parsed SQL of both versions (sqlglot): one relation
  with row-at-a-time filters is replayed on a sample; window functions, aggregates, DISTINCT, GROUP
  BY, HAVING, QUALIFY, LIMIT, set operations or a subquery over the same relation force a whole-batch
  replay, where unexpected downstream and rejection-only ids count as extra; a join, a second
  relation or SQL that doesn't parse means no causal replay at all (discrepancy-only). If the whole
  batch is over the cap or unreadable, Chronicle abstains rather than sampling. A replay never counts as
  a reproduction when production shows no defect. This is a conservative classifier for these
  shapes, not general SQL dependency inference.
- Retrieved Python (for example `ingest.py`) is **not executed by default**: the proof is
  `discrepancy_only` (confidence capped at 0.75). With `CHRONICLE_PYTHON_REPLAY=sandbox` it runs inside an
  OS sandbox, one process per version. That sandbox is partial containment, not a hardened jail: new user, mount and
  network namespaces (`unshare -rmn`), tmpfs over `/home`, `/mnt`, `/tmp` and `/root`, no network
  interface, empty environment, `python3 -I -S`, CPU/memory/file limits. The runner checks its own
  isolation before touching the code. If that sandbox can't be created, the code is never run and
  the proof is labelled `discrepancy_only` (confidence capped at 0.75). The sandbox's isolation is
  checked by the runner itself and by Chronicle's tests; it has not been tested by an outside reviewer
  running hostile code.
- dbt SQL replays in an in-memory DuckDB with external access off and the configuration locked.

Each proof writes `<id>_bundle.json` (inputs hash, both versions, expected and observed defect,
outcome), `<id>_discrepancy.sql` and `<id>_test_proof.py`, which reruns both versions through the same sandbox (set `CHRONICLE_HOME` to this repo; without a sandbox it skips as discrepancy-only). The SHA-256 of
each artifact is recorded in the hash-chained evidence store. Comment-only, docstring, layout and
docs changes are recognised as behaviour-neutral (AST, parsed YAML, comment-stripped SQL) and are
never blamed.

## Guarantees

- **Read-only.** The investigator never opens the live warehouse. It works on a per-incident copy,
  chmod 0444, opened with `duckdb.connect(read_only=True)`, `enable_external_access=false` and
  `lock_configuration=true` (extension autoload off). DuckDB enforces this, not a SQL parser. Tools
  are allowlisted (`investigator/tools/__init__.py`), git access is limited to `log`, `show`,
  `diff`, `rev-parse` and `rev-list`, and there is no tool that writes. `tests/test_readonly.py`
  shows that INSERT, UPDATE, DELETE, CREATE, DROP, COPY, ATTACH, file reads, extension installs and
  re-enabling external access all fail, and that an investigation leaves the live warehouse
  unchanged.
- **Isolation.** Fault injection is a separate package. `investigator/__init__.py` installs an
  import guard that refuses `chronicle_platform.faults` and `chronicle_platform.scenarios` from any
  investigator module; `tests/test_isolation.py` checks the guard and scans the investigator source.
- **Evidence.** Every tool call is stored with an id, tool, arguments, query, timestamp and a SHA-256
  of its content. A claim that cites an id not in the store, or a record whose hash no longer
  verifies, is rejected in code, whoever wrote the claim.
- **Masking.** Aadhaar numbers, PAN, GSTIN, Indian mobile numbers, email addresses and credentials
  (bearer tokens, api_key/token/password values, sk-/ghp_/AKIA keys) are masked before anything
  reaches the evidence store, the model or a report, by pattern and by field name (dict keys too),
  including values stored as numbers. Masked values carry a scoped pseudonym such as
  `[MOBILE#dpakmc...]` (128 bits, letters only): an HMAC under a per-process secret and the incident id, so equal values stay
  equal inside one investigation without being reversible or linkable across incidents
  (`investigator/masking.py`, `tests/test_masking.py`).
- **Plain data only.** Reconciliation refuses a view that reads files, URLs, settings or the clock,
  and a generated `event_id`/`batch_date` column (`tests/test_relation_guard.py`). The blind
  benchmark hashes every platform input before and after each investigation.
- **Tamper evidence.** Evidence records are hash-chained (each covers the previous record's hash) and
  the report is sealed with an envelope hash over all evidence plus the report body
  (`scripts/verify_report.py`, `tests/test_tamper.py`).
- **No false all-clear.** A failed, missing or empty run, a volume drop, missing run logs, no healthy
  baseline or an alerting dataset outside every contract can never be cleared as a false alarm
  (`tests/test_triage.py`). Every report carries `domain`, `severity` and `evidence_gaps`.
- **Zero is not missing evidence.** Empty, successfully decoded source tables retain their typed
  schema without inventing records. A valid zero-event batch with a manifest and run record can
  be reported as an empty-batch incident. Missing or structurally corrupt required source data
  instead produces a sealed `insufficient_evidence` report and a stage-specific evidence gap,
  without a model narrative or remediation recommendation. Malformed JSON/JSONL or invalid encoding
  is never silently skipped; the failure marker records safe relative source, date and line where
  known. Empty IAM and reference-version files are incomplete evidence, not proof of no changes.
  Failure to persist a report is
  still an execution error, never a successful investigation.
- **Pinned lineage.** Contracts are read as a DAG from the pipeline repo at the failing run's commit,
  so a later edit can't change what is reconciled.
- **Demo routes locked.** The API is read-only unless `CHRONICLE_DEMO=1` and a token are set; demo runs
  only answer on localhost and each run gets its own runtime directory.

## Using a model

By default Chronicle runs a deterministic planner and calls no model. To add one, point it at any
OpenAI-compatible endpoint:

```bash
export CHRONICLE_LLM_BASE_URL=http://localhost:8080/v1   # llama.cpp server, or a vLLM endpoint
export CHRONICLE_LLM_MODEL=<model name>
export CHRONICLE_LLM_API_KEY=<key>                       # optional
```

The model investigates in up to `CHRONICLE_LLM_ROUNDS` (default 4) rounds. Each round it sees the
findings, Chronicle's hypotheses with their check results and the evidence so far, and returns one
action as strict JSON (JSON-schema structured output, falling back to JSON mode): run an allowlisted
read-only probe that would separate two hypotheses, propose a hypothesis, ask for evidence Chronicle
couldn't collect, stop, or abstain. Probes are recorded like any other evidence; invalid or repeated
calls are refused and recorded. Proposals go through the same critic and replay as Chronicle's own,
and a model-proposed cause is accepted only if a replay reproduces it; otherwise it stays a lead.
A proposal can't turn an observation (for example "rows changed after ingest") into a cause.

The model never sets a verdict or a confidence, and its narrative is stored beside the deterministic
summary, never instead of it, and only if every citation is in the store. `bench/model_ablation.py`
runs each incident with the model off and on and reports, per case, whether the verdict changed and
whether the model collected evidence the fixed plan didn't, whether an accepted cause relied on it,
and whether it proposed a cause the checks accepted. Prompts are masked, every call is logged to
`runtime/llm_calls.jsonl` (see [docs/AI_USAGE.md](docs/AI_USAGE.md)), and the CI workflow that uses
the model key runs only when started by hand (workflow_dispatch), never on pushes or pull requests.

## Data

The PIN directory is a synthetic sample with the same columns as the All India Pincode Directory,
because the official file couldn't be downloaded from the build environment.
`chronicle_platform.seed.load_pincode_csv` loads the real CSV; pass it as
`Runtime.setup(pincode_csv=...)`. Shipment events and the PII inside them are synthetic; the fake
Aadhaar, PAN, GSTIN and mobile values exist so the masking layer has something to mask.

## Benchmark

Two benchmarks, both scored against ground truth the investigator never sees:

- `bench/blind_benchmark.py` draws cases from a random seed (printed for replay) that mix real
  faults with mechanisms no named cause covers, comment-only decoy commits in the same and other
  files, lying log lines, an independent branch fault, operational failures and genuine false
  alarms. The oracle checks the exact cause identity (commit sha, region or stage), not category
  keywords. See [historical benchmark reports](bench/server_validation/README.md).
- `bench/run_benchmark.py` is the scenario generator, kept as a regression check.

A historical deterministic investigator evaluation covers 80 blind cases across four 20-case seeds: **80/80 exact and safe, 80/80 unchanged inputs, 62/62 applicable first-stage localisations**, and median investigation latencies of 1.25–1.34 seconds. The suite passed 449 tests with 17 intentional sandbox-dependent skips. Judge seed 4242 scored EXACT/safe. Four verified examples contain 141 evidence records and six referenced proof artifacts. These retained metrics apply only to that historical Level 1 runtime snapshot, with model calls disabled; they are not a new measurement of the Level 2 release. See [verification report and hashes](bench/server_validation/README.md).

These are synthetic tests, not a production accuracy or latency guarantee. Three seeds are regression cases and one is fresh; a generator written by the team does not establish cross-platform generalisation. Model contribution to end-to-end diagnosis is not demonstrated; the deterministic engine makes decisions and the optional model is advisory. The measured model experiments and limitations are in [AI usage](docs/AI_USAGE.md). Permission changes cannot be replayed read-only; unsupported mechanisms remain leads or abstentions, not fabricated conclusions.

## Repository layout

```
chronicle_platform/   demo platform: synthetic data, pipeline template (ingest.py, dbt, iam.tf), runtime,
                   scenarios; faults/ holds the injectors and is off limits to the investigator
monitor/alert.py   independent business-integrity monitor that raises the alert
investigator/      Chronicle: graph.py (workflow), engine.py (reconcile, localise, correlate, hypotheses,
                   critic, confidence), proof.py, llm.py, snapshot.py, readonly.py, evidence.py,
                   masking.py, tools/
remediation/       evidence-bound planner, validation, sealed package and human decision
api/               FastAPI app and the one-page UI
scripts/           level2_demo.py, level2_handoff.py, judge.py, remediation.py,
                   run_scenario.py, investigate_latest.py, verify_report.py, render_report.py
bench/             benchmark runner and results
tests/             read-only, isolation, evidence, masking, hero and API tests
docs/              LEVEL2-DEMO.md, technical design PDF/Markdown, verification, manifest,
                   DESIGN.md, SLIDES.md, AI_USAGE.md
```

## Level 2: evidence-bound remediation review

Recommendations are built from a verified Level 1 report. The deterministic planner ties each proposal to evidence IDs and includes affected scope, risk, impact, validation criteria, rollback and limitations. The reviewer verifies the package seal, the report/evidence log, and artifact hashes before a decision. For supported identical-input, row-local SQL witnesses, the validator replays the faulty and control SQL against masked data in an isolated in-memory DuckDB, without executing retrieved Python. This checks the captured witness only, not a production patch.

Code or access changes without executable validation, counterfactual reference-data proposals, discrepancy-only retry evidence, unsupported SQL and uncertain diagnoses require further review; they cannot pass the approval gate. False alarms require no change. Approval is permitted only when all recommendations have validated status, unchanged source inputs and their exact sealed review revision is bound to the replay; exact source diffs are reconstructed only from cited, retrieved before/after evidence. A missing parent or file makes the revision unavailable, even if an archived witness validates. Schema 1 packages must be rebuilt from their original sealed reports and reviewed under schema 2. Decisions bind the exact package SHA-256, require an explicit actor and reason, and are written separately; actor identity is self-declared, not authenticated. **Nothing is executed, even after approval.**

```bash
python scripts/remediation.py --root examples/novel_stg build examples/novel_stg/reports/INC-20261220-novel_stg.json --output /tmp/chronicle-review
python scripts/remediation.py --root examples/novel_stg verify /tmp/chronicle-review/package.json
# The operator independently reviews the package and supplies its exact printed hash.
# Archived SQL witness validates but its exact revision is unavailable; approval is blocked.
python scripts/remediation.py --root examples/novel_stg decide /tmp/chronicle-review/package.json request_changes --actor 'Reviewer' --reason 'Retrieve the exact review revision'  --sha256 REVIEWED_HASH --output /tmp/chronicle-decision
```

Output directories must be new and outside the source proof root. Use `reject` or `request_changes` instead of approval if validation is insufficient. The read-only API `GET /api/incidents/{incident_id}/remediation?format=json` (or `?format=markdown`) builds a package for the selected runtime (`run` query parameter when needed); there is no API execution or approval endpoint. Files and API responses are advisory artifacts, not authorisation to edit production infrastructure.

Historical Level 2 verification: **95 focused tests and 4 subtests passed; all four example packages verified** at the documented implementation snapshot. Re-run the current tests and examples before claiming release-level verification. The novel SQL witness validated, the retry proposal required review, the uncertain incident abstained, and the healthy case required no change. Under that earlier policy, synthetic approval of the SQL witness succeeded; this is historical only. Schema 2 rejects approval of every archived package, including that witness, because the exact review revision is unavailable. See [Level 2 verification](docs/Chronicle-Level2-Verification.md).

## Team

**Team Maattraan | St. Joseph’s College of Engineering, Chennai**

- Allen Joseph G (team leader)
- Sreesanth R
- Gaurrov S Narayanan
- Harini G

Team Maattraan owns the project direction, design choices, acceptance criteria and submission decisions. AI-assisted implementation and evaluation are transparently documented in [docs/AI_USAGE.md](docs/AI_USAGE.md), separate from the project’s main technical narrative.


## Submission materials

- [Technical design (previous PDF, 4 pages)](docs/Chronicle-Technical-Design.pdf) and [editable Markdown](docs/Chronicle-Technical-Design.md); regenerate the PDF against the final integrated release.
- [Live demo, judge snapshot mode and reproducibility](docs/LEVEL2-DEMO.md).
- [Submission checklist and scope](docs/Chronicle-Submission-Manifest.md).
- [AI usage declaration with measured runtime tokens](docs/AI_USAGE.md).
- [Independent server benchmark reports with hashes](bench/server_validation/README.md).
- [Sealed Level 1 evidence examples](examples/README.md).

Level 1 supplies diagnosis and reproducible evidence. Level 2 supplies scoped remediation recommendations, validation and an explicit human decision record. No changes are applied by Chronicle. The presentation is prepared separately.

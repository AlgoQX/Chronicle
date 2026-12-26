# Chronicle Level 2: reproduce, inspect, stop

This is a runnable synthetic demonstration, not a claim of production integration. The framework
plans, gathers and tests evidence without a model by default; an optional model may suggest
investigation actions but cannot decide the verdict, confidence or human approval.

## One command per live case

From a clean checkout use Python 3.11+, Git and a supported local shell. Setup installs
`requirements.lock`; dependencies must already be installed for an offline demonstration.
After setup the named demos use no external model service or external data:

```sh
make setup
make demo                          # hero, seed 1: equal-count corruption
make demo SCENARIO=novel_stg       # seed 1: staging SQL witness
make demo SCENARIO=dbt_failure     # seed 1: recorded build failure and evidence-bound review
```

`make demo` invokes `scripts/level2_demo.py`, not the legacy Level 1 scenario runner.
The generator creates a **new** disposable platform inside a unique run directory. The default
output parent is `runtime/level2-demos/`, or set one explicit parent with
`python scripts/level2_demo.py --scenario hero --seed 1 --output-parent /tmp/chronicle-demos`.
The demo disables `CHRONICLE_LLM_BASE_URL`, `CHRONICLE_LLM_API_KEY`, `CHRONICLE_LLM_MODEL`
and `CHRONICLE_PYTHON_REPLAY` in the demo process. An existing runtime is never overwritten.
The generator's ground-truth file is removed from the disposable platform before the investigator
runs. This named fixture is not an independent blind accuracy benchmark.

Each successful run prints:
1. The verdict and actual report findings, evidence references, confidence and proof limits.
2. Verified recommendation(s), the actual validation status and package seal.
3. Absolute paths for the package and readable review, followed by
   **Stopped at human approval. Nothing was applied.**

A new run directory contains:

- `platform/reports/INC-*.json` and its sibling `.evidence.jsonl`: sealed diagnosis and evidence.
- `platform/proofs/`: any referenced proof artifacts.
- `review/package.json` and `review/review.md`: verified advisory approval package,
  stored outside the evidence root. No `decision.json` is written by the demo.
- `demo_summary.json`: exact scenario, seed, source input-inventory digests before/after,
  report and package seals, actual local tool/model/token counters from the sealed report,
  validation statuses, and `decision_recorded: false`.

Expect the hero's equal-count corruption to be localised but its Python replay to remain
discrepancy-only: the package must not be approvable merely because the root cause sounds
plausible. The staging SQL case demonstrates supported witness validation on identical masked
inputs. A fresh validated witness with the matching sealed revision may be eligible for a human review decision; this is not a full production regression, rollout approval or an automatic decision. The build-failure case provides exact scoped revision evidence when available, but does not validate a successful recovered build. On unexpected failure, the command exits nonzero and must not report a
verified gate; if the fixture monitor raises no alert, no package is created.

## Verify artifacts and the human gate

Copy the actual printed report and review paths, using the same new demo workspace. In the following
examples `RUN` is the **complete path printed by the command**, not the scenario name:

```sh
RUN=... # actual printed workspace
REPORT=... # actual printed report JSON
. .venv/bin/activate
python scripts/verify_report.py "$REPORT" --full --root "$RUN/platform"
python scripts/remediation.py --root "$RUN/platform" verify "$RUN/review/package.json"
```

Open `review.md`, verify its source evidence independently, inspect impact/risk/rollback,
and check each validation status. The only write interface for human decisions is a distinct
advisory record. It requires an explicit actor, reason, exact verified package hash and a new output
directory; an approval requires all actionable recommendations to be validated with unchanged
source and an exact sealed revision diff bound to that witness. Schema 1 packages cannot
be approved or verified under schema 2; rebuild from the original report and review the new hash. Declining or requesting changes remains possible. The demo does not issue an actual
decision. No identity authentication or execution privilege follows from the decision record.

For rehearsing the policy **in a disposable synthetic run only**, a reviewer may choose to record
`request_changes` manually, supplying their actual reason and the exact verified hash:

```sh
python scripts/remediation.py --root "$RUN/platform" decide "$RUN/review/package.json" \
  request_changes --actor 'Synthetic QA reviewer' --reason 'Rehearsal, no production action' \
  --sha256 VERIFIED_PACKAGE_HASH --output "$RUN/rehearsal-decision"
```

The record contains `execution_enabled: false`. An operator must never mistake the package or
self-declared decision for permission to edit a real system.

## Judge-controlled incidents

```sh
# If a model was configured previously, make this run deterministic:
unset CHRONICLE_LLM_BASE_URL CHRONICLE_LLM_API_KEY CHRONICLE_LLM_MODEL CHRONICLE_PYTHON_REPLAY
export DO_NOT_TRACK=1
python scripts/judge.py seed 4242 --reveal
# or generate, investigate, reveal in separate invocations:
python scripts/judge.py generate 4242
python scripts/judge.py investigate RUN_ID
python scripts/judge.py reveal RUN_ID
# judge-supplied compatible platform:
python scripts/judge.py snapshot /path/to/snapshot --batch-date 2026-12-20
```

The generated judge workflow separates the truth before investigation and rechecks the report
and proposal before the Level 1 oracle scores the diagnosis. A snapshot run rejects symlinks,
works on a private copy, compares the complete original source tree digest before and afterwards,
and creates the same verified Level 2 advisory package **only if an alert is present**. The original
snapshot receives neither a report nor remediation writes. The judge output directory must not be
inside the source snapshot. A no-alert run is not scored as a diagnosis or a recommended change.

## Reproducibility and disclosure

Record the exact published code SHA, lockfile SHA-256, working tree status, Python/OS,
scenario/seed, relevant environment settings (never secrets), package/review paths and hashes,
the measured statistics from the receipt, and the success/failure exit status. Repeat on a fresh
checkout. A new invocation is not expected to have byte-identical time-dependent metadata;
each invocation produces its own sealed evidence and exact package.

Historical performance and AI usage declarations are in [server validation](../bench/server_validation/README.md)
and [AI usage](AI_USAGE.md). The historical runtime experiment SHAs may belong to a separate
development archive. Do not treat those figures as measurements of a later integrated release.
The final submission needs a fresh benchmark, test report and matching design PDF. The archived SQL witness remains validated, but lacks the exact sealed parent revision needed for approval under schema 2; the archive is for inspection, not approval.

In a separately authorised model experiment, use the explicit exact model identifier,
provider/version/build if exposed, pinned code and prompt templates, seed, bounded tool/call and
time configuration, thinking/structured-output settings, error and fallback counters and
provider usage fields. Preserve every request ledger, count unknown-usage attempts separately
and distinguish local evidence-tool invocations from model-provider requests. Never commit
credentials, private raw prompts, or personal data. No new paid inference or deployment is
needed to run this demo.

## Optional draft presentation generator

The legacy deck generator is separate from runtime setup and creates an editable **draft**, not
final submission evidence. Use a separate environment and the optional pinned dependency lock:

```sh
python3 -m venv .venv-presentation
. .venv-presentation/bin/activate
python -m pip install -r requirements.presentation.lock
python scripts/make_deck.py --output /tmp/Chronicle_Level2_Draft.pptx
```

The draft reads `docs/SLIDES.md`; refresh its outline and final references to the exact integrated
release, inspect both PPTX and PDF render, and confirm the actual approved submission links.

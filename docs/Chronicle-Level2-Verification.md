# Chronicle | Remediation and approval verification

**Historical validation date:** 23 December 2026 (IST). **Policy:** results below predate schema 2 and are retained only as historical verification. The current policy requires an exact sealed revision diff bound to replay; previous package approvals cannot authorize rebuilt packages. **Scope:** integrated Chronicle remediation application with pinned dependencies, deterministic local test environment, external model disabled, retrieved Python execution disabled. No production platform was connected or modified.

## Focused application tests

`95 passed, 4 subtests passed` in 42.20 seconds. Covered recommendation, validation, package integrity, decision policy, API and existing API regression tests.

```sh
CHRONICLE_DISABLE_SANDBOX=1 python -m pytest -q tests/test_remediation_planner.py tests/test_remediation_validation.py tests/test_remediation_package.py tests/test_remediation_api.py tests/test_api.py
```

## Historical full integration regression

- GitHub CI [run 51309105177](https://github.com/AlgoQX/Chronicle/actions/runs/51309105177), exact commit `ae3c8a3b701d8f4138008cedfc04cb1494605a91`: **498 passed and 4 subtests passed** in 277.35 seconds; sandbox availability and all CI steps passed.
- Independent cloud run, implementation snapshot `a5b3fabdb149e3effda774c38799e87dd6378d27`: **481 passed, 17 intentionally skipped (retrieved-Python sandbox disabled), 4 subtests passed** in 662.23 seconds.

Both runs cover the integrated Level 1 and Level 2 test suites. These numbers are scoped to the specified
earlier snapshots, not a measurement of later changes or a claim of production readiness. The final
submission must record a fresh full-suite run against its exact published SHA, including failure and skip counts.

## Sealed approval packages

Four example packages were freshly built and independently verified against their corresponding sealed source bundles. All four passed package verification.

| Scenario | Status | Validation | Source unchanged |
|---|---|---|---|
| Silent retry corruption | Awaiting human review | Needs review | Yes |
| Novel staging SQL fault | Awaiting human review | Validated | Yes |
| Insufficient evidence | Insufficient evidence | No actionable recommendation | No replay required |
| Healthy volume spike | No change | No actionable recommendation | No replay required |

A synthetic QA actor successfully recorded an `approve` decision for the validated SQL witness, while the unvalidated retry candidate was refused and produced no decision output. A `request_changes` decision for the retry candidate succeeded. Both accepted records explicitly contained `execution_enabled: false`. These are synthetic test decisions, not team or engineer authorization. No decision records are distributed as real approvals.

## Safety and limits

All recommendations are bound to sealed evidence. Executable remediation validation covers conservative row-local SQL only. The validator reproduces the faulty per-identity signature and tests the control candidate on the same masked data. Unverified or unsupported replay cannot be approved; full-batch, infrastructure and Python fixes require separate evidence and review. The API exposes read-only package retrieval; a CLI records an explicit human decision bound to the package hash. No apply path exists. Hashes establish integrity, not independent source authenticity or human identity. Production deployment, real organisation authorization and full-system regression remain operator responsibilities.

## Integrated schema 2 candidate verification (27 December 2026 IST)

Executable implementation: `e47fa96f8342314d6d2f4d6fd3a0312fb9f8b978` (tree `9d227358a94681627fd645ab000d606b822c73be`). The following documentation-only updates do not change the tested implementation. Combined local focused regressions: **66 passed in 29.43 s**. Includes strict source integrity, hidden contracts, bounded mocked model transport, relation guards and schema 2 remediation context. No live provider calls.

| Fresh named demo (seed 1, shared cloud) | Local tool calls | Investigator seconds | Source inventory unchanged | Validation / approval eligibility |
|---|---:|---:|---|---|
| hero | 46 | 7.53 | yes | needs_review / false |
| novel_stg | 38 | 4.46 | yes | validated / true |
| dbt_failure | 28 | 15.02 | yes | needs_review / false |

All three named runs have independently verified chain/envelope, matching evidence logs, six referenced proof artifacts, 112 evidence records, exact schema 2 package, and zero model calls/tokens. The fresh SQL witness is eligible for a human review; no actual decision was recorded or action applied. The failed-build review cites the exact `cod_amount` model revision but did not validate a recovered build. All four archived schema 1 packages reject verification, can be rebuilt as schema 2 and verify, and all four archive approval attempts are refused, including the validated archived SQL witness (no exact sealed revision). Exact full release CI and independent blind benchmark/review are still pending; no successor blind accuracy claim is made. The earlier d96987b CI and Duet's 20-case blind run are historical, not this implementation's results.

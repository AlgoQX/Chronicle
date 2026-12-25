# Chronicle | Remediation and approval verification

**Validation date:** 23 December 2026 (IST). **Scope:** integrated Chronicle remediation application with pinned dependencies, deterministic local test environment, external model disabled, retrieved Python execution disabled. No production platform was connected or modified.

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

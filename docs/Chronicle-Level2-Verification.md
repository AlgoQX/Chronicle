# Chronicle | frozen-release verification

## Historical 4b3fa41 fresh blind draw (full suite later failed)

The clean exact candidate `4b3fa41fb2ecf42070cb2b34499f956c5935de38` (tree `7cd4c5a530a1145ff444c5fb30641e15b3510926`) was evaluated once on previously unseen random seed **66873386100349984**, 20 generated incidents. **20/20 exact, safe and input inventories unchanged; 15/15 applicable first-contract localisation; zero wrong causes, missed monitor alerts or false-cleared real incidents; 0/16 decoy commits blamed and 0/7 misleading telemetry cases blamed.** Median 12.82 s / maximum 41.84 s investigator latency; total benchmark command 37m10s including generation and scoring. 789 local tool calls (mean 39.5), 809 embedded evidence records; zero model requests, transport/logical calls or prompt/completion tokens. Independent verification checked all 20 retained embedded reports and envelopes. The blind harness does not retain separate evidence sidecars or proof files; aggregate remediation approval was not scored. This is one 20-case synthetic draw, not production performance.

A separate seed-4 build-failure/comment-decoy regression scored EXACT/safe. 30 local tools, 31 evidence records, zero model; its full judge workflow reverified the report, evidence log, referenced artifacts, unchanged inputs and review package. The exact deployed model revision is an operational lead; the recovered build was not executed, so the recommendation remains `needs_review` and no decision or action occurred. These 31 records are not part of the 809 aggregate.

**4b3 later failed full suite:** 664 passes, 17 skips and 13 errors on shared-instance timezone configuration; superseded by 9dffe. See [sanitized per-case receipt](Chronicle-4b3fa41-blind-receipt.json) for original artifact hashes and exact scope. No model-lift or production deployment claim.



Historical tested code `b7750f2ca95f60f560db7366ed10be728c41d03e`, tree `254b60629b2e6140e8748587afd9780b33676a14`. Named runtime generation `86643811f0fc6af2c28fa934b338070c7bb44746`, tree `c90126ecb489a5b4c0ee80fff4c2520846f11659`; direct successor changes only `tests/test_model_loop.py`, all other tracked bytes identical. Lockfile SHA-256 `b8a5de59e93c46ab9ffcf58409f51e14f26858fbb9bb99895cb3e80f6615c42e`. Cloud Python 3.12.16, pinned dependencies, sanitized serial offline groups; JUnit node-ID reconciliation. Exact segmented source coverage receipt SHA-256 2b1d78fba47c39d9924dde63ea0f275b19cbef9c2e3277b49413a92f79dafce4; sanitized validation summary SHA-256 d6f0d53836e38eb5bb597243be43ac4e8765c78b71f0379419c200f80e779e9a.

**Historical exact code verification (b7750f2).** Four serial segmented groups covered all 649 exact pytest IDs: 632 passed, 17 explicit OS-sandbox environment skips, 7 subtests passed, zero failures/errors; all four exits 0. The earlier 8664381 monolithic run timed out and exposed a test-clock scheduling flaw; b7750f2 corrects only that test, not application logic. One previously unseen single-draw seed 21397408184509936 returned EXACT, safe: two matched causes (unknown PIN loss and UTC/IST partition), first stage int_shipment_events_valid, no wrong/missed cause or decoy/telemetry blame. 57 tools/58 evidence records, 18.63 s investigation (141 s complete judge workflow), zero provider calls/tokens, inputs unchanged. Independent static review approved the executable corrections and the test-only successor; final external Duet review of this exact package remains pending. The single judge run reverified report, sidecar, referenced proof artifacts and review package; its timezone witness was individually eligible, missing-PIN proposal needed review, no whole-package approval or decision, execution disabled. This is one synthetic case, not a 20-case accuracy claim.

Historical four named synthetic seed-1 examples generated on 8664381 (byte-identical runtime to test-only b7750f2) and verified in full (reports, sidecars and referenced artifacts, plus matching portable schema 2 packages): 149 evidence records, 6 referenced proof artifacts, 145 local evidence-tool calls; zero runtime model requests/tokens; all source inventory fingerprints unchanged; no decisions or execution.

| Scenario | Local calls | Evidence | Artifact SHA checks | Input unchanged | Package seal |
|---|---:|---:|---:|---|---|
| hero | 46 | 47 | 3 | yes | `b75d9be72069b26be30c48c872a913bdfdba27c54680120cbde37693f58a831f` |
| novel_stg | 38 | 39 | 3 | yes | `7286197d8454258b8d897e8e40b4540cb52f347607696e3dfbf2aeb3e9fa6eb7` |
| no_trail_decoy | 36 | 37 | 0 | yes | `5afcaa1efcf963c51d31168ec23d9a00f57018d9e26502c884da760034ea184b` |
| diwali | 25 | 26 | 0 | yes | `e4dbf8578c58423b083370a1ef53c53048881f72eb147fdd4b83347b69cbb8a9` |

No package contains a decision. Runtime cases are named synthetic fixtures, not blind accuracy. Source hashes show consistency, not authentic source provenance. Hero full-runtime receipt was checked during generation; the original temporary receipt was removed after a private wrapper’s archive-parent error. The portable package was rebuilt and matched the exact printed verified full-runtime SHA; original log and source-input equality are separately retained. Other three exact demo receipts were retained.

## Historical verification (separate earlier commits)


**Historical validation date:** 23 December 2026 (IST). **Policy:** results below predate schema 2 and are retained only as historical verification. The schema 2 policy requires an exact sealed revision diff bound to replay; previous package approvals cannot authorize rebuilt packages. **Scope:** integrated Chronicle remediation application with pinned dependencies, deterministic local test environment, external model disabled, retrieved Python execution disabled. No production platform was connected or modified.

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

## Historical integrated schema 2 candidate verification (27 December 2026 IST)

Executable implementation: `e47fa96f8342314d6d2f4d6fd3a0312fb9f8b978` (tree `9d227358a94681627fd645ab000d606b822c73be`). The following documentation-only updates do not change the tested implementation. Combined local focused regressions: **66 passed in 29.43 s**. Includes strict source integrity, hidden contracts, bounded mocked model transport, relation guards and schema 2 remediation context. No live provider calls.

| Fresh named demo (seed 1, shared cloud) | Local tool calls | Investigator seconds | Source inventory unchanged | Validation / approval eligibility |
|---|---:|---:|---|---|
| hero | 46 | 7.53 | yes | needs_review / false |
| novel_stg | 38 | 4.46 | yes | validated / true |
| dbt_failure | 28 | 15.02 | yes | needs_review / false |

All three named runs have independently verified chain/envelope, matching evidence logs, six referenced proof artifacts, 112 evidence records, exact schema 2 package, and zero model calls/tokens. The fresh SQL witness is eligible for a human review; no actual decision was recorded or action applied. The failed-build review cites the exact `cod_amount` model revision but did not validate a recovered build. All four archived schema 1 packages reject verification, can be rebuilt as schema 2 and verify, and all four archive approval attempts are refused, including the validated archived SQL witness (no exact sealed revision). At that historical snapshot, successor validation was pending. The earlier d96987b CI and Duet's 20-case blind run are historical, not this implementation's results.

## Exact frozen-source coverage and artifact receipts

| Serial group | Exact IDs | Pass | Environment skips | Subtests |
|---|---:|---:|---:|---:|
| G1 | 82 | 82 | 0 | 0 |
| G2 | 120 | 120 | 0 | 0 |
| G3 | 368 | 351 | 17 | 7 |
| G4 | 79 | 79 | 0 | 0 |
| Total | 649 | 632 | 17 | 7 |

All four exited 0; the 17 skips reflect a cloud environment whose OS namespace sandbox probe could not confirm isolation. This is not a no-skip result or evidence of sandbox execution. Exact coverage and fresh unseen-seed evidence hashes are preserved in [machine-readable validation summary](Chronicle-b7750f2-validation-summary.json) (SHA256 d6f0d53836e38eb5bb597243be43ac4e8765c78b71f0379419c200f80e779e9a). Named examples are separately recorded in [generation receipt](Chronicle-8664381-named-demo-receipt.json); the hero original transient receipt was not retained, but the rebuilt portable package matches the original successful run's printed package seal and before/after source equality. The other three original receipts were retained privately. No decision or execution was made.

Historical example compatibility rerun on the staged documentation-only successor of b7750f2: 70 passed, 7 subtests passed, exit 0. All four portable report/sidecar/proof and package verifiers passed separately.

## Exact final executable verification

Exact full regression: 703 collected IDs; 686 passed, 17 environment-dependent OS sandbox skips, 7 subtests passed, zero failures/errors, exit 0 in 2477.83 s. Skips do not establish retrieved-Python OS isolation.

Exact same-seed regression 66873386100349984 (not fresh unseen): 20/20 exact, 20/20 safe, 20/20 unchanged; 15/15 applicable localisation; 0 wrong, 0 monitor misses, 0 false clears; 0/16 decoys and 0/7 misleading telemetry blamed. 789 local tools, 809 embedded evidence, zero model, median 14.13 s/max 24.13 s investigator. Embedded report evidence and envelopes independently verified 20/20; aggregate external sidecars/proofs not retained. Total replay command 35m55s; separate seed4 full-judge EXACT/safe, needs_review, recovered build not executed.

Four named seed-1 synthetic examples on exact 9dffe5980fca248dc69a648d85eb43c2050c7e5d: 145 local tools, 149 evidence records, 6 referenced hashed artifacts. Report/sidecar/proof and advisory JSON/Markdown packages verified, unchanged input inventories, zero model calls/tokens, no decisions or execution.

External final sign-off is separate; do not infer production readiness or submission.

Current documentation/example compatibility: 70 tests and 7 subtests passed (15.86 s, exit 0). All four portable report/sidecar/hashed-proof bundles and all four exact package verifications passed. The archived regression fixtures are byte-identical. Four-page A4 technical design and ten-slide editable deck/PDF were rendered, checked and visually inspected. See [exact final validation summary](Chronicle-9dffe-final-validation-summary.json) for raw digest receipts. No hosted judge deck, real approval, or publication is implied.

For the subsequent exact-candidate fresh draw and the UTC/IST, held-out fault and approval checks reported by the separate AI review by Claude (an assistant that also helped on this project), see [fresh verification](Chronicle-Fresh-Blind-Verification.md). These are separate synthetic evaluations, not production certification.

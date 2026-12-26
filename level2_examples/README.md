# Chronicle remediation review examples

These four retained schema 2 packages are rebuilt from archived, unchanged sealed reports using the current Level 2 policy. All four rebuilds verified. Previous schema 1 packages are rejected and must be rebuilt from their original sealed reports; their hashes cannot authorize the rebuilt package. No production change or actual human approval occurred. Use `make demo` for a fresh report and package.

| Scenario | Package status | Validation | Decision boundary |
|---|---|---|---|
| [Silent retry corruption](hero/review.md) | Awaiting human review | Needs review; a causal replay has not been established | Approval blocked; investigate or request changes |
| [Novel staging SQL fault](novel_stg/review.md) | Awaiting human review | Validated on a sealed, masked witness in isolated memory | Approval blocked: exact parent revision unavailable in the archived report |
| [Insufficient evidence](no_trail_decoy/review.md) | Insufficient evidence | No actionable candidate | Collect more evidence; approval blocked |
| [Healthy volume spike](diwali/review.md) | No change | No change recommended | Continue monitoring; approval blocked |

From the repository root, independently verify the package and reproduce its validation against the exact source bundle:

```sh
python scripts/remediation.py --root examples/novel_stg verify level2_examples/novel_stg/package.json
```

The verifier checks report and evidence integrity, re-derives the recommendation, and repeats supported sandbox validation. It refuses altered packages, source artifacts, earlier policy packages and unsupported approval requests. All four archived packages refuse approval; a validated SQL witness is not enough to establish the exact reviewed revision. The approval record is hash-bound and explicitly non-executing; an actor name is self-declared, not authenticated identity. Operators must independently determine production provenance, impact, and authorization.

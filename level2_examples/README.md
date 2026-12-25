# Chronicle remediation review examples

These four retained example packages were derived from the sealed Chronicle evidence bundles using the Level 2 package builder. No production change or actual human approval has occurred. The final integrated release needs regenerated packages against its own report artifacts and policy; use `make demo` for a new reproducible review.

| Scenario | Package status | Validation | Decision boundary |
|---|---|---|---|
| [Silent retry corruption](hero/review.md) | Awaiting human review | Needs review; a causal replay has not been established | Approval blocked; investigate or request changes |
| [Novel staging SQL fault](novel_stg/review.md) | Awaiting human review | Validated on a sealed, masked witness in isolated memory | Eligible for a human review decision, not deployment |
| [Insufficient evidence](no_trail_decoy/review.md) | Insufficient evidence | No actionable candidate | Collect more evidence; approval blocked |
| [Healthy volume spike](diwali/review.md) | No change | No change recommended | Continue monitoring; approval blocked |

From the repository root, independently verify the package and reproduce its validation against the exact source bundle:

```sh
python scripts/remediation.py --root examples/novel_stg verify level2_examples/novel_stg/package.json
```

The verifier checks report and evidence integrity, re-derives the recommendation, and repeats supported sandbox validation. It refuses altered packages, source artifacts or unsupported approval requests. The approval record is hash-bound and explicitly non-executing; an actor name is self-declared, not authenticated identity. Operators must independently determine production provenance, impact, and authorization.

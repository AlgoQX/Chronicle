# Chronicle | submission checklist

**Event:** Shaastra FedEx Hackathon 2027, IIT Madras • Self-Healing Platform  
**Team:** Maattraan • Allen Joseph G (leader), Sreesanth R, Gaurrov S Narayanan, Harini G  
**Target code:** [AlgoQX/Chronicle](https://github.com/AlgoQX/Chronicle), private.

This checklist records deliverables, not proof of submission. Confirm organiser access to the private repository and actual upload/link acceptance before submitting.

| Requirement | Deliverable | State |
|---|---|---|
| Code / repository URL | Root README, `chronicle_platform/`, `monitor/`, `investigator/`, `api/`, `tests/`, `requirements.lock`, `Makefile` | Implementation prepared; judge access must be confirmed |
| README / setup and usage | Root `README.md`, lockfile and Makefile | Included in implementation |
| Technical design document | `docs/Chronicle-Technical-Design.pdf` (4 pages), matching `docs/Chronicle-Technical-Design.md`; repository `docs/DESIGN.md` | Standalone PDF prepared for upload |
| Approval package(s) | Level 1 sealed evidence reports; Level 2 `scripts/remediation.py`, `remediation/`, read-only package API | Recommendations with risk, blast radius, rollback, scoped validation, and hash-bound human decision; no execution path. Verification: [95 focused tests, 4 subtests, four verified packages](Chronicle-Level2-Verification.md) |
| Reasoning traces and evidence | Four sealed report bundles in `examples/hero/`, `examples/novel_stg/`, `examples/no_trail_decoy/`, `examples/diwali/`; evidence JSONL, referenced proof artifacts, REPORT.md | 4/4 offline report verification, 141 evidence records, 6 referenced hashed artifacts; unreferenced discrepancy SQL is not covered by artifact verification |
| AI usage declaration | `docs/AI_USAGE.md` | Completed: eight recorded model-enabled runs and exact counters from one Claude development session; other development totals are unavailable. Review before submission. Measured model evaluations and their limits are disclosed separately |
| Presentation link/file | `docs/SLIDES.md` is an outline, not a hosted presentation | **Paste the actual approved deck link into the form; verify judges can open it** |
| Submission confirmation | Unstop Level 1 form at official event link | Pending final team submission and receipt |

### Evidence and reproducibility

Example command (run from the repository root):

```bash
python scripts/verify_report.py examples/hero/reports/INC-20261220-hero.json --full --root examples/hero
```

The sealed examples have these machine verdicts: hero = incident (retry replay, discrepancy-only under the default); novel_stg = incident (novel staging SQL fault, reproduced); no_trail_decoy = insufficient evidence (observational); diwali = false alarm. The reasoning traces are executed tool summaries, critic outcomes, and evidence references, not private model chain-of-thought.

### Claims to use

- Current synthetic deterministic blind benchmarks (four 20-case batches): 80/80 exact and safe, 80/80 input snapshots unchanged, 62/62 applicable localisation, 1.25–1.34 s median investigation. Fresh seed 20855078963797 and evidence-gate regression seed 105986028284983 each passed 20/20.
- Exact tested runtime revision `7c5e837b76b77b43fb4ecb03a26ae020d725e2f1`: 449 tests passed, 17 intentional skips; judge seed 4242 scored EXACT and safe. The deterministic suite includes a regression for misleading retry telemetry. Model usage and measured evaluation limitations are separate in AI_USAGE.md.
- Measured live-model benchmark: 19/20 on Muse; subsequent fix validated using mocked checks, not a live-model rerun.
- Report/bundle checks verify internal integrity, not independently authenticated source data. Python replay is off by default. Same-UID oracle caveat remains. No production integration or rollout safety is claimed. Level 2 validates only supported sealed SQL witnesses; other proposals need review and cannot be approved. Human identity is self-declared; no execution follows approval.

Official event: https://unstop.com/hackathons/shaastra-fedex-hackathon-2027-iit-madras-1866058

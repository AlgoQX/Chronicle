# Chronicle | submission checklist


**Event:** Shaastra FedEx Hackathon 2027, IIT Madras • Self-Healing Platform  
**Team:** Maattraan • Allen Joseph G (leader), Sreesanth R, Gaurrov S Narayanan, Harini G  
**Target code:** [AlgoQX/Chronicle](https://github.com/AlgoQX/Chronicle).

This checklist records deliverables, not proof of submission. Confirm organiser access to the repository and actual upload/link acceptance before submitting. This is a preparation checklist, not a submission receipt.

| Requirement | Deliverable | State |
|---|---|---|
| Code / repository URL | Root README, `chronicle_platform/`, `monitor/`, `investigator/`, `api/`, `tests/`, `requirements.lock`, `Makefile` | Implementation prepared; judge access must be confirmed |
| README / setup and usage | Root `README.md`, lockfile and Makefile | Included in implementation |
| Technical design document | `docs/Chronicle-Technical-Design.pdf` (four-page frozen-code design), `docs/Chronicle-Technical-Design.md`; repository `docs/DESIGN.md` | Exact four A4 pages rendered and visually inspected; team approval and judge access pending |
| Approval package(s) | Level 1 sealed evidence reports; Level 2 `scripts/remediation.py`, `remediation/`, read-only package API | Recommendations with risk, blast radius, rollback, scoped validation, and hash-bound human decision; no execution path. Schema 2 requires exact sealed revision evidence and replay binding; all four exact current packages verified; eligibility is captured witness only. Legacy fixtures remain separate. [Exact and historical verification](Chronicle-Level2-Verification.md) |
| Reasoning traces and evidence | Four sealed report bundles in `examples/hero/`, `examples/novel_stg/`, `examples/no_trail_decoy/`, `examples/diwali/`; evidence JSONL, referenced proof artifacts, REPORT.md | Exact current reports, evidence sidecars and referenced proofs verified. |
| AI usage declaration | `docs/AI_USAGE.md` | Historical measured model runs and exact counters from one retained Claude development session; additional counters unavailable. Exact current deterministic suite, replay and examples report zero runtime model usage; team final declaration review pending. Measured model evaluations and their limits are disclosed separately |
| Presentation link/file | Editable ten-slide exact candidate deck and PDF prepared privately; outline `docs/SLIDES.md` | **Paste the actual approved deck link into the form; verify judges can open it** |
| Live demo | `make demo`, `make demo SCENARIO=novel_stg`; [live demonstration and judge snapshot](LEVEL2-DEMO.md) | Rehearse the exact integrated release; check actual JSON and Markdown artifacts and no-execution handoff |
| Submission confirmation | Unstop Level 2 form, official event link | Pending final team submission and receipt |

### Evidence and reproducibility

Example command (run from the repository root):

```bash
python scripts/verify_report.py examples/hero/reports/INC-20261220-hero.json --full --root examples/hero
```

Current named examples have these machine verdicts: hero = incident (retry replay, discrepancy-only under the default); novel_stg = incident (novel staging SQL fault, reproduced); no_trail_decoy = insufficient evidence (observational); diwali = false alarm. The reasoning traces are executed tool summaries, critic outcomes, and evidence references, not private model chain-of-thought.

### Historical claims (do not use for current candidate)

**Historical 4b3fa41 fresh blind draw:** exact `4b3fa41`, seed 66873386100349984, 20/20 exact/safe/unchanged; 15/15 applicable localisation; 0 wrong causes/false clear/monitor misses, 0/16 decoys and 0/7 misleading telemetry cases blamed. 12.82 s median, 41.84 s max investigation; 789 local tools, 809 embedded evidence records; zero model calls/tokens. Embedded reports verified, separate external artifacts not retained by aggregate runner. 4b3 predecessor results only; current 9dffe results below. Synthetic benchmark only.


- Historical tested code `b7750f2ca95f60f560db7366ed10be728c41d03e`, tree `254b60629b2e6140e8748587afd9780b33676a14`. Named runtime generation `86643811f0fc6af2c28fa934b338070c7bb44746`, tree `c90126ecb489a5b4c0ee80fff4c2520846f11659`; direct successor changes only `tests/test_model_loop.py`, all other tracked bytes identical. **Historical exact code verification (b7750f2).** Four serial segmented groups covered all 649 exact pytest IDs: 632 passed, 17 explicit OS-sandbox environment skips, 7 subtests passed, zero failures/errors; all four exits 0. The earlier 8664381 monolithic run timed out and exposed a test-clock scheduling flaw; b7750f2 corrects only that test, not application logic. One previously unseen single-draw seed 21397408184509936 returned EXACT, safe: two matched causes (unknown PIN loss and UTC/IST partition), first stage int_shipment_events_valid, no wrong/missed cause or decoy/telemetry blame. 57 tools/58 evidence records, 18.63 s investigation (141 s complete judge workflow), zero provider calls/tokens, inputs unchanged. Independent static review approved the executable corrections and the test-only successor; final external Duet review of this exact package remains pending. The single judge run reverified report, sidecar, referenced proof artifacts and review package; its timezone witness was individually eligible, missing-PIN proposal needed review, no whole-package approval or decision, execution disabled. This is one synthetic case, not a 20-case accuracy claim.

Historical four named synthetic seed-1 examples generated on 8664381 (byte-identical runtime to test-only b7750f2) and verified in full (reports, sidecars and referenced artifacts, plus matching portable schema 2 packages): 149 evidence records, 6 referenced proof artifacts, 145 local evidence-tool calls; zero runtime model requests/tokens; all source inventory fingerprints unchanged; no decisions or execution.

- Historical synthetic deterministic blind benchmarks (four 20-case batches): 80/80 exact and safe, 80/80 input snapshots unchanged, 62/62 applicable localisation, 1.25–1.34 s median investigation. Fresh seed 20855078963797 and evidence-gate regression seed 105986028284983 each passed 20/20.
- Archived historical runtime revision `7c5e837b76b77b43fb4ecb03a26ae020d725e2f1` (not a published checkout target): 449 tests passed, 17 intentional skips; judge seed 4242 scored EXACT and safe. The deterministic suite includes a regression for misleading retry telemetry. Model usage and measured evaluation limitations are separate in AI_USAGE.md.
- Measured live-model benchmark: 19/20 on Muse; subsequent fix validated using mocked checks, not a live-model rerun.
- Report/bundle checks verify internal integrity, not independently authenticated source data. Python replay is off by default. Same-UID oracle caveat remains. No production integration or rollout safety is claimed. Level 2 validates only supported sealed SQL witnesses; approval additionally requires an exact sealed revision diff bound to the witness. Other proposals need review and cannot be approved. Human identity is self-declared; no execution follows approval.

Official event: https://unstop.com/hackathons/shaastra-fedex-hackathon-2027-iit-madras-1866058

### Final submission checklist (not a submission receipt)

- Record the exact published SHA, platform, lockfile digest, commands, seed/configuration and exit status
  for the new full regression and blind benchmark run. Do not relabel historical measurements as current.
- Rebuild and verify all sealed reports and review packages against their own evidence; rehearse both
  one-command demo scenarios and one judge-controlled synthetic seed from a fresh clone.
- Render the final design (at most four pages), review deck, and honest usage declaration from verified evidence;
  check the actual submission form and team-approved links.

- Confirm explicit team licence/NOTICE consent, remaining development AI disclosures and approved hosted deck link. No licence adopted, form submitted or deck link invented by this verification.

## Exact final executable verification

Exact full regression: 703 collected IDs; 686 passed, 17 environment-dependent OS sandbox skips, 7 subtests passed, zero failures/errors, exit 0 in 2477.83 s. Skips do not establish retrieved-Python OS isolation.

Exact same-seed regression 66873386100349984 (not fresh unseen): 20/20 exact, 20/20 safe, 20/20 unchanged; 15/15 applicable localisation; 0 wrong, 0 monitor misses, 0 false clears; 0/16 decoys and 0/7 misleading telemetry blamed. 789 local tools, 809 embedded evidence, zero model, median 14.13 s/max 24.13 s investigator. Embedded report evidence and envelopes independently verified 20/20; aggregate external sidecars/proofs not retained. Total replay command 35m55s; separate seed4 full-judge EXACT/safe, needs_review, recovered build not executed.

Four named seed-1 synthetic examples on exact 9dffe5980fca248dc69a648d85eb43c2050c7e5d: 145 local tools, 149 evidence records, 6 referenced hashed artifacts. Report/sidecar/proof and advisory JSON/Markdown packages verified, unchanged input inventories, zero model calls/tokens, no decisions or execution.

External final sign-off is separate; do not infer production readiness or submission.

The subsequent fresh draw and separate AI review by Claude (an assistant that also helped on this project), including unnamed held-out and build-failure mechanisms, are documented in [fresh verification](Chronicle-Fresh-Blind-Verification.md). Do not upload real data, imply tamper-proof provenance, or treat recorded synthetic outcomes as production assurance.

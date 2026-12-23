# Chronicle Level 1 example reports

These are four newly generated sealed investigations of the synthetic platform, using the renamed runtime evaluation snapshot `7c5e837b76b77b43fb4ecb03a26ae020d725e2f1`, seed 1, deterministic planner, and retrieved Python execution disabled. The temporary evaluation snapshot identifies the exact tested code before adding generated reports; the final release contains identical runtime code. No source platform was mutated by investigation.

Each scenario contains:
- `reports/<incident>.json`: sealed verdict, findings, hypotheses, evidence references, proof information, and envelope.
- `reports/<incident>.evidence.jsonl`: hash-chained executed-tool evidence records.
- `proofs/<incident>/`: discrepancy SQL and proof artifacts where present.
- `REPORT.md`: the same report rendered as readable Markdown by `scripts/render_report.py`.

| Example | Finding | Verdict | Heuristic confidence |
|---|---|---|---:|
| [hero](hero/REPORT.md) | 10,000 in, 10,000 out; 300 missing and 300 duplicate events at ingest. Discrepancy witness only with default Python execution disabled. | incident | 75% |
| [novel_stg](novel_stg/REPORT.md) | A staging SQL filter; faulty and parent versions replayed on identical inputs; observed defect reproduced. | incident | 86% |
| [no_trail_decoy](no_trail_decoy/REPORT.md) | Loss after ingest, comment-only decoy rejected; cause cannot be established. | insufficient evidence | 40% observation |
| [diwali](diwali/REPORT.md) | Festive traffic spike; records accounted for across stages. | false alarm | 90% |

Full offline verification passed all four reports, 141 evidence records and six referenced proof artifacts. The confidence score is a heuristic, not a calibrated probability. The unreferenced discrepancy SQL is not covered by artifact verification.

Reproduce on the synthetic platform (use a separate runtime directory per scenario):

```bash
CHRONICLE_RUNTIME=/tmp/chronicle-hero python scripts/run_scenario.py hero 1
python scripts/verify_report.py examples/hero/reports/INC-20261220-hero.json --full --root examples/hero
```

Level 1 supplies diagnosis and evidence for human review. Level 2 remediation recommendations and approval packages are future work; Chronicle never applies a fix. Fan-out and pending-state handling are not implemented in Level 1.

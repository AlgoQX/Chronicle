# Chronicle Level 1 example reports

These are four retained sealed investigations from the earlier synthetic Level 1 evaluation,
using the archived runtime evaluation snapshot `7c5e837b76b77b43fb4ecb03a26ae020d725e2f1`, seed 1,
deterministic planner, and retrieved Python execution disabled. That historical evaluation SHA belongs
to the development archive and is not a checkout target in the published repository. The bundled
reports can be verified offline against their own evidence and proof files. Re-generated scenarios
on newer commits need not be byte-identical (pipeline commit IDs and timestamps can differ).
No source platform was mutated in the retained investigations.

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
make demo SCENARIO=hero SEED=1
python scripts/verify_report.py examples/hero/reports/INC-20261220-hero.json --full --root examples/hero
```

Level 1 supplies diagnosis and evidence for human review. Level 2 now supplies verified
remediation recommendations and advisory approval packages; see [the retained packages](../level2_examples/)
and [the live reproduction commands](../docs/LEVEL2-DEMO.md). Chronicle stops at the
human gate and never applies a fix. Fan-out and pending-state handling are not implemented in Level 1.

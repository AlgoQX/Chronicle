# Chronicle server validation

## Deterministic investigator validation

The archived historical Level 1 evaluation snapshot `7c5e837b76b77b43fb4ecb03a26ae020d725e2f1` (not a checkout target in the published history) required independently corroborated retry count, well-formed same-offset retry, matching failed-write evidence and exact observed lost identities before accepting a lost-write cause. The new regression test covers the mixed permission and staging fault with a contradictory retry warning. The true causes still match; the extra unsupported cause is rejected.

| Run | Seed | Exact / safe | Localised | Median investigation | JSON SHA-256 |
|---|---:|---:|---:|---:|---|
| Known | 91991621985652 | 20/20 | 15/15 | 1.34s | `eb55303126f926bd076ca2b97828af8df8f0c3f87ad954d8bfe8d2ea5ef3ae70` |
| Model-regression seed (model off) | 182708259456688 | 20/20 | 15/15 | 1.29s | `964df4f3703658660cbf93ff89e4d61039222f2edfa98c3fec1a17626297f162` |
| Evidence-gate regression | 105986028284983 | 20/20 | 16/16 | 1.25s | `195b53c11c6d6a0177c33ad0c2f7d7b71e01def9506d6cb1e9337e3f09ab7e35` |
| Fresh | 20855078963797 | 20/20 | 16/16 | 1.30s | `579f104d38b51633cddd5bbfd993c87b1d61b47ce2d7d22ceca3b356d6585bd9` |

**80/80 exact and safe**, 80/80 source snapshots byte-identical; 62/62 applicable first-stage localisations, zero wrong causes/false clearances/contradictory telemetry causes. All four containers exited successfully without OOM. Unit tests: **449 passed, 17 intentional sandbox-dependent skips**. Judge seed 4242 EXACT/safe and 4/4 newly generated example reports verified (141 evidence records, six referenced proof artifacts). All model calls were disabled. These are scoped deterministic synthetic test results; three seeds cover regressions, one fresh. These metrics apply to the specified Level 1 evaluation snapshot. Level 2 verification is reported separately in [Chronicle-Level2-Verification.md](../../docs/Chronicle-Level2-Verification.md).

A scoped regression captured misleading retry telemetry in a combined-fault case (59/60 exact before the evidence gate). The correction and fresh seed results above are the acceptance baseline. Supporting regression artifacts are retained under `before_gate_fix/`.

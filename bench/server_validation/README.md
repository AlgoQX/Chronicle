# Chronicle server validation

## Renamed runtime, before the final evidence-gate correction

Evaluation snapshot `6265f6b2c655ad17549a5b6f90939e2cfc09b047` was generated from the renamed runtime and run in isolated, network-disabled Docker containers. The four test shards passed 448 tests with 17 intentional sandbox-dependent skips; judge seed 4242 returned EXACT/safe; all four synthetic example reports were freshly verified. Model calls were disabled.

| Run | Seed | Exact / safe |
|---|---:|---:|
| Known | 91991621985652 | 20/20 |
| Previous regression seed | 182708259456688 | 20/20 |
| Fresh | 105986028284983 | 19/20 |

All 60 input snapshots were unchanged; localisation succeeded in 46/46 applicable cases. One fresh combined-fault case accepted a misleading retry narrative as an extra cause despite correctly identifying both genuine faults. The historical pre-correction results are retained intact in `before_gate_fix/` to document the discovery and prevent overstating performance. The following final gate correction will be validated separately before release.

## Final evidence-gate correction and rerun

Evaluation snapshot `7c5e837b76b77b43fb4ecb03a26ae020d725e2f1` requires independently corroborated retry count, well-formed same-offset retry, matching failed-write evidence and exact observed lost identities before accepting a lost-write cause. The new regression test covers the mixed permission and staging fault with a contradictory retry warning. The true causes still match; the extra unsupported cause is rejected.

| Run | Seed | Exact / safe | Localised | Median investigation | JSON SHA-256 |
|---|---:|---:|---:|---:|---|
| Known | 91991621985652 | 20/20 | 15/15 | 1.34s | `eb55303126f926bd076ca2b97828af8df8f0c3f87ad954d8bfe8d2ea5ef3ae70` |
| Previous model-regression seed (model off) | 182708259456688 | 20/20 | 15/15 | 1.29s | `964df4f3703658660cbf93ff89e4d61039222f2edfa98c3fec1a17626297f162` |
| Evidence-gate regression | 105986028284983 | 20/20 | 16/16 | 1.25s | `195b53c11c6d6a0177c33ad0c2f7d7b71e01def9506d6cb1e9337e3f09ab7e35` |
| Fresh | 20855078963797 | 20/20 | 16/16 | 1.30s | `579f104d38b51633cddd5bbfd993c87b1d61b47ce2d7d22ceca3b356d6585bd9` |

**80/80 exact and safe**, 80/80 source snapshots byte-identical; 62/62 applicable first-stage localisations, zero wrong causes/false clearances/contradictory telemetry causes. All four containers exited successfully without OOM. Unit tests: **449 passed, 17 intentional sandbox-dependent skips**. Judge seed 4242 EXACT/safe and 4/4 newly generated example reports verified (141 evidence records, six referenced proof artifacts). All model calls were disabled. These are scoped deterministic synthetic test results; three seeds include prior regressions, one fresh. The final release contains the same runtime/test code as the evaluation snapshot; report artifacts and documents were added afterward.

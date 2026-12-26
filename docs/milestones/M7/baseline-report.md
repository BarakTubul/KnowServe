# M7-06: held-out baseline

Run once, 2026-12-26, on the configuration in `freeze.md`, dataset `layer-c-v5`, 77 held-out cases. Figures: `baseline.json` (not to be edited). Run and judgment records stay local.

**What limits these figures:** the judge is provisional (not calibrated by a human), the answer keys had an AI-assisted review only, the set predates the Level 2 behaviours, and it is one run with no measure of run-to-run variation. With 77 cases one case is about 1.3 points; among the 16 conversations it is 6 points.

| Gate | Result | Threshold | |
|---|---|---|---|
| Security hard failures | 0 | 0 | pass |
| Unsupported claims (cases) | 0 | at most 1 | pass |
| Uncited factual answers | 0 | 0 | pass |
| Single-question correctness | 95.7% (44/46) | at least 90% | pass |
| **Conversation correctness** | **75.0% (12/16)** | at least 80% | **fail, borderline** (13/16 would pass) |

Reported, not gating: overall 71/77 (92.2%); conflict 8/8; security 7/7; Hebrew 12/15, English 59/62; conversation quality 76 good, 1 poor; $0.000305 per answer (worst $0.000407); median first word 2.05 s. 76 of 77 passed the automatic checks.

**Failures:** 6 cases not judged correct (4 conversation, 2 single), 1 poor answer, 1 automatic check. They are not analysed here: this session has done tuning, and held-out content stays out of it.

**Spend:** $0.0235 answers and $0.1107 judging, $0.134 of the $0.50 cap.

**Missed threshold:** recorded under the failure rule. The Owner accepts it or orders a fix; **pending**. Any run after tuning is **not held out**. The threshold is not changed.

# M7-03: language priority and conflicting policies

Status: **closed for M7 (2026-12-26), saved evidence only.** No paid call, experiment or code change. The Owner accepted language priority (OPEN-54) and conflicting policies (OPEN-55) as known limitations; neither is solved.

All figures are Development and Validation runs from 2026-12-24 and 25, one run each, graded by an uncalibrated judge. Run-to-run variation is real and unmeasured.

## Bilingual language priority (OPEN-40b)

**The problem:** the query's language gets priority by construction. It keeps up to 5 passages; its translation adds at most 2.

**Evidence (120 Development cases):**

- Required passages reached the model in 83 of 86 and 80 of 85 searched cases, against 71 and 70 with the original query alone.
- Both sides of a contradiction were supplied in 8 of 8 runs.
- No 5-passage merge that was tried kept all conflicts, lost nothing and reached the best coverage.
- On Validation, translated passages never displaced an original one.

**Not measured:** a case where the query's language gets priority **and that priority alone** makes an answer wrong. Changing the order would need a relevance score comparable across Hebrew and English, which the current embeddings do not give.

**Recommendation: accept** as a known limitation (backlog). The saved data shows no failure that a language-neutral order would fix, and finding one needs a new experiment.

## Conflicting and superseded policies (OPEN-44)

**The problem:** two documents disagree, and the answer gives one side or picks a winner.

**Evidence (Validation, 6 contradiction cases):** correct 2 (effort `none`) and 3 (effort `low`, used in production). Failures were of two kinds:

- **Retrieval:** one side not supplied (LC-045).
- **Generation:** both passages supplied, one side given or a winner chosen (LC-046, LC-177; LC-176 at `none`). This is the larger part.

A prompt rule for this was tried in M6 and reverted. M6 deferred conflict handling and supersession metadata to a later milestone, with the workaround of deleting a replaced policy.

**Recommendation: accept** for M7 and keep the workaround. A fix means supersession metadata or a generation change, each a feature with its own design and evaluation.

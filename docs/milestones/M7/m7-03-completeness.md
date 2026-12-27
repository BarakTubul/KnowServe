# M7-03: broad-question completeness

Status: **closed for M7 (2026-12-26).** The Owner accepted the limitation; it is **unresolved**, not solved, and is in the future backlog (OPEN-53). No variant is implemented and no further experiment is run.

## Question

Why do answers to questions that need several pages leave out required facts, and is there a fix worth its cost?

## Source and limits

The M6-B validation data (see `../M6/handoff.md`): baseline arm, the 21 primary broad questions, two runs. It is local and not committed. It used a local harness and an expanded corpus, not production. Labels were not checked by a human, and verdicts come from an AI judge.

## Where the facts are lost

| Required facts (99 per run) | Run 1 | Run 2 |
|---|---|---|
| Missing from the answer | 27 | 27 |
| of which the page was **not retrieved** | 22 | 20 |
| of which the page was retrieved and the fact left out | 5 | 7 |

**Retrieval is the main loss**, about three quarters of the missing facts.

Of the retrieval misses:

- **The right document, the wrong page:** 18 of 22 and 18 of 20.
- **Not a language effect alone:** cross-language facts missed 9 of 29; same-language 13 and 11 of 70.
- **Searches:** 18 of 21 answers searched once and 3 twice. A higher search limit did not help (M6-B).

By page, about half of the missed pages are next to a retrieved page of the same document:

| Missed required pages | Run 1 (of 21) | Run 2 (of 19) |
|---|---|---|
| One page away from a retrieved page | 11 | 9 |
| Further away in the same document | 6 | 8 |
| Document not retrieved at all | 4 | 2 |

About half of the retrieved pages (72 of 143, 76 of 149) come from documents with no required page.

## Candidate fixes

| Candidate | Upper bound from this data | Cost |
|---|---|---|
| A. Add the neighbouring pages of each hit | about half of the missed pages | 5.5 more pages per answer on average (maximum 11), roughly 80% more passage text |
| B. More results per search | unknown; needs a replay | more passage text, more from unrelated documents |
| C. Prefer further pages of the best-matching documents within the same total | unknown; needs a replay | no added text; may drop a needed second document |
| D. Accept the limitation | none | none |

The upper bound counts pages that would be present, not facts the model would then state. Longer context can also make it leave out more.

## Retrieval replay (approved by the Owner, 2026-12-26)

A **retrieval-only replay** of the saved queries with A, B and C. Embeddings only, hard cap **$0.01**, no chat or judge calls, no product code change.

Variants, fixed before the run. A baseline search returns up to 5 passages for the query plus 2 new ones for its translation.

- **A:** the baseline passages, plus every passage on the pages next to them (same document).
- **B:** 8 passages for the query plus 2 for the translation.
- **C:** as many passages as the baseline: its first 3, then the best-scoring other passages from those documents (from the 20 nearest of each query, above the similarity floor), then the remaining baseline passages if there are too few.

Both runs' saved queries are replayed and a candidate must meet the bar in **both**.

Bar, fixed before the run:

- A candidate goes on only if it retrieves **at least half of the currently missed required pages**, loses no more than 2 pages the baseline retrieves (of 72), and keeps the permission filter unchanged.
- Among those, take the one that adds the least text.

This data is now **tuning data**. A candidate that passes must then repeat its gain on a **fresh, independently written question set**, with generation and judging, against a bar written before that run, within the $1.00 M7 budget. If nothing passes, the recommendation is D.

## Replay result (2026-12-26)

93 queries embedded, about $0.00008 by local token count. No chat or judge calls. No permission violation. The replayed baseline returned the same page totals as recorded (51 and 53 of 72); 3 individual searches differed in their results.

| Run / variant | Required pages (of 72) | Missed pages recovered | Baseline pages lost | Passage tokens per answer |
|---|---|---|---|---|
| 1 baseline | 51 | | | 2,422 |
| 1 A, neighbours | 62 | 11 of 21 (52%) | 0 | 6,490 |
| 1 B, more results | 53 | 2 of 21 | 0 | 3,533 |
| 1 C, same documents | 44 | 4 of 21 | 11 | 2,501 |
| 2 baseline | 53 | | | 2,290 |
| 2 A, neighbours | 62 | 9 of 19 (47%) | 0 | 6,314 |
| 2 B, more results | 56 | 3 of 19 | 0 | 3,349 |
| 2 C, same documents | 44 | 2 of 19 | 11 | 2,419 |

**No variant meets the bar.** A comes closest and misses it in run 2 by one page. B recovers little. C loses pages the baseline finds.

A's cost is also higher than estimated above: passage text grows about 2.7 times, not 80%, which would bear on the input estimate (OPEN-40c).

**Recommendation: D.** Accept the limitation for M7 and keep it documented. The bar is not moved after the results. A smaller form of A (for example only the following page, or neighbours of the top hits only) is a new idea suggested by this data; it would need its own bar and a fresh question set.

Decision (Owner, 2026-12-26): **accept broad-question completeness as a known M7 limitation for now** (OPEN-53). None of A, B or C is implemented, and no further experiment is started.

## Uncertainty and coverage of the investigation

- One tuning set of 21 broad questions, two runs of saved queries, a local harness and an expanded corpus; not production traffic. Labels unchecked by a human; missing facts judged by an uncalibrated AI judge.
- The replay measured retrieved pages only. It says nothing about whether the model would state the facts.
- A missed the bar by one page in one run, a margin this sample cannot resolve either way. The gate stands as declared.
- LB-39, LC-170, the two production omissions and the two-part Hebrew miss were **not examined case by case**. The production queries were not logged, so those two omissions cannot be replayed as they happened.
- The cause analysis separates retrieval from generation for the missing facts of this set only.

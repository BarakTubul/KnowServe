# M6-10: independent review record

Run 2026-12-25 by three independent read-only agents, following [the review brief](m6-10-review-brief.md). Code: `e553baf` plus the uncommitted documents.

**Result: no Critical or High finding, so the M6-10 pass bar is met.** No scope-widening or cross-department leak was found. **Fixed locally on 2026-12-25 (Owner approved):** M-1, M-2, M-3, M-4, L-1, L-3, L-7, L-8. Tests: `apps/api/tests/test_m6_review_fixes.py`. **Open:** M-5, L-2, L-4, L-5, L-6, L-9.

## Medium
| Id | Finding | Where | Evidence |
|---|---|---|---|
| M-1 | Any text the model writes before a search call makes the search be ignored. Blank text ends the turn `GENERATION_FAILED`; a preamble is saved as the finished answer, with no search and no citations (CHAT-10, CHAT-11, M6-AC08) | `apps/api/src/knowserve_api/chat/conversational.py`, tool-call branch | scripted-model probe; code read. Real-model frequency unknown |
| M-2 | Mid-answer revalidation covers only documents retrieved this turn. An answer that reworks history keeps streaming after access to that document is revoked, and ends `done`. Later turns drop it (CHAT-13, SEC-09) | same file, `revalidate` | probe; code read |
| M-3 | `KS_CHAT_REASONING_EFFORT` is shared: choosing `low` also changes the pipeline and any rollback to it, which was never evaluated at `low` (M6-AC03) | `settings.py`, `infra/terraform/gcp_cloud_run.tf` | code read |
| M-4 | ADR 0017 shows passes for gates the report tool prints as "not judged" (incomplete baseline). The reviewer found the reasoning sound, but the deviation is not stated (M6-AC17) | ADR 0017, `compare_report.py` | script |
| M-5 | M6-AC15, the Owner check: **AI-assisted with Owner approval of the identified corrections, not a fully manual human review** (stated by the Owner 2026-12-25). Remaining gap: an independent case by case human check of the 97 keys (77 test and 20 sampled), Hebrew included. **Accepted as a known M6 limitation; the human pass is required in M7 before the held-out run (OPEN-48).** Independent agent review of LC-276 to LC-283: done, see below | `tests/eval/layer_c/README.md`, Review | Owner statement; `heldout/` not opened |

## Low
| Id | Finding |
|---|---|
| L-1 | A failed or cancelled settle leaves the hold on the daily total until UTC midnight (`settled` is set before the await) (M6-AC09) |
| L-2 | A call stopped before any output is charged zero, though the provider may bill input; the pipeline does the same (M6-AC10) |
| L-3 | Two allowance tests fail with `KS_TEST_POOL_SIZE=1` because they lack `needs_two_connections`; not a product defect |
| L-4 | The M6 limits cannot be set through Terraform; production gets code defaults (M6-AC11) |
| L-5 | After a switch back to `pipeline`, a pipeline answer that repeats revoked content can stay in history (M6-AC07) |
| L-6 | One failed Firebase lookup pauses re-checks for the whole instance for 60 s (AUTH-33, within OPEN-37 as documented) |
| L-7 | ADR 0017 omits what the judge was not calibrated for, that 5+2 was chosen on Development, one run per setting, and that the held-out set does not measure Level 2 |
| L-8 | ADR 0017 says an Admin gets about 320 answers a day; the 200-message cap applies first |
| L-9 | The run records behind the ADR exist only on this machine (gitignored); the spend log excludes embeddings |

## Residual risks after the fixes
| Id | Risk |
|---|---|
| R-1 | **Historical answers stay readable after access is removed. This is the approved policy, not a defect** (OPEN-11, SEC-09, CHAT-15, PROD-08; checked by `test_m4_ac15`). Only the conversation's owner can read them; citations lose their link and title, the document cannot be opened and the model is not given the answer again. New in M6: a reworked answer has no citations, so nothing shows that its source was withdrawn. The approval is for this fictional demo only, not real confidential data. Assessed 2026-12-25: does not block rollout |
| R-2 | Text already streamed when a source is withdrawn, or before a late search call, stays on screen, followed by the error. The saved `failed` answer also holds the last unsent text (under 200 characters), readable in history; saving only the sent text would close this |
| R-3 | A new revision uploaded mid-answer is not detected; visibility is checked, not the revision |
| R-4 | A search call after a complete answer now fails that answer; how often the real model does this, or writes text before searching, is unknown |

## Independent answer-key review of LC-276 to LC-283 (M6-AC15)
Run 2026-12-25 by a read-only agent on the public cases, from the full source pages. An AI review, not a human one. **Six keys ok; two with known issues.** Owner decision 2026-12-25 (OPEN-47): both stay unchanged for M6, are **not fully validated**, and must be corrected in the next dataset version. The dataset identity and the results are unchanged.

| Case | Finding | Proposed correction |
|---|---|---|
| LC-280 (Validation) | The three health plans are for the Netherlands and France only (`hr-benefits-guide-2025` p.4), and the asker's country is unknown. The history answer and the key omit this, so an answer asking "which country are you in?" may be graded as missing the expected question | Accept a question about country; add the scope to the history answer |
| LC-283 (Development, judgment call) | The key requires the effect on the user to be marked as interpretation, but the policy determines it directly (`fin-travel-policy-2025` p.2), so a plain correct answer may be marked down | Require only that a 7-hour flight does not qualify; require marking only for opinion beyond the rule |

Optional facts that could be added (no key is wrong without them): LC-276 (breakfast and taxes, serviced apartment over 14 nights), LC-277 (Legal review for a three-year contract), LC-279 ("unless the tender documents say otherwise").

## Verified
- ADR 0017's numbers match the run and judgment files; spend sums to $3.06 of $15.
- Held-out guard passes on `origin/main..HEAD`; the two calibration files hold only public cases and are safe to commit.
- Scope, threshold and Top-K come from the server; the bilingual merge uses only authorized results; citations only from this turn.
- Tests run by reviewers: 202 focused (R1), 118 and 198 (R2), 53 layer C (R3), all passing on the normal pool.

## Not verified
The full integration suite and one-connection run; migration downgrades and M5 code on the new schema; real Firebase, IAM, provider and production behaviour; frontend behaviour for AC12 and AC13; anything in `heldout/`.

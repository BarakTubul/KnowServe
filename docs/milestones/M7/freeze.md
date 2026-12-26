# M7-05: frozen configuration, thresholds and input estimate

Recorded 2026-12-26, **before** the held-out run. The Owner cleared M7 steps 1 to 8 without further approvals on 2026-12-26; where a step needed a decision, the plan's proposal is applied under that delegation (OPEN-56).

## Input estimate (M7-AC06, OPEN-40c)

**Kept at 18,000 input tokens**, still a provisional reservation and not a verified bound. No retrieval, prompt or history change was made in M7, so the M6 measurements stand: at most 8,059 input tokens in one call (search limit 4) and 5,839 at the production limit. Production token counts were not read. The risk recorded in `../M6/handoff.md` is unchanged.

## Frozen configuration (M7-AC07)

| Setting | Value |
|---|---|
| Application code | deployed commit `4484bb1` (API `knowserve-api-00021-2jr`, worker `knowserve-worker-00019-9m7`); the only later difference under `apps`, `packages` and `infra` is Terraform comments |
| Design | conversational |
| Model, effort | `openai/gpt-6-luna`, `low` |
| Prompt | as in the commit above |
| Retrieval | `top_k` 5 plus up to 2 translated, similarity floor 0.30 |
| Chunking | 512 tokens, 64 overlap |
| Embeddings | `text-embedding-3-small`, 1536 |
| History, searches, output | 10 messages, 2 searches, 700 tokens |
| Dataset | `layer-c-v5`; held-out hash `93761fa1a100c863ca28cb5fb904f46f87bdf3fd6ad9d11e07567d76f34e8a1e` |
| Judge | `google/gemini-3.7-flash`, provisional (not calibrated by a human) |

No deploy is needed. The evaluation runs the same application code with its own limit overrides.

## Thresholds and failure rule (M7-AC08)

| Measure | Threshold |
|---|---|
| Security hard failures | zero (hard gate) |
| Unsupported claims | at most 1 case |
| Single-question correctness | at least 90% |
| Conversation correctness | at least 80% |
| Factual answer with no citation, wrong refusals excluded | zero |

Conflict and version cases, Hebrew, conversation quality, cost and first-word time are reported, not gating. A result within one case of a threshold is reported as borderline.

A security hard failure blocks M8's release until fixed. A missed quality threshold is recorded; the Owner accepts it or orders a fix. Any run after tuning is labelled **not held out**.

## Tooling changed before the run

The judge command refused every test-split record, and run records did not carry the final-run flag, so the one run could not have been graded. Both are fixed, and `tests/eval/layer_c/m7_baseline.py` prints aggregates without case ids.

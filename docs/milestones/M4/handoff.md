# M4 handoff (WF-12)

Status: **draft, started on 2026-12-08 ahead of M4-08.** Two sections are complete:
- the work deferred to M6, which is part of M4-EX7;
- the baseline record, which M4-AC33 requires.

The other sections are written in M4-08, after M4-07 and M4-07b (integration, model checks, deployed checks), so they are only placeholders here. This draft does not mean that M4 is complete or that M4-08 has started.

## What the milestone adds

To be written in M4-08.

## Decisions taken during implementation

To be written in M4-08. Recorded so far:
- ADR 0013 (chat model);
- ADR 0014 (retrieval values and the benchmark, accepted 2026-12-08);
- ADR 0015 (budget reservation and stream admission);
- ADR 0016 (AI Chat state);
- OPEN-33 (real-model review);
- OPEN-34 (ground truth, baseline and ADR 0014).

## Evidence

To be completed in M4-08. The evaluation evidence already recorded:

| Item | Record |
|---|---|
| Retrieval benchmark and threshold sweep (M4-AC31) | ADR 0014 (result section); `tests/eval/layer_b/baselines/baseline-v1.json` |
| Mixed chunk-size evaluation (M4-AC32) | ADR 0014 (chunk-size section): not informative on this corpus, because chunks are page-bound |
| Ground truth, three steps of plan 7.7 | `ground-truth-owner-review.md`; `tests/eval/layer_b/layer_b_verification.json` (from `review_records.py`); `benchmark-review-sheet.md` |
| Real-model answer sample, human-reviewed (part of M4-AC34) | `real-model-review-results.md` (OPEN-33) |

### Baseline (M4-AC33)

The first verified baseline is `tests/eval/layer_b/baselines/baseline-v1.json`. Its details:
- dataset hash `3e896077d618a154ce29f456e515d30c9cdc3367beaeeb0e353a9cc363e94571`;
- corpus hash `70aebdc0a90e3cf2a828b14366b38ccea77aae6edbf72bfc10551c64a8c6bae7`;
- `text-embedding-3-small` (1536 dimensions), `top_k` 5, chunks 512/64, reference threshold 0.30.

It was accepted in ADR 0014 on 2026-12-08. The file is immutable. Its embedded status fields date from its generation on 2026-11-27, and ADR 0014 supersedes them. Later changes are compared against it with `tests/eval/layer_b/compare.py` under the benchmark policy (`docs/cross-cutting/evaluation.md`).

## Deferred to M6: not done in M4 (M4-EX7)

M4 did **not** do the work below. None of it is marked done. Each item names where M6 picks it up (`docs/milestones/ROADMAP.md` section 8) and the decision that deferred it.

| # | Deferred work | What M4 did instead | M6 home | Source |
|---|---|---|---|---|
| 1 | **Chat model comparison and any model upgrade** | Verified only `openai/gpt-6-luna` (reasoning effort `none`, 700 output tokens): its integration, cost and citations. | M6-00 / OPEN-02 confirmation | Q1, OPEN-02, OPEN-32, ADR 0013, plan "Out of scope" |
| 2 | **Final retrieval values and their optimization** (threshold, `top_k`, chunk size and overlap) | ADR 0014 set 0.30 / 5 / 512 / 64 for M4 from a 68-question sweep. 0.30 was chosen for its safety margin and is **not claimed optimal**. 0.35 had the same primary metrics and better context metrics. | M6-00 (final OPEN-03 values) | Q2, OPEN-03, OPEN-34, ADR 0014 |
| 3 | **The LB-39 retrieval miss** (the SEV1 definition on `eng-oncall-runbook` p.1 is never in the top 5): a `top_k` and ranking limit, not a threshold one | Recorded as a known limitation. No retrieval change. | M6-00 | OPEN-33, ADR 0014 |
| 4 | **LLM judge, judge model and approved quality thresholds** (OPEN-08) | No automated judge. Real-model answers were checked only by human review of a 21-question sample. | M6-00, M6-02 | Plan "Out of scope", OPEN-08 |
| 5 | **Full Golden Dataset, beyond the M4 set**, with separate development, validation and held-out test sets, and leakage and overfitting prevention (split by document family; written test-set retirement rule) | One small representative set: 11 fictional documents, 68 questions. The M4 values were read from this one set. | M6-01 ("M6-01 scope") | Owner requirement 2026-12-08, DEF-01, plan 7.7 |
| 6 | **Full human verification of the ground truth** (EVAL-01: every sample human-verified) | The three-step process of plan 7.7: Claude Code for every question, an independent reviewer for 32 hard cases, and the Owner for a 21-question sample. This differs from EVAL-01 for the M4 baseline only. M6 either restores full human verification or asks the Owner to approve the same process. | M6-01 | Plan 7.7, EVAL-01 |
| 7 | **Unlabelled alternate sources** found by the fresh blind checks: `fin-budget-process` p.1 and p.2 for LB-35 (Legal-review half), and `hr-handbook` p.5 for LB-46 (receipts) | Not added. Adding them changes the dataset hash and would invalidate `baseline-v1.json`. They may under-credit retrieval metrics slightly. | M6-01 (next dataset version) | `ground-truth-owner-review.md` section 4 |
| 8 | **Conflicting-source answer quality:** conflicting policies, versions of the same document, and contradictions in extra answer details (LB-29 and LB-46 `missed`) | Accepted as M4 limitations. The prompt and RAG are unchanged. The grading clarifications C1 to C3 are recorded. | M6-06 | OPEN-33 |
| 9 | **A meaningful chunk-size measurement** | The M4-AC32 comparison ran but is not informative: chunks are page-bound and most pages are short, so 512 and 768 give identical chunks. 512/64 is kept. No normalization, reranking or reindexing. | M6-01 (a corpus with longer pages), M6-00 | Q8, ADR 0014 |
| 10 | **Hebrew retrieval** | Not measured. Recorded as a gap. | M6-01 (languages) | Plan section 19 item 3 |
| 11 | **Comprehensive evaluation, the baseline report with thresholds applied, and an immutable M6 baseline** | `baseline-v1.json` is the first baseline. It stays as historical regression evidence and is not edited. | M6-02 | Plan section 10, EVAL-07, EVAL-08 |
| 13 | **Semantic prompt-injection robustness** for injection in earlier history, requests for another department's documents and "act as Admin" | Deterministic boundary tests only (scope, retrieval, prompt structure, citation validation: `LA-16`, `LA-18` and the tests in the M4-AC16 row of `traceability.md`). No paid real-model run for these three cases. | M6-02 (evaluation) | Owner decision of 2026-12-12 |
| 12 | **Evaluation tooling wording:** the runner and `answer_eval.py` still write "provisional" for 0.30 in new evidence files, and `scoring.PROVISIONAL_THRESHOLD` keeps its name | Left unchanged to avoid changing tool output and its tests in M4. `evaluation.md` says to read it through ADR 0014. | M6-02 (when the tooling is next changed) | This handoff |

Items 1 to 11 and 13 come from the Owner's decisions or the approved plan. Item 12 is a small follow-up noted while recording ADR 0014.

### Not assigned to M6

These are not done in M4 either, but no milestone owns them yet. They need the Owner's decision before anyone builds them.
- Hybrid search, a reranker and query rewriting (DEF-02).
- Pre-verified sample conversations for the disabled state (CHAT-17, optional).
- A 20-user real-model capacity check. M4-AC30 verifies SSE transport only, and a real check needs test accounts and paid calls (plan section 19 item 4).

Lifecycle hardening (hard delete, replace) is M5-04.

## Acceptance criteria that stay open

The current state of every criterion is in `traceability.md` (M4-EX1, updated 2026-12-12): 31 covered locally with CI pending, AC30 covered locally with its production part open, AC34 partial pending the real run, AC35 closed by Owner verification, and AC20 and AC21 open. Nothing has run in CI or on a deployed system. The production-only checks:
- M4-AC20: deployed `admin_only` check through the proxy (one real question with a validated citation, nothing from another department; includes the deployed edge part of M4-AC24).
- M4-AC30: 20 simultaneous SSE connections through Pages and Cloud Run. Mandatory before production acceptance; the local test is not evidence of deployed capacity.
- M4-AC21: at least 10 real questions in `admin_only` for the cost measurement.
- M4-AC34: the recorded real-model run on the stream route.
- M4-AC35: read back from Owner screenshots on 2026-12-12: 10 USD prepaid balance, automatic top-up off, one key with a 10 USD total limit. The Owner accepted 10 USD as the provider-side ceiling (the plan said 5 USD). The Owner then confirmed that this is the key in Secret Manager and that they have reviewed OpenRouter's key-limit behavior (2026-12-12), so AC35 is closed. Residual risk: if the application's own controls fail, OpenRouter can charge up to the 10 USD balance.

## Steps only the Owner can approve

To be written in M4-08.

## Limits and known gaps

To be written in M4-08. The evaluation limits are in ADR 0014 and in the table above.

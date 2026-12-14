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
| 14 | **Citations on "not in the sources" answers** | Seen in production on 2026-12-14: an answer saying the sources do not contain the answer still carried citations ("The sources don't say which department you're in. [S1][S3]"). Access control was correct; this is citation discipline. **Fixed in M4 at the Owner's request** (`claude/m4-production-fixes`): prompt rule 1 now asks for the fixed not-found sentence with no citation when the sources do not answer, and rule 4 limits citations to claims taken from the sources; the validator drops every citation from a reply that is only that sentence, whatever the model does (`citations.py`, 4 new tests). Open for M6: a partial answer that cites a source for its "not covered" sentence is not detected (it needs a semantic check). TEST-19 real-model comparison: see the open criteria. | M4 (fixed), M6 (partial answers) | M4-AC20 production run, 2026-12-14 |
| 15 | **Representative cost per answer** | M4-AC21 was measured on the 2 to 3 page seed documents (about $0.0003 per answer), a lower bound. Measure on real documents. | M6 (evaluation) | M4-AC21 production run, 2026-12-14 |
| 16 | **Conversational replies** (greetings, small talk, questions about the assistant itself) | Seen by the Owner on 2026-12-14 after activation, as a Demo user: "Hi!" and "How are you today?" both got the fixed not-found sentence. Retrieval and access control behave as specified; the assistant answers only from documents, and since the 2026-12-14 citation change (rule 1) it replies with the fixed sentence whenever the sources do not answer. M6 should decide how to handle messages that are not document questions (for example a short fixed greeting or a conversational reply without citations) and measure it. | M6 (answer quality) | Owner check after activation, 2026-12-14 |

Items 1 to 11 and 13 come from the Owner's decisions or the approved plan. Item 12 is a small follow-up noted while recording ADR 0014. Items 14 and 15 come from the production checks of 2026-12-14.

### Not assigned to M6

These are not done in M4 either, but no milestone owns them yet. They need the Owner's decision before anyone builds them.
- Hybrid search, a reranker and query rewriting (DEF-02).
- Pre-verified sample conversations for the disabled state (CHAT-17, optional).
- A 20-user real-model capacity check. M4-AC30 verifies SSE transport only, and a real check needs test accounts and paid calls (plan section 19 item 4).
- Owner request (2026-12-14): the user Documents screen should show which departments can read each document, not only the owner department (the Admin screen already shows it).

Lifecycle hardening (hard delete, replace) is M5-04.

## Production deploy and checks (2026-12-13 and 2026-12-14)

Owner-approved, step by step, with the M4 infra runbook. Evidence on the Owner's machine is in the local deploy checklist; the summary is here.
- **Terraform stage 1** (2026-12-13): plan 3 to add, 0 to change, 0 to destroy, exactly the runbook list (`openrouter-api-key` container, `secretAccessor` for `ks-api-runtime` on it and on `openai-api-key`). Applied. API revision unchanged.
- **Secret version:** `openrouter-api-key` version 1 added by the Owner without a trailing line break (checked: `trailing_whitespace=False`). `openai-api-key` version 2 unchanged.
- **Terraform stage 2** (2026-12-13): 1 in-place change to `knowserve-api` (two key references, the two providers, the 19 contract defaults). Applied; new revision `knowserve-api-00013-kxt` on the M3 image, healthy.
- **Owner checks:** OpenAI project budget, OpenRouter low-balance alert, GCP budget. The GitHub `production` Cloudflare token was replaced with a separate Pages-only token on 2026-12-14.
- **Deploy** (2026-12-14) from `main` `f5a5354`: `auth-check` run 49217868941, then `deploy` run 49218332002, all steps green. Migration job `knowserve-migrate-776zp` applied `0005`. Live: `knowserve-api-00014-sf2` and `knowserve-worker-00014-jdg`, 100% traffic each. Rollback target: `knowserve-api-00013-kxt`. Chat shipped `disabled`.
- **`admin_only` checks:** M4-AC20 covered, M4-AC21 covered as a lower bound, M4-AC34 covered except upstream cancellation (local only). Details in `traceability.md`.
- **M4-AC30 production run 1 failed** (Admin status stream pool deadlock, M3 code). Fixed on `claude/m4-production-fixes`; the burst and held-open runs repeat after that fix is deployed. A one-connection-pool scan of the whole API suite then found the same pattern in more places (sign-in lookup, Admin document list and detail, retry, chat admission); all are fixed on the same branch (see `testing.md`, "Connection pool").
- **M4-AC34 Stop failed in production:** Stop showed "Stopped" but never reached the API; the model finished, the answer was saved complete and the question counted. Cause: Pages compatibility date 2026-10-31 without `enable_request_signal`. Fixed in `cloudflare.tf` on the same branch. **After the fix deploy (2026-12-14):** Cloudflare now sees the cancel (`outcome=canceled`), but it still does not reach the container on Cloud Run, so Stop still does not stop generation. The Owner accepted this as a known M4 limitation; the fix is an explicit stop request from the client, in a later change. Other reruns after that deploy: the AC30 burst passed (20 of 20), and a question the documents do not answer returned the fixed not-found text with no citation.
- **Seen in passing:** after a quiet period the API starts from zero instances; the first conversation list took 21 s and the chat status 12 s. Keeping one instance warm costs money and is an Owner decision. The chat page scrolled sideways on narrow screens when a conversation title was long (grid column without a minimum); fixed in `chat-page.tsx`.

## Acceptance criteria that stay open

The state of every criterion is in `traceability.md` (updated 2026-12-14).
- M4-AC30: the production runs (burst against a ready document, and held open during a large upload) after the status-stream fix is deployed. The console script and the 300-page synthetic test PDF are kept outside the repository; the test document is deleted after the run.
- General activation (`enabled`) is a separate Owner approval after the AC30 evidence.

## Steps only the Owner can approve

Done on 2026-12-14: the fix PR (#42) merged as `7d0e199`; the Terraform apply (Pages `enable_request_signal`; email channel, 3 log metrics and 3 alert policies, all enabled); the deploy (run 49252958985: API `knowserve-api-00015-bz6`, Worker `knowserve-worker-00015-75t`, Pages deployment with the flag); the reruns above.

The M4-AC30 held-open run passed on 2026-12-14 (20 of 20 held 42 to 48 s; the test document was deleted).

Chat was switched to `enabled` for all users by the Owner on 2026-12-14 and checked with a Demo user (the daily limit showed 20 questions, as configured for Demo).

1. The M4 milestone approval (M4-EX8).

## Limits and known gaps

To be written in M4-08. The evaluation limits are in ADR 0014 and in the table above.

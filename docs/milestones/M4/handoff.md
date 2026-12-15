# M4 handoff (WF-12)

Status: **approved by the Owner on 2026-12-15 (M4-EX8, "I approve M4"). M4 is closed.** M4 is merged into `main` and live in production with chat `enabled` (2026-12-14). Merged commits: `f5a5354` (milestone, PR #41), `7d0e199` (production fixes, PR #42), `fe1f9d7` (acceptance record, PR #43).

## What the milestone adds

Grounded document chat with citations, for every identity kind, inside the department boundary. The specs are the source of truth; this is the map.

| Area | What exists now | Spec |
|---|---|---|
| Chat API | `POST /v1/chat/stream` (SSE: `searching`, `generating`, `delta`, `done`, `error`, keepalive), the conversation list (with title search), a conversation with its messages, rename, delete, and chat status. Code in `apps/api/src/knowserve_api/chat/` | `docs/backend/chat.md` |
| Retrieval and answers | Question embedding (`text-embedding-3-small`), pgvector search limited to the active department's readable documents, `top_k` 5, minimum similarity 0.30, a fixed not-found reply, citation validation (`citations.py`) so only issued sources can be cited | `docs/backend/chat.md`, ADR 0014 |
| Model | OpenRouter `openai/gpt-6-luna`, reasoning effort `none`, 700 output tokens, usage and cost read from the provider | ADR 0013 |
| Spend and load controls | Question quotas (Demo 20, Registered 100, Admin 100, global 100 per UTC day), a 0.20 USD daily budget reserved before each call and reconciled after it, atomic stream admission (20 in flight), a 90 s stream cap | ADR 0015, `docs/backend/chat.md` |
| AI Chat state | `disabled`, `admin_only` or `enabled` in `operational_settings`, set by the Admin; `KS_AI_KILL_SWITCH` outranks it; every refusal is 503 `AI_UNAVAILABLE` | ADR 0016 |
| Data | Migration `0005_m4_chat`: `conversations`, `chat_messages`, `chat_citations`, `ai_usage_events`, `chat_admission_gate`, `chat_stream_leases` and `operational_settings` (chat state `disabled` at first) | `docs/backend/chat.md` |
| Frontend | Chat page with conversation list, streaming answer, citations that open the cited page, Stop, the daily limit, Hebrew and English, narrow-screen layout. Code in `apps/frontend/src/features/chat/` | `docs/frontend/chat.md` |
| Monitoring | Structured chat logs (`chat model failed` with an error class, including `answer_timeout`), 3 alert policies by email: API errors, Worker errors, repeated chat model failures | `docs/backend/monitoring.md` |
| Evaluation | Layer B retrieval benchmark, threshold sweep, first verified baseline `baseline-v1.json`, real-model review of a 21-question sample | `docs/cross-cutting/evaluation.md`, ADR 0014 |
| Infrastructure | OpenRouter key in Secret Manager, chat settings on the API service (Terraform stage 2), Pages flag `enable_request_signal`, alerting resources | `docs/architecture/infrastructure.md`, `infra-apply-runbook.md` |
| Tooling | A pre-push gitleaks hook (`.githooks/pre-push`) and a `.gitleaksignore` for verified false positives; a one-connection-pool test mode (`KS_TEST_POOL_SIZE`) | `docs/contracts/ci-and-branch-protection.md`, `docs/workflow/testing.md` |

## Decisions taken during implementation

ADRs and Owner decisions, in order:
- ADR 0013 (chat model);
- ADR 0014 (retrieval values and the benchmark, accepted 2026-12-08);
- ADR 0015 (budget reservation and stream admission);
- ADR 0016 (AI Chat state);
- OPEN-33 (real-model review);
- OPEN-34 (ground truth, baseline and ADR 0014);
- M4-AC35 (2026-12-12): the provider-side ceiling is the 10 USD prepaid OpenRouter balance with automatic top-up off, and a 10 USD limit on the key, replacing the planned 5 USD. The Owner verified the key in Secret Manager is that key;
- five local gaps decided on 2026-12-12 (AC06 lease wording, AC30 local test sessions, AC19 smoke deferral, AC16 deterministic coverage with M6 for semantic robustness, CHAT-18 coverage); details in `traceability.md`;
- alerting turned on (2026-12-14): the M3 alerts and the new chat-failure alert, to the Owner's email;
- the not-found citation rule (2026-12-14): a reply that the sources do not answer is the fixed sentence with no citation (prompt rule 1, enforced in `citations.py`, CHAT-11a);
- Stop accepted as a known M4 limitation (2026-12-14), see "Limits and known gaps";
- no always-warm API instance (about 9.72 USD a month); cold starts stay.

## Evidence

Per criterion: `traceability.md`. Production evidence: the section "Production deploy and checks" below. CI was green on every merged commit. Evaluation evidence:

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
| 14 | **Citations on "not in the sources" answers** | Seen in production on 2026-12-14: an answer saying the sources do not contain the answer still carried citations ("The sources don't say which department you're in. [S1][S3]"). Access control was correct; this is citation discipline. **Fixed in M4 at the Owner's request** (`claude/m4-production-fixes`): prompt rule 1 now asks for the fixed not-found sentence with no citation when the sources do not answer, and rule 4 limits citations to claims taken from the sources; the validator drops every citation from a reply that is only that sentence, whatever the model does (`citations.py`, 4 new tests). Open for M6: a partial answer that cites a source for its "not covered" sentence is not detected (it needs a semantic check). **Owner decision (2026-12-15):** solved in M6 within the model-driven chat design (item 16), with an evaluation measure for whether each citation supports its sentence; no phrase-based rule in M4. The TEST-19 real-model sample for the rule 1 change also moves to M6, to measure the final prompt. | M4 (fixed), M6 (partial answers) | M4-AC20 production run, 2026-12-14 |
| 15 | **Representative cost per answer** | M4-AC21 was measured on the 2 to 3 page seed documents (about $0.0003 per answer), a lower bound. The worst case from the fixed limits (5 chunks of 512 tokens, 6 history messages, 700 output tokens) is about $0.001, reserved before every call; the global limit of 100 questions a day caps spend at about $0.10 even then. **Owner decision (2026-12-15):** accept the lower bound for M4; every answer's real cost is already recorded, and M6 measures it on real documents with the model-driven chat design (item 16), not the current pipeline. | M6 (evaluation) | M4-AC21 production run, 2026-12-14 |
| 16 | **Conversational chat: move to a model-driven design with a search tool** | Seen by the Owner on 2026-12-14 after activation, as a Demo user: "Hi!" and "How are you today?" both got the fixed not-found sentence. The gap is broader than small talk: each message is matched against the documents on its own, without the conversation, and a message with no match gets the fixed sentence without a model call (and uses a daily question). So follow-ups ("And for Finance?"), requests about an earlier answer ("explain that more simply", "summarize"), thanks and questions about the assistant all fail. **Owner decision (2026-12-15):** replace the fixed pipeline with a model-driven chat: the model always sees the conversation and calls a `search_documents` tool when and how it decides. Guardrails stay on the server: the department filter is applied inside the tool whatever the model asks, at most 2 searches per answer, the budget is reserved per model call, and factual answers must cite tool results. Before switching, compare it side by side with the current pipeline on the evaluation set (correct answers, unsupported claims, cost, time to first token), keep the current pipeline behind a setting as a fallback, and record the outcome in a new ADR revising ADR 0013 and ADR 0014. Expected cost about 1.5 to 2 times per answer (estimate). | M6 (chat design and evaluation) | Owner, 2026-12-14 and 2026-12-15 |

Items 1 to 11 and 13 come from the Owner's decisions or the approved plan. Item 12 is a small follow-up noted while recording ADR 0014. Items 14 and 15 come from the production checks of 2026-12-14; item 16 from the Owner's check after activation. The Owner decided items 14 to 16 on 2026-12-15.

### Not assigned to M6

These are not done in M4 either, but no milestone owns them yet. They need the Owner's decision before anyone builds them.
- Hybrid search, a reranker and query rewriting (DEF-02).
- Pre-verified sample conversations for the disabled state (CHAT-17, optional).
- A 20-user real-model capacity check. M4-AC30 verifies SSE transport only, and a real check needs test accounts and paid calls (plan section 19 item 4).
- Owner request (2026-12-14): the user Documents screen should show which departments can read each document, not only the owner department (the Admin screen already shows it).

Lifecycle hardening is M5: replace in M5-01, hard delete and cleanup in M5-02, the chat revocation re-check in M5-04.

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

None. Every criterion is covered, two of them with a recorded limit (`traceability.md`, updated 2026-12-14): M4-AC21 (cost measured on the seed documents, a lower bound) and M4-AC34 (Stop does not cancel the model call, accepted by the Owner).

## Steps only the Owner can approve

Done on 2026-12-14: the fix PR (#42) merged as `7d0e199`; the Terraform apply (Pages `enable_request_signal`; email channel, 3 log metrics and 3 alert policies, all enabled); the deploy (run 49252958985: API `knowserve-api-00015-bz6`, Worker `knowserve-worker-00015-75t`, Pages deployment with the flag); the reruns above.

The M4-AC30 held-open run passed on 2026-12-14 (20 of 20 held 42 to 48 s; the test document was deleted).

Chat was switched to `enabled` for all users by the Owner on 2026-12-14 and checked with a Demo user (the daily limit showed 20 questions, as configured for Demo).

The Owner approved M4 on 2026-12-15 (M4-EX8). No Owner step remains for M4; the follow-up PR below comes next.

## Limits and known gaps

What M4 leaves as it is. Quality and evaluation work is in the M6 table above; this list is what a user or operator meets today.
- **Stop does not stop generation in production.** Cloudflare sees the cancel, the Cloud Run container does not. A stopped answer is still generated, saved complete, charged (at most about 0.0005 USD) and counted. Accepted by the Owner on 2026-12-14. On 2026-12-15 the Owner decided the fix (an explicit stop request from the client, stored in the database) goes in the M4 follow-up PR before M5 feature work.
- **Not a conversational assistant.** Each message is matched on its own, so greetings, follow-ups and requests about an earlier answer get the fixed not-found sentence. The Owner decided on 2026-12-15 to move to a model-driven chat with a search tool in M6 (M6 item 16).
- **Partial answers** may still carry citations on the sentence that says what the sources do not cover. Accepted by the Owner on 2026-12-15; solved in M6 with the new chat design (M6 item 14).
- **Cost per answer is a lower bound** (about 0.0003 USD, at most 0.000514 USD observed) because production holds only the short seed documents (M6 item 15). Long prompts add a small provider cache-write fee, which the app records because it uses the provider's reported cost. Accepted by the Owner on 2026-12-15; measured in M6 on the new chat design.
- **Cold starts.** The API scales to zero. After a quiet period the first request waits for a new instance and for the Neon Free database to wake: about 21 s for the first conversation list was seen. A cold start logged on 2026-12-14 took about 10 s: 6.6 s of app startup, then 3.7 s until Cloud Run's next readiness check (the default startup probe checks every 10 s, so this wait is 0 to 10 s per start). **Owner decision (2026-12-15):** in the M4 follow-up PR, set the API startup probe to check every second and turn on startup CPU boost, then remeasure in production; the uptime check added for the alerting gap (below) usually keeps an instance warm too, and an always-on instance (about $9.72 a month) only if it is still too slow.
- **Retrieval limits** from ADR 0014: 0.30 is a safe value, not an optimal one; the LB-39 miss; no Hebrew retrieval measurement; chunk size not measured meaningfully (M6 items 2, 3, 9, 10). **Owner decision (2026-12-15):** all four stay in M6 and are measured on the model-driven chat design (item 16), whose own search queries may change the LB-39 result; no Hebrew check before M6.
- **Alerting only sees failures when chat is used.** An outage with no traffic sends no email; the first users meet it before the alert fires. **Owner decision (2026-12-15):** in the M4 follow-up PR, add a Cloud Monitoring uptime check on the API's `/health/live` every 5 minutes from 3 regions with an email alert. Expected cost $0: about 25,920 runs a month against Cloud Monitoring's 1 million free uptime runs per project, alerting on uptime metrics is not charged, and the pings are a small share of Cloud Run's free tier. Before applying, confirm the free allowance in the billing console; one week after enabling, compare the Cloud Monitoring and Cloud Run billing with the week before, and lower the frequency or turn the check off if it adds more than $1 a month. It does not use `/health/ready`, so it does not keep the Neon Free database awake. A side effect is that it usually keeps an API instance warm (the cold-start gap above). Provider and database failures stay covered by the chat-failure alert.
- **The deployed smoke suite does not exercise chat** (M4-AC19 deferral, decided 2026-12-12, until chat is enabled; it was enabled on 2026-12-14); chat was checked by the production runs recorded above. **Owner decision (2026-12-15):** in the M4 follow-up PR, add to the deployed smoke, as a Demo user through the proxy: the chat status shows `enabled`, the conversation list and chat page load, and one question the documents do not answer returns the not-found reply. That covers the embedding key binding, search and the question write path without a model call, so provider slowness cannot fail a deploy; provider failures stay with the chat-failure alert. Revisit after the M6 chat redesign, where that question reaches the model.
- **Two tests need two pool connections by design** and fail on a one-connection pool (listed in `docs/workflow/testing.md`), and the one-connection scan that guards against the AC30 deadlock pattern is run by hand only. **Owner decision (2026-12-15):** in the M4 follow-up PR, skip those two tests automatically when the pool has fewer than 2 connections (with the reason shown), and add a CI job that runs the API suite with `KS_TEST_POOL_SIZE=1` on PRs that change Python code, in parallel with the normal Python job.
- **Admin document delete is soft** (`deleted_at` only). A deleted document leaves the library and chat search at once, but its file stays in R2, its chunks and vectors stay in the database, and answers that quoted it stay in conversation history. **Owner decision (2026-12-15):** kept in M5 as planned: retention and cleanup cadence (M5-00), durable cleanup of objects, chunks and vectors (M5-02), the frontend delete flow (M5-03) and the chat history re-check (M5-04). No purge script before M5.

## M4 follow-up PR (decided 2026-12-15)

The Owner went through the known gaps above on 2026-12-15. These five go into one PR before M5 feature work starts; the rest are in M5 or the M6 table.
1. **Stop:** an explicit stop request from the client, stored in the database so it works on any instance (the Stop gap).
2. **Cold starts:** API startup probe checked every second and startup CPU boost, then remeasure in production.
3. **Uptime check:** `/health/live` every 5 minutes from 3 regions with an email alert; billing compared one week after enabling, turned down or off above $1 a month.
4. **Chat in the deployed smoke:** chat status, conversation list, chat page and one not-found question as a Demo user.
5. **One-connection scan in CI:** the two two-connection tests skip themselves on a smaller pool, and a parallel CI job runs the API suite with `KS_TEST_POOL_SIZE=1` on Python changes.

Implemented on branch `claude/m4-follow-ups` (2026-12-15). Differences from the decision: the one-connection job runs on every change that is not docs-only, not only Python ones, so the change classifier stays as it is. The Stop route adds migration `0006` (one nullable column, additive), which the deploy runs through the migration job. After merge: Terraform apply (`enable_api_uptime_check = true` and the probe and CPU boost), deploy, then remeasure a cold start, rerun the Stop test in production and check the billing one week after enabling the uptime check.

**Incident found by the new chat smoke (2026-12-15).** The OpenAI embedding key (`knowserve-worker`, project Knowserve) expired on 2026-12-14 after its 6-month lifetime, so every chat question failed with `RETRIEVAL_FAILED` and document uploads could not be embedded. The alerts did not catch it: embedding failures are not counted by the chat-failure alert, and nobody asked a question overnight. The Owner created a new key (`knowserve-prod`, 178 days, so it expires around **2027-06-11**, hard limit $5 a month) and added it as version 3 of `openai-api-key`. Rotate it before then; a reminder two weeks ahead is advised.

## Notes for the next milestones
- M5 (lifecycle) should keep the rule this milestone fixed in four places: a request must not hold a pool connection while it waits for another. Run new routes with `KS_TEST_POOL_SIZE=1`.
- M6 starts from `baseline-v1.json`, the M6 table above and `real-model-review-results.md`.
- Production chat settings live in Terraform (`chat_secrets_bound`); a change to them is a Terraform plan and apply, not a console edit.

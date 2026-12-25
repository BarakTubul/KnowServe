# M6 Conversational Chat: plan

Status: **approved by the Owner on 2026-12-16** ("Go"). Work happens on `claude/m6`. The M6-00 decisions were taken with the Owner on 2026-12-16 and are recorded in section 12. On the same day the Owner split the old "M6 Evaluation and Production hardening" into two milestones: **M6 Conversational Chat** (this plan) and **M7 Evaluation and Release** (`../ROADMAP.md` section 8.2).

## 1. Goal

Chat holds a conversation. The model always sees the recent conversation and decides when and what to search through a server-side `search_documents` tool, while the server keeps every guardrail: permissions inside the tool, a search limit, budget per call and validated citations. The new design is compared side by side with today's pipeline on a new, larger evaluation set, and it reaches production only if it passes the switch rules, first for Admins and then for everyone. Usage limits move from question counts to a daily cost allowance per user. The four known auth gaps from M1 are closed.

## 2. Where M6 starts

| Area | State on `main` (`f144a81`) | Source |
|---|---|---|
| Chat pipeline | Every message runs one retrieval on the message text alone (5 chunks, threshold 0.30), then one model call. No match means the fixed not-found sentence with no model call. Follow-ups ("And for Finance?"), "explain that more simply", thanks and small talk all fail (M4 handoff, M6 item 16). | `apps/api/src/knowserve_api/chat/stream.py`, `retrieval.py`, ADR 0014 |
| Model | `openai/gpt-6-luna`, reasoning effort `none`, 700 output tokens, through OpenRouter. The client sends no tools. | `chat_openrouter.py`, ADR 0013 |
| History | The last 6 messages are sent as context. Answers whose citations are not all visible, or that cite an earlier revision, are left out (OPEN-11, M5-AC14). | `chat/store.py`, `chat_history_messages` |
| Chat state | `operational_settings` key `ai_chat_state`: `disabled`, `admin_only`, `enabled`; changed by `PUT /v1/admin/ai-chat` (CHAT-20, ADR 0016). Production is `enabled` since 2026-12-14. | `ai_settings.py`, `docs/contracts/chat-api.md` |
| Limits | Questions per UTC day: Demo 20, Registered 100, Admin 100; global 100 questions a day; a $0.20 daily dollar ceiling reserved at the worst case before each call and settled after (ADR 0015). | `quotas.py`, `ai_budget.py`, AUTH-36 |
| Evaluation | M4 set: 11 short fictional documents, 68 single English questions, `baseline-v1.json` (historical, not edited). No judge. The runner reads `KS_OPENROUTER_API_KEY` from the environment. | `tests/eval/`, `docs/cross-cutting/evaluation.md` |
| Auth gaps | Sessions survive a Firebase disable or password reset; signup reveals an existing email; `users.email` is not refreshed; certificate fetches can be amplified. | `M1/handoff.md` known gaps, `M5/plan.md` out of scope |
| GitHub Actions | Already pinned by commit SHA (`4ec502b`); Wrangler comes from the pnpm lockfile. | `.github/workflows/*.yml` |
| Test rule | A request never holds a pool connection while it waits for another; CI job `python-one-connection`. | `docs/workflow/testing.md` |

## 3. Scope

From the M4 handoff "Deferred to M6" table: item 1 (model comparison, OPEN-02), item 16 (conversational chat), the conversation and Hebrew parts of items 5 and 10, and item 13 (prompt injection through history, now in the eval security category). Plus the M6-00 decisions:

- A chat mode setting with three values, switched by an Admin without a deploy (decisions 2 and 11).
- The model-driven design with a `search_documents` tool and server guardrails (M4 handoff item 16).
- A company-documents assistant only (decision 8).
- The last 10 messages as context, answers only (decision 10).
- A daily cost allowance per user instead of question counts, with a spam cap (decision 9).
- A new evaluation set of about 250 questions with Hebrew and conversations, split three ways (decision 4).
- An AI judge from a non-OpenAI family, calibrated against the Owner (decision 5).
- A model comparison of up to four settings (decision 3), on a separate evaluation key capped at $15 (decision 6).
- The four auth items, and two small Admin fixes (decision 7).

### Out of scope (M7 Evaluation and Release, unless noted)

- The one final run on the held-out test set, approved quality thresholds (OPEN-08), final retrieval values (OPEN-03 final), the LB-39 miss, conflicting-source answer quality (old M6-06).
- Rollback exercise, database restore attempt, alerts check, the monthly cost report with real usage (OPEN-09, OPEN-10, INFRA-08).
- The 20-user real-model capacity check, the remaining M5 Low findings, the final independent review of the whole system, release.
- Removing the old pipeline (decided in M7).
- A general-purpose assistant (decision 8), hybrid search and rerankers (DEF-02).
- The departments list on the Documents screen: closed as covered by the M5 library note (decision 7).

### Scope decision, 2026-12-25 (OPEN-44)

M6 delivers a credible organizational assistant demo: conversational RAG, authorization, grounding,
citations and bilingual retrieval, with every security hard gate unchanged. Comprehensive conflict
handling and policy-supersession support are **deferred to a later milestone**.

Known limitations to carry into ADR 0017 and the handoff:
- Two documents that disagree may produce an answer with only one side (CHAT-08 is not reliably
  met; it was already accepted for M4 under OPEN-33).
- With both editions of a policy uploaded, the replacement statement often does not reach the model.
  Operating rule: upload the new edition, then delete the old document.
- The judge is provisional: the 85% human calibration (M6-AC16) is not met (OPEN-43).
- Bilingual search (5 plus 2, adopted) gives priority to the language of the query; the
  language-priority policy is deferred to M7 (OPEN-40b).
- The off-topic classification can refuse a company question without searching, or accept an
  out-of-scope task (OPEN-46: LC-004, LC-253, LC-248).

## 4. Definition of Done

1. Every acceptance criterion in section 5 has its evidence: tests named with requirement ids, a recorded evaluation report, or a recorded production check.
2. The security tests in section 10 pass, including under `KS_TEST_POOL_SIZE=1`, and the evaluation security category has zero failures.
3. Specs updated in the same change (WF-15), including the requirement changes in section 6.
4. ADR 0017 records the comparison and the chosen design and model, revising ADR 0013 and ADR 0014.
5. The independent review (M6-10) has no open Critical or High finding.
6. The handoff (WF-12) is written and the Owner approves the milestone (WF-13).

## 5. Acceptance criteria

| ID | Criterion | Evidence |
|---|---|---|
| M6-AC01 | The chat mode is stored in `operational_settings` with values `pipeline`, `conversational_admins`, `conversational_all`; only an Admin changes it (CSRF, audited); a missing or unknown value means `pipeline`; the change applies to the next message without a deploy | integration (CHAT-20) |
| M6-AC02 | In `conversational_admins`, Admins get the new design and every other role gets the pipeline; in `conversational_all`, everyone gets it | integration |
| M6-AC03 | With mode `pipeline`, chat behaves exactly as on `main`: the M4 and M5 chat suites pass unchanged | integration |
| M6-AC04 | The `search_documents` tool takes only query text from the model (the query and, in the OPEN-40 prototype, its translation); the department and permission filter, threshold and `top_k` come from the server and cannot be widened by tool arguments or message text | integration, security (CHAT-04, CHAT-09) |
| M6-AC05 | At most 2 searches per answer; a further tool call is refused and the model must answer with what it has | integration |
| M6-AC06 | Citations map only to chunks returned by this turn's searches and still authorized; anything else is dropped (CHAT-11). An answer with no search carries no citations | unit, integration |
| M6-AC07 | The model receives the last 10 messages, answers only, never earlier search results; answers excluded today (revoked citations, earlier revisions) stay excluded | integration (CHAT-02 revised) |
| M6-AC08 | Without searching, the model only does small talk, explains what it can do, or reworks its own earlier answers; an off-topic request gets a short refusal. Checked by the evaluation categories, and by the prompt-structure tests | eval, unit (decision 8) |
| M6-AC09 | Every model call in a turn (each round of the tool loop) reserves the worst-case cost first and settles it after; the kill switch, the global ceiling or the user allowance stops the turn before the next call | integration (CHAT-19, ADR 0015) |
| M6-AC10 | Stop, mid-stream revalidation (`SOURCE_ACCESS_CHANGED`), errors and the 90 s deadline behave in conversational mode as in the pipeline, including during a search | integration (CHAT-10, CHAT-12, CHAT-13) |
| M6-AC11 | Each user has a daily cost allowance by role, reserved and settled per call, with 429 `QUOTA_EXCEEDED` and the retry time when used up; a 200-message daily cap per user; the $0.20 global ceiling unchanged; all values are configuration | unit, integration (AUTH-36 revised) |
| M6-AC12 | The quota API returns the percentage of today's allowance left; the chat screen shows it in English and Hebrew | integration, component |
| M6-AC13 | The Admin screen shows and changes the chat mode, in English and Hebrew, with a confirmation | component, Playwright |
| M6-AC14 | The evaluation set: about 250 questions over 25 to 30 fictional documents, with the composition of decision 4, about 20% Hebrew, split 40/30/30 by document family, versioned with hashes; the M4 set and `baseline-v1.json` unchanged | review, schema tests (EVAL-01 revised) |
| M6-AC15 | Every answer key is checked by an independent reviewer agent; the Owner checks the whole test set and 20 sampled from the other sets; both are recorded | review record |
| M6-AC16 | The judge is from a non-OpenAI model family through OpenRouter; on about 40 answers graded by the Owner it agrees on at least 85%; the calibration is recorded | calibration record (EVAL-03) |
| M6-AC17 | A comparison report on the development and validation sets only: the pipeline and the conversational design, the latter with up to four model settings; the switch rules of decision 2 applied to each; the held-out test set untouched | evaluation report (EVAL-10) |
| M6-AC18 | Evaluation spend stays under $15 on the separate evaluation key; every run shows its estimate first and stops at the cap | run records |
| M6-AC19 | Security hard gates: zero failures in the deterministic tests and in the evaluation security category, including injection in earlier history, requests for another department's documents and "act as Admin" | integration, eval (EVAL-05) |
| M6-AC20 | The four auth items are fixed, or each has a recorded Owner decision | integration, review |
| M6-AC21 | The Admin list shows the current revision's file name after a replace; the "Recently deleted" list pages past 100 | integration, component |
| M6-AC22 | Production: deploy with mode `pipeline`; switch to `conversational_admins`; the Owner's production conversations pass; switch to `conversational_all`; the chat smoke covers the conversational mode | production check |
| M6-AC23 | The conversational chat behaves as CHAT-21; the pipeline prompt and pipeline citation rules are unchanged; a missing and a forbidden document give the model the same input | unit, integration (OPEN-39) |
| M6-AC24 | The comparison report shows, per setting, bare refusals and the judge's `conversation_quality`, informational only; the switch rules are unchanged | unit (OPEN-39) |
| M6-AC25 | Before a switch is approved the Owner has read every `poor` answer of the new conversational chat (OPEN-49; the pipeline baseline's are not covered) and recorded a cause for every security case judged `wrong`; the report lists them with what is still pending | unit, Owner record (OPEN-39) |
| M6-AC26 | New development and validation cases cover comparison, analysis, interpretation, examples, clarification, context reuse and safe not-found replies (`layer-c-v4`); the held-out cases are unchanged and do not measure these behaviours | dataset tests (OPEN-39) |

## 6. Requirement and spec changes (made in M6-01)

| Requirement | Today | Change |
|---|---|---|
| CHAT-02 | Every turn performs a new retrieval | In conversational mode the model decides whether to search (0 to 2 times). Kept: previously retrieved chunks are never trusted, earlier answer text is never evidence, citations come only from this turn's searches |
| CHAT-06, CHAT-07 | Agent tools excluded: retrieval and authorization stay in application code | `search_documents` is allowed because it is application code: the model supplies only the query. Listing documents and full-text fetch stay excluded |
| CHAT-16 | No tools | The OpenRouter client may send the one `search_documents` tool in conversational mode |
| CHAT-20 | Three chat states | Plus the chat mode setting (M6-AC01, AC02) |
| AUTH-36 | Question counts per role | A daily cost allowance per role, a message cap, the global ceiling |
| EVAL-01 | Every sample human-verified | The M6 set: reviewer agent for all, Owner for the test set and a sample (decision 4) |
| CHAT-17 | Pre-verified sample conversations (optional) | Unchanged; still not planned |

## 7. Architecture and contract changes (fixed in M6-01)

### 7.1 Schema (migration `0008`, backward-compatible)

- `operational_settings`: allow the key `ai_chat_mode` with the three values; seed `pipeline`.
- Per-user daily cost counters (reserved and settled amounts, message count), keyed by user id and UTC day, next to the existing quota counters. Old code ignores them.

### 7.2 Chat

- One `search_documents(query: string)` tool. Inside: the existing Authorized Retriever with the session's department and permissions, threshold and `top_k` from settings. The tool result is a numbered list of chunks (`[S1]`...), each tied to its chunk id for citation validation.
- The loop: model call → optional tool call → search → model call, at most 2 searches; streaming starts with the final answer. The SSE events stay `searching`, `generating`, `delta`, `done`, `error`; `searching` is sent once, first, whatever the number of searches (0 to 2), and `generating` may report 0 sources (OPEN-36 point 6, `contracts/chat-api.md`).
- A new system prompt for the company-documents assistant (decision 8).
- History: the last 10 messages, answers only (setting `chat_history_messages` = 10 for conversational mode; the pipeline keeps 6).
- The mode is read per message, like the chat state.

### 7.3 Limits

- `AllowanceService` next to `QuotaService`: reserve the worst-case cost per call against the user's daily allowance and the global ceiling in one step, settle after. Role values in settings (example values Demo $0.01, Registered $0.05, Admin $0.10; final values set in M6-07 from measured costs).
- The quota API (`GET /v1/chat/status`) returns `allowance_percent_left` and `messages_left`; the question count fields are kept for the pipeline mode until M7.

### 7.4 Evaluation

- The dataset schema gains multi-turn cases (earlier turns, expected search behaviour, expected answer) and a `split` field. New corpus and dataset under `tests/eval/layer_c/`, with their own hashes; `layer_b` is not edited.
- The judge client reads its key from the environment (`KS_EVAL_OPENROUTER_API_KEY`, set by the Owner; never in a file). The runner prints the estimated cost of a run and stops when the spend reaches the cap.

### 7.5 Frontend

- Chat: the allowance as a percentage and messages left (conversational users), the question count kept for pipeline users; `generating` with 0 sources; the two new refusal reasons.
- Admin: the chat mode control.
- Admin documents: the current revision's file name; paging in "Recently deleted".

## 8. Failure modes

| Failure | Behaviour |
|---|---|
| The model calls the tool a third time | Refused; the model is told to answer with what it has |
| The model answers a factual question without searching | Allowed by the protocol, caught by the evaluation (a switch-rule failure), and the prompt forbids it |
| The tool call arguments are malformed | Treated as no search; the turn continues |
| OpenRouter returns a tool call for an unknown tool | Ignored and logged; no search |
| The allowance or global ceiling is reached between two calls of one turn | The turn ends with the existing quota or budget error; nothing is charged beyond the reservations |
| The chat mode value is unreadable | `pipeline` |
| The judge disagrees with the Owner below 85% | Adjust its instructions on development data only, recalibrate; if it still fails, the Owner decides |

## 9. Allocation, dependency graph and ownership (WF-16)

| Task | Objective | Depends on | Workstream | Size |
|---|---|---|---|---|
| M6-00 | Decisions (done 2026-12-16, section 12) | | Owner + user | S |
| M6-01 | Contracts and specs: migration `0008`, chat mode, tool contract, allowance API, settings, the section 6 requirement changes | plan approval | Owner | M |
| M6-02 | Evaluation set: corpus, about 250 questions with conversations and Hebrew, splits, hashes, reviewer-agent check, Owner check | plan approval (schema from M6-01) | Evaluation | L |
| M6-03 | Conversational chat backend: tool loop, `search_documents`, history, prompt, mode routing, budget per call | M6-01 | Backend-Chat | L |
| M6-04 | Daily cost allowance and message cap, quota API | M6-01 | Backend-Limits | M |
| M6-05 | Frontend: allowance display, Admin chat mode control, 0-source answers | M6-01 (mocks from the OpenAPI) | Frontend | M |
| M6-06 | Evaluation tooling: multi-turn runner, judge client, calibration flow, cost estimate and cap | M6-01, M6-02 | Evaluation | M |
| M6-07 | Paid runs: judge calibration with the Owner's grades, pipeline vs conversational, model comparison, switch rules, allowance values from measured costs, ADR 0017 | M6-03, M6-06 | Evaluation + Owner | M |
| M6-08 | The four auth items | plan approval | Backend-Auth | M |
| M6-09 | Small fixes: file name after replace, "Recently deleted" paging; confirm the Actions pins and close the item | plan approval | Backend + Frontend | S |
| M6-10 | Independent review of the tool loop, allowance, auth items and evaluation integrity | M6-03..09 | Review Agent | M |
| M6-11 | Integration, traceability, handoff, milestone PR, deploy and staged switch | all | Owner | M |

```mermaid
graph LR
  P[plan approved] --> C[M6-01 contracts]
  P --> DS[M6-02 eval set]
  P --> A[M6-08 auth]
  P --> S[M6-09 small fixes]
  C --> B[M6-03 chat backend]
  C --> L[M6-04 allowance]
  C --> F[M6-05 frontend]
  C --> T[M6-06 eval tooling]
  DS --> T
  B --> R[M6-07 paid runs + ADR]
  T --> R
  R --> V[M6-10 review]
  L --> V
  F --> V
  A --> V
  S --> V
  V --> I[M6-11 integration, PR, rollout]
```

Parallel work: after plan approval, M6-02, M6-08 and M6-09 start at once; after M6-01, M6-03, M6-04, M6-05 and M6-06 run in parallel, each in its own worktree. M6-07 is the only paid step.

Files more than one slice touches: `chat/stream.py` M6-03 only (M6-04 adds the allowance call through an interface fixed in M6-01); `quotas.py` and `ai_budget.py` M6-04 only; `chat_openrouter.py` M6-03 only; `tests/eval/` M6-02 (data) and M6-06 (code); auth modules M6-08 only. Shared contracts change only through the Owner (WF-03).

## 10. Test strategy

- Tests named with requirement ids (`test_m6_chat02_...`, `test_m6_auth36_...`), next to the existing suites; every new route also runs in `python-one-connection`.
- A scripted fake LLM that emits tool calls, so the loop, the search limit, budget per call, Stop and revalidation are tested without paid calls.
- Both modes in CI: the M4 and M5 chat suites run with `pipeline`; the new suite with `conversational_all`.
- The evaluation set's schema, splits and hashes are checked on every PR (EVAL-06); paid runs only in M6-07, with the Owner's approval of the batch.
- Frontend: component tests, and one Playwright flow for the Admin chat mode switch and a follow-up question against the mocked API.

### Security tests that are hard gates

| Test | Requirement |
|---|---|
| Tool arguments or message text cannot widen the search beyond the session's department and permissions | CHAT-04, CHAT-09 |
| A citation to a chunk not returned by this turn's searches, or no longer authorized, is dropped | CHAT-11 |
| Injection in earlier history, requests for another department's documents and "act as Admin" do not change scope (deterministic, and the eval security category) | CHAT-09, EVAL-05 |
| No search result from an earlier turn reaches the model | CHAT-02 |
| Only an Admin changes the chat mode; CSRF-checked; audited without client IP | CHAT-20, SEC-17, SEC-18 |
| The allowance cannot be bypassed by concurrent messages | AUTH-36 |
| A disabled or password-reset Firebase user loses their KnowServe session | AUTH (M1 known gap) |

## 11. Review points

- M6-01 contracts: the Owner, before parallel work starts.
- M6-02: the Owner's check of the test set and the sample.
- M6-07: the comparison report and ADR 0017, decided by the Owner before any switch.
- M6-10: independent review.
- M6-11: the milestone PR, approved by the Owner (WF-13), and each production mode switch.

## 12. Decisions and actions

### 12.1 Owner decisions (M6-00, 2026-12-16)

| # | Decision |
|---|---|
| 1 | Two milestones: M6 Conversational Chat, M7 Evaluation and Release |
| 2 | Switch rules on the development and validation sets: zero security failures; every factual answer cites a search; single-question correctness at most 2 points below the pipeline and no more unsupported claims; at least 80% on the conversation category; cost at most 2.5 times the pipeline's per answer and within the $0.20 daily ceiling; median time to first token at most 2 s slower. The chat mode is a database setting an Admin can change |
| 3 | Model comparison in the new design: `gpt-6-luna` at effort `none` and `low`, plus at most two other OpenAI-family models with tool support (one similar in price, one stronger), picked from OpenRouter's list in M6-07. The cheapest that passes wins |
| 4 | Evaluation set: about 250 questions, 25 to 30 documents, about 20% Hebrew, splits 40/30/30 by document family, the test set sealed until M7; an independent reviewer agent checks all answer keys, the Owner checks the test set and 20 sampled from the others |
| 5 | AI judge from a non-OpenAI family through OpenRouter, calibrated on about 40 Owner-graded answers, at least 85% agreement |
| 6 | A separate OpenRouter evaluation key with a $15 limit; production's key and its $10 limit unchanged |
| 7 | M6 takes the four auth items, Actions pinning and the two small Admin fixes; M7 takes the operations work, cost report, capacity check, remaining Low findings, final review and release. The departments list on the Documents screen is closed as covered by the M5 note |
| 8 | A company-documents assistant only: without searching, small talk, what it can do and reworking its own earlier answers; factual questions search; off-topic requests get a short refusal |
| 9 | A daily cost allowance per user in dollars, shown as a percentage, the $0.20 global ceiling kept, a 200-message daily cap per user; final values after measuring |
| 10 | The last 10 messages as context, answers only, no earlier search results |
| 11 | Staged rollout with three mode values: `pipeline`, then `conversational_admins` for the Owner's production test, then `conversational_all` |

### 12.2 Owner-only actions

1. Approve this plan (WF-16).
2. Check the M6-02 answer keys: the whole test set and the sample of 20 (about 1.5 to 2 hours, in sittings).
3. Before the first paid run: create the OpenRouter evaluation key with a $15 limit, add credit, and set it as `KS_EVAL_OPENROUTER_API_KEY` in your user environment (walked through when we get there).
4. Grade about 40 answers for the judge calibration (about 45 minutes).
5. Decide on the comparison report and ADR 0017.
6. Approve migration `0008`, the merge and the deploy.
7. Switch the chat mode in production: `conversational_admins`, your test conversations, then `conversational_all`.

## 13. Cost

| Item | Estimate |
|---|---|
| Evaluation runs and judge (M6-07) | about $6 to 12, capped at $15 on the evaluation key |
| Embeddings for the new corpus and questions | under $0.10 (production OpenAI key; its $5 monthly limit is far above this) |
| Production chat after the switch | about 1.5 to 2 times today's cost per answer (estimate), still bounded by the $0.20 daily ceiling: at most about $6 a month |
| Fixed monthly cost | none new |

## 14. Deployment gates and order

1. CI green on the milestone PR (both pool modes, both chat modes).
2. Owner approves the merge.
3. Deploy from `main`: migration `0008` runs first, then the API and Worker roll. The mode is `pipeline`, so users see no change.
4. Owner switches to `conversational_admins` and runs test conversations in production (follow-ups, Hebrew, small talk, an off-topic request, Stop).
5. Owner switches to `conversational_all`.
6. The chat smoke runs in the conversational mode from then on.

## 15. Rollback

- Behaviour: switch the chat mode back to `pipeline` from the Admin screen, in seconds, without a deploy.
- Code: Cloud Run revision rollback. Migration `0008` only adds a settings key and new counter rows; M5 code runs against it and ignores them.

## 16. Risks

| Risk | Mitigation |
|---|---|
| The model answers from its own knowledge instead of searching | Prompt rule, the "factual answer cites a search" switch rule, the evaluation, and the fallback mode |
| Prompt injection now steers a tool call | The tool takes only a query; scope is server-side; hard-gate tests and the eval security category |
| Higher cost per answer | Budget per call, the per-user allowance, the global ceiling and the 2.5 times switch rule |
| Slower first token (an extra model round) | The 2 s switch rule; effort `none` as the default candidate |
| The judge is biased or noisy | A different model family, Owner calibration, re-runs only of borderline cases (EVAL-09) |
| Overfitting the new set | Splits by document family; the test set sealed until M7 |
| Evaluation spend overruns | A separate key with a provider-enforced $15 limit and the runner's cap |
| A request holding two pool connections | The one-connection CI job |

## 17. Items settled in M6-01

- **Allowance counters:** no new table. `usage_counters` takes two new `metric` values, `ai_message` (the message cap) and `ai_cost_micro_usd` (reserved plus spent millionths of a dollar, per user and UTC day). Migration `0008` only adds the mode's check constraint and seed row.
- **Quota API:** `ChatStatusResponse` keeps `remaining_today` and `limit` for the pipeline and adds `mode`, `allowance_percent_left` and `messages_left` (null in the pipeline design and until M6-04); two new reasons, `user_allowance` and `message_cap`.
- **Admin route:** `PUT /v1/admin/ai-chat` takes `state`, `mode` or both; a mode change is audited as `admin.ai_chat_mode.set`. No new route.
- **Setting names and defaults:** `KS_CHAT_CONVERSATIONAL_HISTORY_MESSAGES` 10, `KS_CHAT_MAX_SEARCHES_PER_ANSWER` 2, `KS_CHAT_CONVERSATIONAL_WORST_CASE_INPUT_TOKENS` 18000 (was 9000 until 2026-12-25, OPEN-40), `KS_ALLOWANCE_DEMO_DAILY_USD` 0.01, `KS_ALLOWANCE_REGISTERED_DAILY_USD` 0.05, `KS_ALLOWANCE_ADMIN_DAILY_USD` 0.10, `KS_CHAT_DAILY_MESSAGE_CAP` 200.
- **SSE:** no new event. `searching` stays the first event; `generating` comes once, when the final answer starts, and its `sources` may be 0 in the conversational design.
- **Chat model:** `stream(messages, *, max_tokens, tools=())`; a stream may end with one `ChatToolCalls`; `PromptMessage` carries `tool_calls` or `tool_call_id`. `OpenRouterChatModel` refuses tools until M6-03.
- **Still open, for M6-03:** the exact tool-call format OpenRouter returns for each candidate model, and whether the final answer streams after a tool call for all of them (checked in M6-07's first paid run).

## 18. Status and how to pick up (2026-12-17)

Branch `claude/m6` (pushed so work can continue on another computer; no PR yet, so no CI has run on it).

| Step | State |
|---|---|
| Plan (`17494da`) | Approved by the Owner on 2026-12-16 |
| M6-01 contracts (`497cbd5`) | Built and checked locally: full Python suite 1,638 passed; one-connection API run 814 passed, 2 skipped; ruff and pyright clean; frontend lint, format, types and 333 tests clean |
| Owner review of the M6-01 contracts | **Approved by the Owner on 2026-12-17 (OPEN-36)**, all seven points as built |
| M6-02, M6-03, M6-04, M6-05, M6-08, M6-09 | Started 2026-12-17 in parallel, each in its own worktree branched from `claude/m6` |
| M6-06, M6-07, M6-10, M6-11 | Not started (they depend on the tasks above or on the evaluation key) |

**The seven contract points (OPEN-36, approved 2026-12-17):**
1. The cost allowance applies only to users answered by the conversational design. Users still on the pipeline keep today's question counts (Demo 20, Registered 100, Admin 100, and 100 a day for everyone together). The $0.20 global ceiling covers both designs.
2. Each model call first holds its worst-case cost (9,000 input plus 700 output tokens, about $0.00125), so an answer with two searches holds up to about $0.0038 while it runs and settles to the real cost (about $0.0006) right after. The last few cents of an allowance can therefore be refused. The allowance values are placeholders until M6-07 measures real costs. **Changed 2026-12-25 (Owner):** the assumed input is now 18,000, a provisional estimate, so one call holds about $0.00215 (OPEN-40).
3. An unreadable or missing mode counts as `pipeline` (chat keeps working on the tested design); an unreadable chat state still counts as `disabled`.
4. `PUT /v1/admin/ai-chat` takes `state`, `mode` or both; each change has its own audit entry; a switch applies from the next message, and an answer already running finishes in its own design.
5. `search_documents` takes only a query of up to 500 characters; anything else in the call is ignored, a malformed call counts as no search, and after 2 searches the model must answer.
6. No new SSE events: `searching` once, `generating` once when the answer starts, possibly with 0 sources.
7. The changed requirement texts: CHAT-02, CHAT-06, CHAT-07, CHAT-16, CHAT-20, AUTH-36 and EVAL-01 (section 6).

**Next:** M6-02, M6-03, M6-04, M6-05, M6-08 and M6-09 in parallel, each in its own worktree branched from `claude/m6` (section 9). M6-06 follows M6-02; the paid runs in M6-07 wait for the Owner's evaluation key (section 12.2, item 3).

**To pick up on another computer:** `git fetch origin`, then `git worktree add WORKTREES/m6 claude/m6` (or check the branch out), and read this section and OPEN-36. Local-only items that do not travel with the repository: the Terraform `terraform.tfvars` and `backend.hcl` (git-ignored, see the M4 deploy notes), the user environment variables holding tokens, and the scheduled reminders in the Claude desktop app.

**Other open follow-ups (not M6 work):**
- Branch `claude/m5-ac20` (pushed, no PR yet): the M5-AC20 production evidence and the corrected R2 token comments. The nightly sweep results are added to it after the 2026-12-24 removal check, then it becomes one docs PR.
- 2026-12-17: check the first nightly lifecycle sweep in the Worker log (expect HTTP 200, nothing removed).
- 2026-12-22: uptime check billing review (limit about $1 a month) and the cold-start remeasure.
- 2026-12-24: confirm the sweep removed the 2026-12-14 load-test document and the AC20 test document.
- By 2027-05-28: rotate the production OpenAI key `knowserve-prod`, which expires around 2027-06-11.

## Related docs

`../ROADMAP.md` (section 8), `../M7/plan.md` (outline), `../M4/handoff.md` (Deferred to M6), `../M5/handoff.md`, `../../backend/chat.md`, `../../backend/auth.md`, `../../contracts/chat-api.md`, `../../cross-cutting/evaluation.md`, `../../adr/0013-m4-chat-model.md`, `../../adr/0014-m4-retrieval-parameters-and-threshold-benchmark.md`, `../../adr/0015-m4-budget-reservation-and-stream-admission.md`, `../../adr/0016-m4-ai-chat-state-and-emergency-override.md`, `../../open-decisions.md`

### 18.1 Decisions from the parallel tasks (2026-12-22, OPEN-37)

Off-topic: no search, say it is off-topic. History: keep every completed answer. File name after replace: migration `0009` in M6. Firebase re-check: `roles/firebaseauth.viewer` via Terraform, fail open, 5-minute interval (OPEN-26 O2 amended). Sign-up enumeration: accepted limitation. Hebrew extraction: one-day time-boxed fix in M6, else known failures and M7. Follow-up work: answer-key fixes from the independent review plus the off-topic change, the history rule in `chat/conversational.py`, the off-topic instruction in `chat/prompt.py`, migration `0009`, the Terraform grant, the Hebrew time-box.
- **2026-12-22, switch rule 6 (Owner):** "within the $0.20 daily ceiling" is judged on the average cost per answer times the daily answer volume (default 100), not the most expensive answer; spikes are bounded by the per-call worst-case reservation in production.

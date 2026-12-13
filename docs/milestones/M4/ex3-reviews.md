# M4-EX3 independent reviews (plan section 11)

Date 2026-12-12. Branch `claude/m4-eval-policy` at `7e98db3` (PR #41). Four independent, read-only review agents, one per group of review points. Every Medium finding below was re-checked against the code by the lead; Low findings are as reported.

**Result: no Critical or High finding.** M4-EX3's condition (no open Critical or High) holds. The Owner approved fixing all five Medium findings; **R1 to R5 are fixed** (see "Fixes" below). The Low findings are deferred under WF-11.

| Reviewer | Plan points | Critical / High | Medium | Low |
|---|---|---|---|---|
| 1 | M4-02a retrieval isolation, M4-04a history re-check | 0 | 1 | 3 |
| 2 | M4-03c stream, M4-04c with M4-05c Admin AI-chat setting | 0 | 2 | 3 |
| 3 | M4-09 secrets and IAM | 0 | 1 | 2 |
| 4 | M4-07 authorization, log hygiene, injection, spec consistency | 0 | 1 | 4 |

## Medium findings (verified)

| # | Finding | Where | Smallest fix |
|---|---|---|---|
| R1 | An unexpected exception after the search phase (for example a transient database error during revalidation or the final access check) leaves the stream with no terminal event, and the message is saved `aborted` instead of `failed`. Breaks "exactly one `done` or `error`". | `apps/api/src/knowserve_api/chat/stream.py` `run_stream` (one `try/finally`, no catch-all after line 476) | Catch `Exception` in the body: stop the pump, finalize as `failed` / `GENERATION_FAILED`, yield the `error` event. |
| R2 | When no text arrived but the provider reported usage (for example reasoning used the whole output cap), the whole reservation is refunded and `cost_micro_usd` is 0, although OpenRouter billed. Repeated, real spend escapes the daily budget. Matches the literal ADR 0015 wording, so it is a spec gap. | `stream.py` `_Run._finalize` (`refund = no_token and outcome in (...)`) | If usage was reported, reconcile to the reported cost instead of refunding the reservation; the question refund can stay. |
| R3 | An assistant answer with no saved citations always stays in the prompt history, so an answer whose labels were all invalid survives revocation of the document it came from. Meets plan 7.3 literally, not the intent of CHAT-02 / SEC-09. Not a leak to another user. | `apps/api/src/knowserve_api/chat/prompt.py` `select_history` | Drop assistant messages without citations unless they are the fixed not-found text, or store and filter on the documents retrieved for that turn. |
| R4 | Answer text can reach an ERROR log: if the provider sends a lone surrogate, the save fails and `logger.exception` writes the driver error, which quotes the start of the answer (MON-05, SEC-18). A NUL loses the save without a leak. | `stream.py` lines 336, 354, 376, 382; `knowserve_core/chat_openrouter.py` (deltas passed as-is) | Log `error_class` only (no traceback), as `demo_cleanup.py` does; strip NUL and lone surrogates from deltas. |
| R5 | Production settings refuse fake providers but do not require the OpenRouter or OpenAI key. A missing key shows only as a 503 on every chat request, not at start-up. | `packages/backend_core/src/knowserve_core/settings.py` `_production_guards` | An API-only start-up check (the Worker shares `Settings` without the OpenRouter key), or accept the lazy 503 and record it. |

## Fixes (2026-12-12, Owner-approved)

Each fix has a test that fails when the fix is reverted (checked by reverting each one):

| # | Fix | Test |
|---|---|---|
| R1 | `run_stream` catches `Exception`: stops the provider call, saves `failed` / `GENERATION_FAILED`, sends one `error`. Cancellation still takes the `aborted` path. | `test_m4_ex3_r1_an_unexpected_error_mid_stream_still_ends_with_one_error_event` |
| R2 | A call with no text but reported usage refunds the question and charges the reported cost. ADR 0015 and `chat.md` amended. | `test_m4_ex3_r2_a_billed_call_with_no_text_keeps_its_cost_in_the_budget` |
| R3 | `select_history` drops an uncited assistant message unless it is the fixed not-found text. `plan.md` 7.3 and `chat.md` amended. | `test_m4_ex3_r3_an_uncited_answer_leaves_history_unless_it_is_the_not_found_text` |
| R4 | The four cleanup log lines record only `error_class` (no traceback). Model deltas lose NUL and lone surrogates (`clean_model_text`). | `test_m4_ex3_r4_a_failed_save_logs_no_traceback_and_no_answer_text`, `test_m4_ex3_r4_model_text_loses_nul_and_lone_surrogates` |
| R5 | The API refuses to start in production without `KS_OPENROUTER_API_KEY` or `KS_OPENAI_API_KEY` (API only; the Worker shares `Settings`). Deploys are manual, and a revision that fails to start does not replace the serving one. | `test_m4_ex3_r5_production_refuses_to_start_without_a_chat_key` |

## Low findings (as reported)

- Retrieval and history (reviewer 1):
  - Citations in history ignore a newer revision: the old page stays linked.
  - `count_incompatible_revisions` is never called, so an embedding-model change silently empties retrieval with no log.
  - A malformed `conversation_id` in the stream body gives 422, not the uniform 404.
- Stream and Admin setting (reviewer 2):
  - The finalize and undo tasks are not strongly referenced.
  - The audit shows `unchanged` when an unreadable stored state is rewritten to `disabled`.
  - First-write race when the settings row is missing (the migration seeds it).
- Secrets and IAM (reviewer 3):
  - `KS_OPENROUTER_BASE_URL` can redirect the key in production.
  - The rollback note understates the effect of disabling a secret version on scale-from-zero.
- Cross-cutting (reviewer 4):
  - A NUL in the question gives 500, not 422.
  - `KS_CHAT_MAX_QUESTION_CHARS` is never read (verified).
  - Failed or aborted messages store raw, uncleaned model text (same user only).
  - Model-written links are clickable.

## Confirmed correct (summary)
- **Retrieval:** stays inside the department's visible current revisions. The threshold is applied before `LIMIT`, there is no cache, the department comes only from the session, Admin has no bypass, and the embedding-space match is exact.
- **Revoked citations:** they leak nothing, every turn retrieves again, and other users' or departments' conversations are a uniform 404.
- **Admission order:** paid work only starts after every refusal check. Refusals cost nothing, no connection is held during the model wait, and the admission and budget races are atomic.
- **Finalize:** runs once, shielded, in the approved AC06 order.
- **Admin setting:** Admin-only, CSRF and Origin enforced, the audit holds only allowed fields, it fails closed, and the kill switch outranks the state.
- **Secrets and IAM:** least privilege per secret, no secret values in code or Terraform, the two-stage apply order is safe, providers are fixed in Terraform, and keys are `SecretStr` and never logged.
- **Prompt and proxy:** the injection boundaries hold, all 8 routes match the contract, the limits and error codes match the docs, and the proxy allowlist is unchanged.

## Tests during the review
- Run alone by the lead after the reviews: `test_m4_stream.py`, `test_m4_ai_chat_setting.py` and `test_m4_stream_admission.py`, 57 passed. A failure one reviewer saw came from several reviewers sharing one local test database at once.
- The reviewers' other runs passed: retrieval, conversations, prompt, citations, contract, chat status, layer A and the OpenRouter client.

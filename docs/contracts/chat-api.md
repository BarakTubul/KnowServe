# Chat API contract (M4)

Requirements: CHAT-01 to CHAT-20, ADM-19, FE-CHAT-*, FE-ADM-14, SEC-06, SEC-07, SEC-17, COST-02, COST-03, MON-02. Plan: `docs/milestones/M4/plan.md`. Decisions: ADR 0011 to 0016.

M4-01 fixes this contract. The routes are registered as `501 NOT_IMPLEMENTED` stubs with their final models, guards and OpenAPI shapes. The slices M4-03c (stream), M4-04a (conversations), M4-04b (quota and budget) and M4-04c (AI setting) fill in the behavior. A change to anything here needs Owner approval and a regenerated `openapi.json` (WF-03).

## Routes

All routes are under `/v1`. Mutations need the CSRF token and a matching Origin (AUTH-14). The 401, 403 and 409 rules are the existing ones (`auth-session.md`).

| Method and path | Auth | Guards | Body | Success |
|---|---|---|---|---|
| `POST /v1/chat/stream` | any signed-in identity | session, CSRF, active department | `ChatStreamRequest` | `200 text/event-stream` (see Stream) |
| `GET /v1/chat/status` | any signed-in identity | session | none | `ChatStatusResponse`. Reads only and consumes nothing |
| `GET /v1/conversations?q=&cursor=&limit=` | any signed-in identity | session, active department | none | `ConversationListResponse` (M2 cursor style) |
| `GET /v1/conversations/{conversation_id}` | any signed-in identity | session, active department | none | `ConversationDetail` |
| `PATCH /v1/conversations/{conversation_id}` | any signed-in identity | session, CSRF, active department | `ConversationRenameRequest` | `ConversationOut` |
| `DELETE /v1/conversations/{conversation_id}` | any signed-in identity | session, CSRF, active department | none | `204` |
| `POST /v1/conversations/{conversation_id}/stop` | any signed-in identity | session, CSRF, active department | none | `204`. Stops the answer streaming in that conversation (CHAT-12, added 2026-12-15). Idempotent: `204` also when nothing is streaming. A foreign, other-department, unknown or malformed id is the uniform `404 CONVERSATION_NOT_FOUND` |
| `GET /v1/admin/ai-chat` | Admin | session, Admin | none | `AiChatSettingResponse` |
| `PUT /v1/admin/ai-chat` | Admin | session, Admin, CSRF | `AiChatSettingRequest` | `AiChatSettingResponse` (idempotent) |

Guard order on the stream route: session (401), CSRF and Origin (403), body validation (422), active department (409), then the conversation check (404). The route then runs the AI gate, stream admission, quota and budget in that order (plan 7.1). A refusal at any step stops the request before the next one. In particular a 422 or 409 never uses a question, and a gate refusal never reads the quota.

Only the Admin routes are limited to the Admin. In the regular chat, conversation and status routes the Admin is an ordinary user and follows the active-department rules (SEC-17).

### Models

All request models forbid extra fields (422). Definitions are in `apps/api/src/knowserve_api/chat/schemas.py` and appear in `openapi.json`.

- `ChatStreamRequest`: `conversation_id` (uuid, optional) and `message` (1 to 2,000 characters, not blank). Nothing else. The department comes from the session and the model from server configuration (CHAT-09, CHAT-16).
- `ChatStatusResponse`: `available`, `reason` (`ok`, `ai_disabled`, `admin_only`, `emergency_override`, `global_quota`, `user_quota`, `budget`), `remaining_today`, `limit`. Under `admin_only` the Admin gets `ok` and everyone else gets `admin_only`.
  - **M6 (decisions 9 and 11):** `mode` (`pipeline` or `conversational`): the design that answers the caller's next message, from the chat mode and the caller's role. `allowance_percent_left` (0 to 100, rounded down) and `messages_left`: the conversational design's daily cost allowance and message cap; `null` in the pipeline design (filled since M6-04). Two more `reason` values for the conversational design: `user_allowance` and `message_cap`. The pipeline keeps `remaining_today` and `limit` until M7.
- `ConversationOut`: `id`, `title`, `created_at`, `updated_at`. `ConversationListResponse`: `items`, `next_cursor`, `has_more`.
- `ConversationDetail`: a `ConversationOut` plus `messages`. Each message has `id`, `role`, `content`, `status` (`done`, `streaming`, `failed`, `aborted`), `failure_code`, `created_at`, `completed_at` and `citations`.
- `ConversationCitationOut`: `label` (`S1`, `S2`, ...), `available`, and `document_id`, `page`, `title`. When access was lost, `available` is false and the other three are null: no link, page, title or content (M4-AC15).
  - **M5 (CHAT-15, decision 3):** `earlier_version` (bool, default false). True when the document is still visible but the cited revision is no longer its current one (it was replaced): `available` stays true, `document_id` and `title` point at the current document, and `page` is null, because the old page may say something else now. The frontend shows "from an earlier version" and links to the document without a page target. Such answers are also left out of the prompt history, like answers with unavailable citations.
- `ConversationRenameRequest`: `title`, 1 to 120 characters, not blank, trimmed.
- `AiChatSettingResponse`: `state` (`disabled`, `admin_only`, `enabled`), `emergency_override_active`, `updated_at`, and since M6 `mode` (`pipeline`, `conversational_admins`, `conversational_all`) and `mode_updated_at`. `AiChatSettingRequest`: `state`, `mode` or both (at least one, 422 otherwise). Each one given is set and audited on its own: `admin.ai_chat.set` for the state, `admin.ai_chat_mode.set` (old mode, new mode, result, request id) for the mode.

### Error codes

New in M4: `CHAT_BUSY` (429) and `CONVERSATION_NOT_FOUND` (404). A conversation id that is malformed, unknown, owned by someone else, in another department or owned by another Demo visitor returns the same 404 body. Reused: `QUOTA_EXCEEDED` (429), `AI_UNAVAILABLE` (503), `ACTIVE_DEPARTMENT_REQUIRED` (409), `VALIDATION_ERROR` (422). Every user-facing code needs a friendly message in the English and Hebrew catalogs (PROD-13). The catalog entries come with the frontend slice and are a pending item (see below).

## Stream (`text/event-stream`)

Refusals before the stream opens (401, 403, 409, 422, 429, 503) use the normal error envelope, not a stream. Once the first event is sent, a failure ends with one `error` event. Headers: `Cache-Control: no-cache, no-transform`, `X-Accel-Buffering: no`.

| Event | Data (JSON, one `data:` line, fields fixed, no extras) |
|---|---|
| `searching` | `{conversation_id, message_id}`. First event. A new conversation learns its id here. **Conversational design (M6):** the first event is still `searching` with the same data, sent before the first model call; the model may then search 0 to `KS_CHAT_MAX_SEARCHES_PER_ANSWER` (2) times, and no further event marks each search (the payload is fixed) |
| `generating` | `{sources}` with `sources >= 1` in the pipeline. **Conversational design:** sent once, when the final answer starts streaming; `sources` is the number of chunks the turn's searches returned and may be 0 (small talk, reworking an earlier answer, or a search that found nothing) |
| `delta` | `{text}` |
| `done` | `{message_id, text, citations: [{label, document_id, page, title}], usage_available}`. `text` is the stored, citation-cleaned answer |
| `error` | `{code, message}` with `code` one of `GENERATION_FAILED`, `ANSWER_TIMEOUT`, `SOURCE_ACCESS_CHANGED`, `AI_UNAVAILABLE`, `RETRIEVAL_FAILED`, `ANSWER_TRUNCATED` (the provider stopped at the output token limit, `finish_reason: length`: the message is saved `failed` with its partial text and no citations, in both chat designs, and is never used as history; OPEN-41) |

Exactly one terminal event (`done` or `error`) ends every stream the client still reads. Two endings send none, because the client has already closed the stream: a disconnect, and a Stop request (`POST /v1/conversations/{id}/stop`). In production the client's disconnect never reaches the container, so the Stop button calls that route as well as aborting the request. The stream checks for a Stop every `KS_CHAT_STOP_POLL_SECONDS` (1) during generation and once before the model call; it then cancels the provider request and saves the partial text as `aborted`, exactly like a disconnect. A keepalive is the comment line `: keepalive` and never an event. The data line is compact JSON with newlines escaped, so an answer with line breaks stays one line. The models are in `knowserve_core/chat_contract.py` (`SSE_EVENT_MODELS`, `format_sse_event`). A "not found" answer (nothing above the similarity threshold) is a normal `searching` then `done` with no citations and no model call.

Time limits: the stream ends at `KS_CHAT_MAX_STREAM_SECONDS` (90), counted from the instant stream admission returns (it includes quota, writes, embedding and retrieval, so the lease, which lasts 120 s, outlives every running stream), a provider that sends no token within `KS_CHAT_FIRST_TOKEN_TIMEOUT_SECONDS` (20) ends with `ANSWER_TIMEOUT`, and a keepalive goes out every 15 s. The proxy side is in `proxy.md`.

## The AI gate

Two independent controls decide whether a request may use the model (CHAT-17, CHAT-20, ADR 0016):

1. The emergency override `KS_AI_KILL_SWITCH`, an environment value.
2. The operational state, stored in `operational_settings` under the key `ai_chat_state`: `disabled`, `admin_only` or `enabled`. A missing, unreadable or unknown value counts as `disabled`.

The override outranks every state. The whole rule is the pure function `decide_gate` in `knowserve_core/chat_contract.py`, so it can be tested as a table.

| Override | State | Admin | Registered | Demo |
|---|---|---|---|---|
| on | any | refused | refused | refused |
| off | `disabled` | refused | refused | refused |
| off | `admin_only` | allowed | refused | refused |
| off | `enabled` | allowed | allowed | allowed |

"Allowed" only means the gate lets the request on. Department and document rules (SEC-07, SEC-17), the quotas and the budget still apply, and the Admin has no bypass. Every refusal returns the same friendly `AI_UNAVAILABLE` and the status route reports the reason. The state is read on every request and every 3 s during a stream, so a more restrictive state stops a running stream within the revalidation interval.

## The chat mode (M6, decisions 2 and 11)

Next to the state that says who may chat, the chat mode says how chat answers. It is stored in `operational_settings` under the key `ai_chat_mode` and changed by an Admin through `PUT /v1/admin/ai-chat`. A missing, unreadable or unknown value counts as `pipeline`. Migration `0008` seeds `pipeline`, so a deploy changes nothing users see.

| Mode | Admin | Registered | Demo |
|---|---|---|---|
| `pipeline` | pipeline | pipeline | pipeline |
| `conversational_admins` | conversational | pipeline | pipeline |
| `conversational_all` | conversational | conversational | conversational |

The rule is the pure function `effective_chat_mode` in `knowserve_core/chat_contract.py`. The mode is read once per message: a running answer keeps its design. The gate (who may chat) still decides first.

**The conversational design** (built in M6-03; `docs/milestones/M6/plan.md` section 7.2):
- The model receives the system prompt, the last `KS_CHAT_CONVERSATIONAL_HISTORY_MESSAGES` (10) messages of the conversation (answers only, never earlier search results; answers excluded today stay excluded) and the new message, and is offered one tool, `search_documents`.
- `search_documents` takes only `query` (1 to 500 characters, JSON schema `SEARCH_DOCUMENTS_PARAMETERS`). Department, permissions, `top_k` and the threshold come from the session and settings; extra arguments are ignored; malformed arguments count as no search.
- At most `KS_CHAT_MAX_SEARCHES_PER_ANSWER` (2) searches per answer; a further call is refused and the model is told to answer with what it has.
- Every model call of the loop first holds an estimated cost (`KS_CHAT_CONVERSATIONAL_WORST_CASE_INPUT_TOKENS`, 18,000 input tokens plus the output cap) against the user's allowance and the global ceiling, and settles to the real cost after. The value is a reservation estimate, provisional (OPEN-40): it does not count, limit or truncate the model input, and a larger request is sent unchanged.
- Citations map only to chunks this turn's searches returned and that are still authorized (CHAT-11). An answer with no search carries no citations.
- Stop, revalidation, the time limits and the error events are the same as in the pipeline. A limit reached between two calls of one answer ends it with the `error` event `AI_UNAVAILABLE` (no new code); for the user's own allowance the message names the retry time.
- Built in M6-03 (`chat/conversational.py`; see `docs/backend/chat.md`). The allowance service there is M6-03's stand-in until M6-04 lands.

## Daily cost allowance (M6 decision 9, AUTH-36 revised)

Applies to the conversational design only; the pipeline keeps the question counts until M7. Per user and UTC day, in `usage_counters`: the metric `ai_message` counts messages against `KS_CHAT_DAILY_MESSAGE_CAP` (200), and `ai_cost_micro_usd` holds reserved plus spent millionths of a dollar against the role's allowance (`KS_ALLOWANCE_DEMO_DAILY_USD` 0.01, `KS_ALLOWANCE_REGISTERED_DAILY_USD` 0.05, `KS_ALLOWANCE_ADMIN_DAILY_USD` 0.10; example values, final values from M6-07). The global `KS_AI_DAILY_BUDGET_USD` ceiling (0.20) still applies to every call. Refusals: the message cap and the allowance give `429 QUOTA_EXCEEDED` with the retry time; the global ceiling gives `503 AI_UNAVAILABLE`, as today. Interface: `CostAllowanceService` (`admit_message`, `reserve_call`, `settle_call`, `snapshot`), built in M6-04.

**Built in M6-04** (`knowserve_core/allowance.py`, `PostgresCostAllowanceService`, provider `get_cost_allowance_service(settings, clock)`):
- `admit_message` counts one `ai_message` with a conditional update (`count < cap`) or refuses with `message_cap`; it reserves no money.
- `reserve_call` is one transaction with two conditional updates, first the user's `ai_cost_micro_usd` row (`count + worst <= allowance`), then the global `ai_usage_daily` row (`cost + worst <= ceiling`, the row the pipeline's budget uses, so both designs share one ceiling). Each update waits on its row lock and re-checks the condition, so two concurrent messages cannot both pass the last of an allowance or the ceiling. If either matches nothing the transaction rolls back and the refusal (`user_allowance` or `budget`) takes nothing. `settle_call` swaps the reservation for the real cost on both rows (clamped at 0, a failed call settles with 0) in the same lock order.
- The kill switch (`KS_AI_KILL_SWITCH`) refuses `admit_message` and `reserve_call` with reason `budget` before any counter is touched, which maps to the same `503 AI_UNAVAILABLE` as in the pipeline. `allowance_error` maps refusals: `message_cap` and `user_allowance` to `429 QUOTA_EXCEEDED` with `Retry-After` (seconds to the next UTC day), `budget` to `503 AI_UNAVAILABLE`.
- `GET /v1/chat/status` for a conversational caller: `allowance_percent_left` (reserved plus spent against the role's allowance, rounded down) and `messages_left`; the reason after the gate is `message_cap`, then `user_allowance`, then `budget`, each when one more message or one more worst-case call (`KS_CHAT_CONVERSATIONAL_WORST_CASE_INPUT_TOKENS` plus the output cap, $0.00125 by default) would not fit. So `allowance_percent_left` can be above 0 while the reason is `user_allowance` (OPEN-36 point 2). The question quotas do not apply to a conversational caller; pipeline callers are unchanged and get `null` in both fields.
- A call that crosses UTC midnight settles on the new day's counters (clamped at 0), as the pipeline's budget does.

## Stream admission (correction A, ADR 0015)

At most one active stream per user and `KS_CHAT_MAX_IN_FLIGHT_GLOBAL` (20) in total. Counting active messages and then inserting is racy, so admission is one short PostgreSQL transaction (`PostgresStreamAdmission` in `knowserve_core/stream_admission.py`):

1. `SELECT ... FOR UPDATE` on the one-row `chat_admission_gate`. Concurrent admissions queue here, so the count below cannot be read by two requests at once.
2. Delete expired leases.
3. `INSERT INTO chat_stream_leases ... ON CONFLICT (user_id) DO NOTHING`. The unique `user_id` is the per-user limit. No row returned means `user_busy`.
4. Count the leases. If the count is above the global limit, roll back and refuse with `global_busy`. A refusal leaves no row.
5. Commit and return the lease id.

The caller maps either refusal to `429 CHAT_BUSY`. The lease expires at `KS_CHAT_MAX_STREAM_SECONDS + KS_CHAT_LEASE_GRACE_SECONDS` (120 s by default), so a crashed instance gives its slot back with no cleanup job. `release` deletes by lease id, is idempotent, and runs in the shielded cleanup of the stream (a cancelled or failed stream releases at once). No lock is held while the model is generating. A missing gate row raises an error and admits nobody (fail closed). No advisory locks, no Redis and no new infrastructure.

The lease table does not hold the message id, because admission happens before the message exists. The existing stale-message rule and the Demo cleanup cascade are unchanged (a user's lease row goes with the user).

## Interfaces (`knowserve_core/chat_interfaces.py`)

Protocols with fakes. Slices implement them. Changing a signature needs Owner approval.

| Interface | Content | Implemented by |
|---|---|---|
| `ChatModel` | `stream(messages, *, max_tokens, tools=())` yields `ChatDelta` pieces and then one `ChatUsage` (prompt, completion and reasoning tokens, optional cost in micro-dollars). With tools (M6) it may end with one `ChatToolCalls` instead of text. Messages may carry `tool_calls` (assistant) or `tool_call_id` (role `tool`). Cancellable. Raises `ChatModelError` | `FakeChatModel` (M4-01), `OpenRouterChatModel` (M4-03b). `build_chat_model` refuses the fake in production |
| `Retriever` | `retrieve(...)` returning `RetrievedChunk` rows, with the access filter in the same `WHERE` as the ordering | M4-02a |
| `AiGate` | `check(session, identity)` returning a `GateDecision`, reading the state and the override | M4-04c |
| `AiBudgetService` | `reserve_budget`, `reconcile_budget`, `refund_ai_question` | M4-04b |
| `ChatStore` | `create_exchange`, `finish_message` for conversations, messages and citations, each write with its own short session | M4-04a |
| `CostAllowanceService` | `admit_message`, `reserve_call`, `settle_call`, `snapshot` returning `AllowanceDecision` and `AllowanceSnapshot` (M6) | M6-04 |
| `StreamAdmission` | `acquire(session, *, user_id)` returning an `AdmissionResult` (`lease_id` or a `refusal` of `user_busy` or `global_busy`), and `release(session, *, lease_id)` | `PostgresStreamAdmission` (M4-01) |

## Schema (migration `0005`)

Additive only. M3 code never touches the new tables.

- `conversations`: `user_id` cascades from `users`, `department_id`, `title` (up to 120 characters).
- `chat_messages`: `conversation_id` cascades, `seq` unique per conversation, `role` (`user`, `assistant`), `status` (`done`, `streaming`, `failed`, `aborted`), `failure_code`, `model`. A user message is always `done`. A partial index covers `streaming` rows.
- `chat_citations`: `message_id` cascades, `ordinal` (the label number), `document_id`, `revision_id`, `chunk_id`, `page`. No foreign key to documents or chunks, so a later hard delete does not touch them (ADR 0011).
- `ai_usage_events`: `user_id` is set to null when the user is deleted, so cost evidence outlives an expired Demo. No text columns. `outcome` is `done`, `aborted`, `failed` or `not_found`.
- `ai_usage_daily.cost_micro_usd`: the day's reserved plus spent dollar budget (ADR 0015).
- `operational_settings`: `key`, `value` with a check that allows only the three states for `ai_chat_state`, `updated_at`, `updated_by`. Seeded with `ai_chat_state = disabled`.
- `chat_admission_gate` (one row, `id = 1`) and `chat_stream_leases` (unique `user_id`, index on `expires_at`).

No vector index (ADR 0012). Downgrade drops the new tables and the new column.

Migration `0006` (2026-12-15, additive): `chat_messages.stop_requested_at`, a nullable timestamp written by the Stop route on the streaming answer and polled by the stream. Downgrade drops the column.

## Configuration

The keys are in `config-and-deploy.md` and `.env.example`. Production refuses `KS_LLM_PROVIDER=fake`.

## Status: what is and is not done in M4-01

Done and tested: the schema, the models, the route stubs with guards, the OpenAPI shapes, the SSE schemas, the gate rule, the interfaces, the fakes, the settings with their validators, and the atomic admission.

Implemented since: the chat stream route (M4-03c; `chat/stream.py`, tested in `apps/api/tests/test_m4_stream.py` with the scripted model and a controlled embedder: order of events, citation cleaning, not found, gate, busy, quota, budget, refunds, the 90 s cap from admission, first-token timeout, revalidation, Stop saved as aborted), the conversation store and the list, open, rename and delete routes with the one-query citation re-check (M4-04a; `chat/store.py`), the AI gate and the Admin setting routes (M4-04c), and the dollar budget, refund, usage events and `GET /v1/chat/status` (M4-04b; `knowserve_core/ai_budget.py`, `chat/status.py`), and the authorized retriever with the exact embedding-space match and the API query embedder (M4-02a; `knowserve_core/retrieval.py`, `chat/embedder.py`). The prompt builder, the citation parser and validator and the fixed localized not-found text (M4-03a; `chat/prompt.py`, `chat/citations.py`), and the OpenRouter chat model, a thin httpx streaming client behind `ChatModel` that `build_chat_model` builds when `KS_LLM_PROVIDER=openrouter` (M4-03b; `knowserve_core/chat_openrouter.py`, tested against a mock transport only, with no real provider call). Pending in later slices, each with its own test (not skipped or expected to fail, they do not exist yet): the real stream behavior and its security gates (M4-AC01, 02, 04, 08, 10 to 15, 26 to 29), the production-key start-up checks, the frontend catalog entries for the new codes, and the proxy test for the chat POST.

Migration `0008` (M6, additive): a check constraint for `operational_settings` key `ai_chat_mode` (`pipeline`, `conversational_admins`, `conversational_all`) and the row seeded with `pipeline`. The allowance uses new `metric` values in `usage_counters`, so no table changes. Downgrade deletes the mode row and the new counter rows and drops the check.

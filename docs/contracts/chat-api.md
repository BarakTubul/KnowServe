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
- `ConversationOut`: `id`, `title`, `created_at`, `updated_at`. `ConversationListResponse`: `items`, `next_cursor`, `has_more`.
- `ConversationDetail`: a `ConversationOut` plus `messages`. Each message has `id`, `role`, `content`, `status` (`done`, `streaming`, `failed`, `aborted`), `failure_code`, `created_at`, `completed_at` and `citations`.
- `ConversationCitationOut`: `label` (`S1`, `S2`, ...), `available`, and `document_id`, `page`, `title`. When access was lost, `available` is false and the other three are null: no link, page, title or content (M4-AC15).
  - **M5 (CHAT-15, decision 3):** `earlier_version` (bool, default false). True when the document is still visible but the cited revision is no longer its current one (it was replaced): `available` stays true, `document_id` and `title` point at the current document, and `page` is null, because the old page may say something else now. The frontend shows "from an earlier version" and links to the document without a page target. Such answers are also left out of the prompt history, like answers with unavailable citations.
- `ConversationRenameRequest`: `title`, 1 to 120 characters, not blank, trimmed.
- `AiChatSettingResponse`: `state` (`disabled`, `admin_only`, `enabled`), `emergency_override_active`, `updated_at`. `AiChatSettingRequest`: `state` only.

### Error codes

New in M4: `CHAT_BUSY` (429) and `CONVERSATION_NOT_FOUND` (404). A conversation id that is malformed, unknown, owned by someone else, in another department or owned by another Demo visitor returns the same 404 body. Reused: `QUOTA_EXCEEDED` (429), `AI_UNAVAILABLE` (503), `ACTIVE_DEPARTMENT_REQUIRED` (409), `VALIDATION_ERROR` (422). Every user-facing code needs a friendly message in the English and Hebrew catalogs (PROD-13). The catalog entries come with the frontend slice and are a pending item (see below).

## Stream (`text/event-stream`)

Refusals before the stream opens (401, 403, 409, 422, 429, 503) use the normal error envelope, not a stream. Once the first event is sent, a failure ends with one `error` event. Headers: `Cache-Control: no-cache, no-transform`, `X-Accel-Buffering: no`.

| Event | Data (JSON, one `data:` line, fields fixed, no extras) |
|---|---|
| `searching` | `{conversation_id, message_id}`. First event. A new conversation learns its id here |
| `generating` | `{sources}` with `sources >= 1` |
| `delta` | `{text}` |
| `done` | `{message_id, text, citations: [{label, document_id, page, title}], usage_available}`. `text` is the stored, citation-cleaned answer |
| `error` | `{code, message}` with `code` one of `GENERATION_FAILED`, `ANSWER_TIMEOUT`, `SOURCE_ACCESS_CHANGED`, `AI_UNAVAILABLE`, `RETRIEVAL_FAILED` |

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
| `ChatModel` | `stream(messages, *, max_tokens)` yields `ChatDelta` pieces and then one `ChatUsage` (prompt, completion and reasoning tokens, optional cost in micro-dollars). Cancellable. Raises `ChatModelError` | `FakeChatModel` (M4-01), `OpenRouterChatModel` (M4-03b). `build_chat_model` refuses the fake in production |
| `Retriever` | `retrieve(...)` returning `RetrievedChunk` rows, with the access filter in the same `WHERE` as the ordering | M4-02a |
| `AiGate` | `check(session, identity)` returning a `GateDecision`, reading the state and the override | M4-04c |
| `AiBudgetService` | `reserve_budget`, `reconcile_budget`, `refund_ai_question` | M4-04b |
| `ChatStore` | `create_exchange`, `finish_message` for conversations, messages and citations, each write with its own short session | M4-04a |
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

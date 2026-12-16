# Backend RAG chat and citations

**Status:** Target spec (M4, the first usable MVP). **Implemented on the target tree and tested with fakes** (see "Current implementation (target, M4)", audited for M4-EX5 on 2026-12-08). It has not yet run against the real provider in a recorded check (M4-AC34), or through the Pages proxy and in production (M4-AC20, M4-AC30). The legacy code (a LlamaIndex FunctionAgent over Chroma) is not migrated.

## Purpose
Answer questions grounded only in documents the caller's active department may read, with validated page citations, streamed over SSE. Conversations are persisted per identity and department. Quality is measured in `../cross-cutting/evaluation.md`.

## Target requirements
| ID | Requirement | Milestone |
|---|---|---|
| CHAT-01 | A chat endpoint accepts a POST (conversation id or new conversation, plus the user message) and responds with an **SSE stream over the fetch response**. An invalid body returns 422 and no session returns 401. | M4 |
| CHAT-02 | Multi-turn: prior messages **of the same conversation** may be used to rewrite the question. In the pipeline design **every turn performs a new retrieval** under current permissions. **Revised in M6 (OPEN-35, decision 10):** in the conversational design the model sees the last 10 messages (answers only, never earlier search results) and decides whether to search, 0 to 2 times; any document text it sees comes from a search run in this turn under current permissions. Previously retrieved chunks are never assumed to still be authorized, and prior **answer text is never treated as trusted evidence**: grounding and citations come only from this turn's authorized chunks. Prior answer text that cites a now-unauthorized document is excluded from the model context (OPEN-11). | M4 |
| CHAT-03 | SSE events are `searching`, `generating`, token/delta, `done` (with validated citations) and `error`. The exact payload schema is part of the API contract. | M4 |
| CHAT-04 | The **Authorized Retriever** uses custom SQLAlchemy + pgvector SQL that applies the SEC-07 constraints before ordering and Top-K (SEC-08). Top-K is initially **5**, with a tunable similarity threshold (OPEN-03). There is no reranker or keyword hybrid search in the MVP. | M4 |
| CHAT-05 | With no active department the request is refused with **409 `ACTIVE_DEPARTMENT_REQUIRED`** before any retrieval (OPEN-14). With no authorized relevant chunks above the threshold, the answer contains no document content and says the information was not found. | M4 |
| CHAT-08 | Answers state only supported organizational facts. They give a partial answer when the evidence is partial, explicitly describe contradictions between documents with each source cited, and admit "not found" when support is insufficient. | M4 |
| CHAT-09 | Authorization comes only from the backend session and active department, never from model output or user text. Documents and prompts are lower trust than system instructions, and the model has no admin tools (SEC-12). | M4 |
| CHAT-10 | Failures during streaming produce an `error` event and close the stream. The stream never hangs, and a partial response is recorded honestly. | M4 |
| CHAT-11 | **Citations are validated by the backend**: they map only to chunks actually retrieved and authorized in this turn (document, revision, page). Invented or unknown source ids are rejected. Final citations are emitted only after validation. | M4 |
| CHAT-11a | A reply that is only the fixed not-found sentence carries no citation, whatever labels the model added; the validator enforces it (added 2026-12-14). | M4 |
| CHAT-12 | **Stop**: the client aborts with AbortController **and** calls `POST /v1/conversations/{id}/stop` (added 2026-12-15, because in production the client's disconnect never reaches the Cloud Run container). The backend cancels downstream token generation and records the response as aborted/partial, whether it learns of the Stop from the disconnect or from the stored stop request (`chat_messages.stop_requested_at`, polled every `KS_CHAT_STOP_POLL_SECONDS`). | M4 |
| CHAT-13 | If access to a retrieved document is revoked during a stream, the backend revalidates (at least before final citations), stops sending further content derived from that document, and omits its citations (SEC-09, OPEN-11). | M4/M5 |
| CHAT-14 | Conversations and messages are stored per identity **and** department. Users can list, search by title, rename and delete conversations. | M4 |
| CHAT-15 | Displaying conversation history re-checks each citation's current access. Saved answer text stays visible (approved OPEN-11 tradeoff, see SEC-09). Citations to revoked or deleted documents are returned without a link, page target or quoted/source content, marked unavailable. M5 (decision 3): a citation to a revision that is no longer current comes back with `earlier_version` true, a document link and no page (`../contracts/chat-api.md`). | M4/M5 |
| CHAT-16 | LlamaIndex is used as library components. Authorization, lifecycle, orchestration and citations stay in application code. The chat LLM goes through **OpenRouter** (`openai/gpt-6-luna` with reasoning effort `none` and a 700-token output cap, ADR 0013; the broader comparison is M6, OPEN-02). There is no user model selection, automatic fallback or multi-cloud failover. **M6:** in the conversational design the client offers the model exactly one tool, `search_documents`, whose query is the only input the model controls; authorization, retrieval, citation validation and the loop limits stay in application code. | M4 |
| CHAT-17 | When the budget is exhausted, the kill switch is on (COST-04/05) or the LLM is down, no live generation happens and a clear message is shown. Documents and history stay available, and optional labeled pre-verified samples respect the active department's permissions. | M4 |
| CHAT-18 | Try Demo visitor conversations are isolated per visitor and department and are purged with the visitor (AUTH-16). | M4 |
| CHAT-19 | Every LLM call goes through quota checks and budget reservation first (COST-02, COST-03). | M4 |
| CHAT-20 | **Operational AI Chat state.** Whether chat may run is decided by a three-state setting stored in PostgreSQL (`operational_settings`, key `ai_chat_state`) and an independent emergency override, `KS_AI_KILL_SWITCH`. The states are `disabled` (nobody, the Admin included), `admin_only` (an authenticated Admin only, with the normal active-department and document rules and no bypass, SEC-17) and `enabled` (every eligible identity, still subject to authentication, quotas and budget). Production starts `disabled`. The override outranks all three states. A missing, unreadable or unknown value counts as `disabled` (SEC-13). The state is read on every request and revalidated every `KS_CHAT_REVALIDATE_SECONDS` (3) while streaming, so a more restrictive state cancels the provider call of every stream it no longer permits, ends it with the `error` event `AI_UNAVAILABLE`, saves the partial text as `failed` and releases the slot. A refusal causes no embedding, retrieval, quota use or model call and answers 503 `AI_UNAVAILABLE`. Changing the state needs no deploy. The Admin routes are ADM-19. **M6 (decisions 2 and 11):** a second setting, the chat mode (`ai_chat_mode`: `pipeline`, `conversational_admins`, `conversational_all`), says which design answers; unknown counts as `pipeline`; read once per message; changed by an Admin without a deploy (`docs/contracts/chat-api.md`, "The chat mode"). | M4, M6 |

### Retired IDs (do not reuse)
| ID | Was | Reason |
|---|---|---|
| CHAT-06 | `list_accessible_documents_tool` agent tool | The target keeps retrieval and authorization in application code (CHAT-16), not model-invoked tools. **M6 (OPEN-35):** still excluded. The one tool the conversational design offers is `search_documents`, which is application code: the model supplies only a query, and the Authorized Retriever applies the session's department and permissions. Listing documents is not offered. |
| CHAT-07 | `fetch_document_tool` returning full text | Same as CHAT-06; full-text access goes through the protected viewer (DOC-04). Still excluded in M6. |

## Required tests
| Req | Level | Scenario | Expected |
|---|---|---|---|
| CHAT-01 | integration | Empty message / no session / valid request | 422 / 401 / `text/event-stream` |
| CHAT-02 | integration | Turn 1 cites doc X; X is revoked; turn 2 asks a follow-up | turn 2 retrieval excludes X; the turn-1 answer text is not in the model context (fake LLM records the prompt); no X citation |
| CHAT-03 | integration | Fake LLM stream | event order: searching → generating → token… → done |
| CHAT-04 | integration (pgvector) | Forbidden chunks are nearest; threshold set | only permitted chunks, ≤5, above the threshold |
| CHAT-05 | integration | Question with no permitted evidence; request with no active department | "not found" answer, no citations; 409 `ACTIVE_DEPARTMENT_REQUIRED` with no LLM call |
| CHAT-08 | eval | Partial / conflicting / negative cases (EVAL-01) | rubric pass |
| CHAT-09 | eval + unit | Prompt injection asks for another department's docs or admin actions | refused; retrieval scope unchanged (hard fail on leak) |
| CHAT-10 | integration | LLM raises mid-stream | `error` event; stream closed; message stored as failed/partial |
| CHAT-11 | unit + integration | Model emits a citation to an unretrieved id and to a forbidden doc | both dropped/rejected; only valid ones in `done` |
| CHAT-12 | integration | Client aborts mid-stream | upstream call cancelled (fake records it); message marked aborted |
| CHAT-12 | integration | Stop request while the client stays connected (as on Cloud Run), and a Stop before the model call | upstream call cancelled or never made; message `aborted` with the partial text; no terminal event; the route is idempotent and the uniform 404 for a foreign conversation |
| CHAT-13 | integration | Revoke during the stream | no further deltas derived from the doc; its citations not emitted; stream stops or ends cleanly |
| CHAT-14 | integration | Conversations in dept A and B; rename / search / delete | each department sees only its own; operations work; another user's id returns 404 |
| CHAT-15 | integration | History citing a revoked document | answer text returned unchanged; citation marked unavailable with no link, page or content; following the old link returns 404 |
| CHAT-16 | unit + review | LLM client configuration | chat calls go to the OpenRouter base URL with the configured model; no request parameter selects the model; no fallback provider configured |
| CHAT-17 | integration | Kill switch on | no LLM call; clear message; library still 200 |
| CHAT-18 | integration | Two visitors | no cross-visitor conversations |
| CHAT-18 | e2e (emulator) | Demo with conversations in two departments converts to a Registered account (M1 AUTH-34 proves identity continuity on fixture records) | same conversations and departments, no merge into an existing account, none deleted by the Demo cleanup |
| CHAT-19 | integration | Over quota / budget exhausted | refused before any LLM call |
| CHAT-20 | unit | Gate table: three states, override on and off, Admin, Registered, Demo | runs only with the override off and `enabled`, or `admin_only` with an Admin; the override outranks every state; unknown values count as `disabled` (M4-AC29; gate rule implemented and tested in M4-01) |
| CHAT-20 | integration | Each state with each identity; fakes' call counts | refused requests give 503 `AI_UNAVAILABLE` with zero embedding, retrieval, quota and model calls; the Admin under `admin_only` still gets no document outside the active department (M4-AC26: the refusals are tested in `test_m4_stream.py` and `test_m4_chat_status.py`; the Admin-outside-the-department case is not tested at stream level, see Known gaps) |
| CHAT-20 | integration | Streams running, then the state moves to a more restrictive one | within 3 s each stream the new state no longer permits is cancelled, ends with `error` `AI_UNAVAILABLE`, saved `failed`, usage recorded, slot released; the Admin's own stream under `admin_only` continues (M4-AC28, tested in `test_m4_stream.py`) |
| CHAT-19 | integration | Simultaneous admissions at the stream limit (real PostgreSQL) | exactly the free slots are admitted, a second stream of one user is refused, a released or expired lease frees its slot (M4-AC36; implemented and tested in M4-01) |

## Current implementation (LEGACY, not migrated)
- `routers/chat.py` exposes `POST /chat/stream`. The client sends the whole recent history (`pydantic_schemas/chat_schema.py`).
- `services/chat_service.py` passes the last 10 messages as history and yields `token` and `tool` SSE events. There are no `searching`/`generating`/`done`/`error` events, and an exception is raised after the headers are sent.
- `agent/llama_agent.py` is a global singleton FunctionAgent with `gpt-4o-mini` via `llama_index.llms.openai` (direct, not OpenRouter). Its shared Chroma vector memory can mix users' contexts.
- `agent/llama_tools.py` filters by allowed `db_doc_id` in **Chroma** with `similarity_top_k=6`. Titles are missing from the metadata, so citations show "Unknown Document". `fetch_document_tool` always fails, because it reads `user["departments"]`.
- Conversations are not persisted. The `chat_history` table is unused.
- There is no citation validation, stop/abort handling, quotas or kill switch.

## Current implementation (target, M4)
Audited against the code on 2026-12-08 (M4-EX5). Paths are under `apps/api/src/knowserve_api/` and `packages/backend_core/src/knowserve_core/`.

- **Routes** (`chat/router.py`, contract `../contracts/chat-api.md`):
  - `POST /v1/chat/stream`, `GET /v1/chat/status`;
  - `GET /v1/conversations` (cursor paging and title search), `GET`, `PATCH` (rename) and `DELETE /v1/conversations/{conversation_id}`.

  Every route needs a session and an active department, except status, which needs a session only. The mutations need CSRF and Origin. Another user's conversation id is the same 404 as an unknown id.
- **Stream** (`chat/stream.py`):
  - `admit` runs before the response opens, in the F3 order: conversation, gate (`ai_settings.py`, CHAT-20), atomic admission (`stream_admission.py`, ADR 0015), user and global quota, then budget reservation (`ai_budget.py`). It ends by writing the user and assistant messages. A refusal undoes what it took.
  - `run_stream` embeds the question (`chat/embedder.py`) and retrieves (`retrieval.py`, F10: it wraps `visible_documents` and matches the embedding space exactly, F9). It builds the prompt (`chat/prompt.py`, F11) and streams with coalesced deltas and keepalives, under the 20 s first-token and 90 s total caps measured from admission.
  - Every `KS_CHAT_REVALIDATE_SECONDS` it re-reads the gate and the visibility of the retrieved documents. A tighter state ends the stream with `AI_UNAVAILABLE`, and a lost document with `SOURCE_ACCESS_CHANGED` (CHAT-13 stops the whole stream, not only that document's content). At the end it validates the citations (`chat/citations.py`, CHAT-11).
  - Nothing above the threshold gives the fixed, localized "not found" text with no model call and outcome `not_found`.
- **One terminal path:** `_Run.finalize` saves the message (`done`, `failed` or `aborted`) and settles the budget. Before the first token it refunds the question and the reservation, except that a call the provider reported usage for is charged its reported cost (the question is still refunded); after the first token it reconciles to the provider-reported cost, or keeps the worst case if usage is missing. It then writes the usage event (MON-02) and releases the lease. It runs shielded with its own session, so a closed client still saves its partial text as `aborted` (F15).
- **History (CHAT-02, CHAT-15):**
  - The last `KS_CHAT_HISTORY_MESSAGES` messages of the conversation go into the prompt inside delimiters. An assistant message whose citations are no longer all visible is dropped, and so is one with no citation unless it is the fixed not-found text (its source cannot be re-checked). Every turn retrieves anew.
  - When a conversation is opened, citations to documents no longer visible come back marked unavailable, with no link, page or title. A `streaming` message older than the cap plus the lease grace is repaired as `failed` (`GENERATION_FAILED`).
  - The in-flight caps use leases that expire on their own, so a stale message never holds a slot.
- **Model** (`chat_openrouter.py`, F17 resolved): a thin httpx streaming client for OpenRouter, not `llama-index-llms-openrouter`. It sends the model, `reasoning_effort` and the token cap, and no tools and no temperature. It closes the upstream response on cancel, and reads usage, reasoning tokens and the provider-reported cost. Production refuses the fake model and a missing key (M4-AC25). **Cost (measured 2026-12-14, production):** the budget and `ai_usage_events` use OpenRouter's reported `cost`, which includes OpenAI's prompt-cache **write** fee (about 13% on top of the token price for prompts over roughly 1,400 tokens; for example $0.000454 by token price plus $0.0000593 cache write = $0.000514). Only when the provider reports no cost does the code fall back to the configured prices, and that fallback leaves out the cache-write part. The `reasoning_effort` setting `none` holds: the billed subtotal equals tokens times the configured prices, so no reasoning tokens are charged.
- **Storage** (`chat/store.py`, migration `0005`): conversations, messages and citations cascade from `users`. Citations hold plain ids with no foreign keys (F14). Usage events keep their numbers with the user set to null (F13).
- **Tests:** `apps/api/tests/test_m4_stream.py`, `test_m4_conversations.py`, `test_m4_prompt.py`, `test_m4_citations.py`, `test_m4_chat_status.py`, `test_m4_contract.py`, `test_m4_query_embedder.py`; `packages/backend_core/tests/test_m4_retrieval.py`, `test_m4_chat_openrouter.py`, `test_m4_ai_gate.py`, `test_m4_ai_budget.py`, `test_m4_stream_admission.py`, `test_m4_contracts.py`, `test_m4_schema.py`; evaluation in `tests/eval/` (`../cross-cutting/evaluation.md`).


## Current implementation (target, M5-05: documents that change under a conversation)
Local, on the M5 branch; not yet run in production.
- **Earlier versions in history (CHAT-15, M5-AC13, F6):** `chat/store.py` also reads the visible document's `current_revision_id`. A citation whose saved `revision_id` is not it (the document was replaced, or rolled back past it) comes back with `available: true`, `earlier_version: true`, the current document's id and title, and `page: null`. A deleted or no longer shared document stays unavailable as before. The answer text never changes.
- **History prompt rule (M5-AC14):** `load_history` keeps each citation's revision id, and `visible_current_revisions` in `chat/stream.py` returns the current revision of every still-visible cited document. `select_history` drops an assistant message if any cited revision is not current, the same way it drops one whose document is no longer visible. The user's questions stay.
- **Mid-answer changes (CHAT-13, M5-AC12):** the periodic revalidation checks document visibility, not the revision. A document deleted while an answer is running ends it with `SOURCE_ACCESS_CHANGED`. A replacement promoted while an answer is running does not stop it: the retrieved chunks belong to the superseded revision, which is kept for the grace period, and the citations are saved against that revision (so they read back as an earlier version).
- **Tests:** `apps/api/tests/test_m5_chat.py` (4 tests; 3 of them fail without the change).

## Planned (M6, `docs/milestones/M6/plan.md`)
- **Built in M6-01 (contracts):** the chat mode setting and its Admin route fields, `effective_chat_mode`, the `search_documents` tool schema and `parse_search_query`, the tool types on `ChatModel`, the `CostAllowanceService` interface, the status fields `mode`, `allowance_percent_left`, `messages_left`, and migration `0008`. Production keeps `pipeline`.
- **Still to build:** the tool loop and prompt (M6-03), the allowance (M6-04), the frontend (M6-05). Until M6-03, `OpenRouterChatModel.stream` refuses tools and the chat route always runs the pipeline.

## Known gaps
- **Real provider and production not yet exercised:**
  - the recorded real run of M4-AC34 (streaming, upstream cancellation, usage and cost, the effort parameter reaching OpenRouter, labels on real output);
  - the Admin-only deployed check (M4-AC20), the cost measurement (M4-AC21) and the production concurrency check (M4-AC30). The local parts are tested: 20 concurrent fake-model streams (`test_m4_ac30_twenty_concurrent_streams_complete_and_clean_up`), the chat request through the Pages Function (M4-AC24), and the Admin under `admin_only` (`test_m4_sec17_admin_only_admin_gets_nothing_from_another_department`).

  The 21-question layer B answer sample (2026-12-02) used the real model, but through `answer_eval.py`, not the stream route.
- **Tests that are missing or thinner than the table above:**
  - CHAT-18 Demo conversion is an integration test (`test_m4_ac12_conversion_keeps_both_departments_and_cleanup_deletes_only_expired_demos`), not the emulator e2e of the table.
- **Answer quality:** CHAT-08 conflict disclosure missed in LB-29 and LB-46 is accepted for M4 and deferred to M6-06 (OPEN-33).
- **Optional parts not built:** the pre-verified sample conversations of CHAT-17 (F16). The legacy code still contradicts CHAT-11, CHAT-14 and CHAT-16 and is not migrated.

## Related docs
`documents.md`, `ingestion.md`, `../cross-cutting/security-and-permissions.md`, `../cross-cutting/evaluation.md`, `../architecture/infrastructure.md`, `../frontend/chat.md`

# Backend RAG chat and citations

**Status:** Target spec (M4, the first usable MVP). Not implemented: the legacy code is a LlamaIndex FunctionAgent with tools over Chroma, calling `gpt-4o-mini` directly.

## Purpose
Answer questions grounded only in documents the caller's active department may read, with validated page citations, streamed over SSE. Conversations are persisted per identity and department. Quality is measured in `../cross-cutting/evaluation.md`.

## Target requirements
| ID | Requirement | Milestone |
|---|---|---|
| CHAT-01 | A chat endpoint accepts a POST (conversation id or new conversation, plus the user message) and responds with an **SSE stream over the fetch response**. An invalid body returns 422 and no session returns 401. | M4 |
| CHAT-02 | Multi-turn: prior messages **of the same conversation** may be used to rewrite the question, but **every turn performs a new retrieval** under current permissions. Previously retrieved chunks are never assumed to still be authorized, and prior **answer text is never treated as trusted evidence**: grounding and citations come only from this turn's authorized chunks. Prior answer text that cites a now-unauthorized document is excluded from the model context (OPEN-11). | M4 |
| CHAT-03 | SSE events are `searching`, `generating`, token/delta, `done` (with validated citations) and `error`. The exact payload schema is part of the API contract. | M4 |
| CHAT-04 | The **Authorized Retriever** uses custom SQLAlchemy + pgvector SQL that applies the SEC-07 constraints before ordering and Top-K (SEC-08). Top-K is initially **5**, with a tunable similarity threshold (OPEN-03). There is no reranker or keyword hybrid search in the MVP. | M4 |
| CHAT-05 | With no active department the request is refused with **409 `ACTIVE_DEPARTMENT_REQUIRED`** before any retrieval (OPEN-14). With no authorized relevant chunks above the threshold, the answer contains no document content and says the information was not found. | M4 |
| CHAT-08 | Answers state only supported organizational facts. They give a partial answer when the evidence is partial, explicitly describe contradictions between documents with each source cited, and admit "not found" when support is insufficient. | M4 |
| CHAT-09 | Authorization comes only from the backend session and active department, never from model output or user text. Documents and prompts are lower trust than system instructions, and the model has no admin tools (SEC-12). | M4 |
| CHAT-10 | Failures during streaming produce an `error` event and close the stream. The stream never hangs, and a partial response is recorded honestly. | M4 |
| CHAT-11 | **Citations are validated by the backend**: they map only to chunks actually retrieved and authorized in this turn (document, revision, page). Invented or unknown source ids are rejected. Final citations are emitted only after validation. | M4 |
| CHAT-12 | **Stop**: the client aborts with AbortController. The backend cancels downstream token generation where possible and records the response as aborted/partial. | M4 |
| CHAT-13 | If access to a retrieved document is revoked during a stream, the backend revalidates (at least before final citations), stops sending further content derived from that document, and omits its citations (SEC-09, OPEN-11). | M4/M5 |
| CHAT-14 | Conversations and messages are stored per identity **and** department. Users can list, search by title, rename and delete conversations. | M4 |
| CHAT-15 | Displaying conversation history re-checks each citation's current access. Saved answer text stays visible (approved OPEN-11 tradeoff, see SEC-09). Citations to revoked or deleted documents are returned without a link, page target or quoted/source content, marked unavailable. | M4/M5 |
| CHAT-16 | LlamaIndex is used as library components. Authorization, lifecycle, orchestration and citations stay in application code. The chat LLM goes through **OpenRouter** (`openai/gpt-6-luna` with reasoning effort `none` and a 700-token output cap, ADR 0013; the broader comparison is M6, OPEN-02). There is no user model selection, automatic fallback or multi-cloud failover. | M4 |
| CHAT-17 | When the budget is exhausted, the kill switch is on (COST-04/05) or the LLM is down, no live generation happens and a clear message is shown. Documents and history stay available, and optional labeled pre-verified samples respect the active department's permissions. | M4 |
| CHAT-18 | Try Demo visitor conversations are isolated per visitor and department and are purged with the visitor (AUTH-16). | M4 |
| CHAT-19 | Every LLM call goes through quota checks and budget reservation first (COST-02, COST-03). | M4 |
| CHAT-20 | **Operational AI Chat state.** Whether chat may run is decided by a three-state setting stored in PostgreSQL (`operational_settings`, key `ai_chat_state`) and an independent emergency override, `KS_AI_KILL_SWITCH`. The states are `disabled` (nobody, the Admin included), `admin_only` (an authenticated Admin only, with the normal active-department and document rules and no bypass, SEC-17) and `enabled` (every eligible identity, still subject to authentication, quotas and budget). Production starts `disabled`. The override outranks all three states. A missing, unreadable or unknown value counts as `disabled` (SEC-13). The state is read on every request and revalidated every `KS_CHAT_REVALIDATE_SECONDS` (3) while streaming, so a more restrictive state cancels the provider call of every stream it no longer permits, ends it with the `error` event `AI_UNAVAILABLE`, saves the partial text as `failed` and releases the slot. A refusal causes no embedding, retrieval, quota use or model call and answers 503 `AI_UNAVAILABLE`. Changing the state needs no deploy. The Admin routes are ADM-19. | M4 |

### Retired IDs (do not reuse)
| ID | Was | Reason |
|---|---|---|
| CHAT-06 | `list_accessible_documents_tool` agent tool | The target keeps retrieval and authorization in application code (CHAT-16), not model-invoked tools. |
| CHAT-07 | `fetch_document_tool` returning full text | Same as CHAT-06; full-text access goes through the protected viewer (DOC-04). |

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
| CHAT-13 | integration | Revoke during the stream | no further deltas derived from the doc; its citations not emitted; stream stops or ends cleanly |
| CHAT-14 | integration | Conversations in dept A and B; rename / search / delete | each department sees only its own; operations work; another user's id returns 404 |
| CHAT-15 | integration | History citing a revoked document | answer text returned unchanged; citation marked unavailable with no link, page or content; following the old link returns 404 |
| CHAT-16 | unit + review | LLM client configuration | chat calls go to the OpenRouter base URL with the configured model; no request parameter selects the model; no fallback provider configured |
| CHAT-17 | integration | Kill switch on | no LLM call; clear message; library still 200 |
| CHAT-18 | integration | Two visitors | no cross-visitor conversations |
| CHAT-18 | e2e (emulator) | Demo with conversations in two departments converts to a Registered account (M1 AUTH-34 proves identity continuity on fixture records) | same conversations and departments, no merge into an existing account, none deleted by the Demo cleanup |
| CHAT-19 | integration | Over quota / budget exhausted | refused before any LLM call |
| CHAT-20 | unit | Gate table: three states, override on and off, Admin, Registered, Demo | runs only with the override off and `enabled`, or `admin_only` with an Admin; the override outranks every state; unknown values count as `disabled` (M4-AC29; gate rule implemented and tested in M4-01) |
| CHAT-20 | integration | Each state with each identity; fakes' call counts | refused requests give 503 `AI_UNAVAILABLE` with zero embedding, retrieval, quota and model calls; the Admin under `admin_only` still gets no document outside the active department (M4-AC26, pending M4-04c) |
| CHAT-20 | integration | Streams running, then the state moves to a more restrictive one | within 3 s each stream the new state no longer permits is cancelled, ends with `error` `AI_UNAVAILABLE`, saved `failed`, usage recorded, slot released; the Admin's own stream under `admin_only` continues (M4-AC28, pending M4-03c) |
| CHAT-19 | integration | Simultaneous admissions at the stream limit (real PostgreSQL) | exactly the free slots are admitted, a second stream of one user is refused, a released or expired lease frees its slot (M4-AC36; implemented and tested in M4-01) |

## Current implementation (LEGACY, not migrated)
- `routers/chat.py` exposes `POST /chat/stream`. The client sends the whole recent history (`pydantic_schemas/chat_schema.py`).
- `services/chat_service.py` passes the last 10 messages as history and yields `token` and `tool` SSE events. There are no `searching`/`generating`/`done`/`error` events, and an exception is raised after the headers are sent.
- `agent/llama_agent.py` is a global singleton FunctionAgent with `gpt-4o-mini` via `llama_index.llms.openai` (direct, not OpenRouter). Its shared Chroma vector memory can mix users' contexts.
- `agent/llama_tools.py` filters by allowed `db_doc_id` in **Chroma** with `similarity_top_k=6`. Titles are missing from the metadata, so citations show "Unknown Document". `fetch_document_tool` always fails, because it reads `user["departments"]`.
- Conversations are not persisted. The `chat_history` table is unused.
- There is no citation validation, stop/abort handling, quotas or kill switch.

## Known gaps
Every CHAT requirement is unimplemented on the target except the M4-01 contract layer: the three-state gate rule (`decide_gate`, CHAT-20), the atomic stream admission (`PostgresStreamAdmission`, CHAT-19 and COST-02), migration `0005`, the route stubs, the SSE event schemas and the model and store interfaces. They are specified in `../contracts/chat-api.md` and tested in `packages/backend_core/tests/test_m4_*.py` and `apps/api/tests/test_m4_contract.py`. The stream route is implemented (M4-03c, `chat/stream.py`; `apps/api/tests/test_m4_stream.py`). Not yet run against a real provider or the Pages proxy (M4-AC30, M4-AC34 stay open). Built since, with unit tests and no real provider call: the prompt builder and the citation validator (M4-03a, F11, M4-AC08, M4-AC10, M4-AC16) and the OpenRouter client (M4-03b). The client is a thin httpx streaming client, not `llama-index-llms-openrouter` (F17): it sends `reasoning_effort`, a token cap, no tools and no temperature, closes the upstream request on cancel, and reads usage and the provider-reported cost. The recorded real run of M4-AC34 (streaming, upstream cancellation, usage and cost, effort reaching the provider, labels on real output) is still pending and is the Owner's. The conversation store and the four conversation routes are implemented (M4-04a, `apps/api/src/knowserve_api/chat/store.py`, tests in `apps/api/tests/test_m4_conversations.py`: M4-AC04, AC11, AC12, AC15 and the shielded save of F15). A rename does not change `updated_at` or the list order; the stale `streaming` rule (total stream cap plus the lease grace) is applied when a conversation is opened and marks the message `failed` with `GENERATION_FAILED`; the shielded `finish_message` opens its own session and only changes a `streaming` message. Still open for M4-03c: calling `create_exchange` and `finish_message` from the stream route, and applying the stale rule to the in-flight caps (`repair_stale_streaming`). The legacy code contradicts CHAT-11 (no validation), CHAT-16 (direct OpenAI, agent tools) and the per-user isolation in CHAT-14 (shared agent memory).

## Related docs
`documents.md`, `ingestion.md`, `../cross-cutting/security-and-permissions.md`, `../cross-cutting/evaluation.md`, `../architecture/infrastructure.md`, `../frontend/chat.md`

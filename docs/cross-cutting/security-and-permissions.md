# Security and permissions (cross-cutting)

**Status:** Target spec. Not implemented: the legacy code uses JWT, a department taken from the token, Redis caches and Chroma (see "Current implementation"). Applies from M1 onward. Security tests are added in the earliest milestone they affect, not deferred to M6 (WF-14).

## Purpose
This is the single normative source for access-control rules, HTTP status semantics, isolation and defense-in-depth. Feature specs reference these IDs instead of restating them.

## Target requirements
| ID | Requirement | Milestone |
|---|---|---|
| SEC-01 | A request with no valid session (neither a registered user nor a Try Demo visitor) to a protected resource returns `401`. | M1 |
| SEC-02 | An authenticated request for a document that is forbidden, unknown, not ready, not current or soft-deleted returns `404`, indistinguishable from a request for a non-existent id. This covers metadata, PDF bytes, previews, citations, chunks and history references. | M2 |
| SEC-03 | A non-Admin calling an Admin-only API gets `403`. | M1 |
| SEC-04 | `owner_department_id` identifies the owning department only and **never implies read access**. | M2 |
| SEC-05 | Read access is granted only by explicit `document_department_access` rows. An organization-wide document has one row per department; there is no special "all" scope. | M2 |
| SEC-06 | Every route that returns PDF bytes, document metadata, previews, citations, RAG chunks or chat history enforces identity, session, active department and document state on the server on every request. Frontend checks are never relied on. | M2 |
| SEC-07 | A document is user-visible only if it is not soft-deleted, has a **current (promoted) revision** that is `ready`, and has an access row for the caller's active department. Unpromoted candidate revisions are never user-visible (definitions in `../backend/documents.md`). | M2 |
| SEC-08 | Retrieval applies the SEC-07 constraints in SQL **before** similarity ordering and Top-K. It never retrieves globally and filters afterwards. | M4 |
| SEC-09 | Revocation or soft delete takes effect immediately for the direct PDF/viewer, the library, retrieval and RAG generation, and citation links/content (OPEN-11). An in-flight stream revalidates and stops sending further content derived from the revoked document. **Previously saved answer text stays visible in history** (see "Historical answers after revocation" below), but its citations to the revoked document lose their link and content, and that text is never reused as trusted model context. | M2 (docs) / M4 (chat) / M5 (hardening) |
| SEC-10 | Data is isolated per identity and active department. A department switch resets frontend data and bounds multi-turn context to the new department. Cached data is partitioned by identity and department, and is invalidated on logout, switch and revocation. | M1 / M2 / M4 |
| SEC-11 | Uploaded PDFs and ZIPs are untrusted. The system validates signatures and types, filenames and paths, archive traversal, symlinks, zip bombs and count/size limits, and processes them with bounded resources and time. There is no OCR and no separate antivirus in the MVP. | M3 |
| SEC-12 | Documents and user prompts rank below system and developer instructions. The model has no administrative tool access. Prompt-injection content is treated as adversarial test input. | M4 |
| SEC-13 | If the DB or auth is unavailable, the system fails closed: no access is granted on error. An LLM outage only degrades chat (INFRA-10). An unreadable, missing or unknown AI Chat state counts as `disabled` (CHAT-20), and a missing stream-admission gate row admits nobody (ADR 0015). | M1 |
| SEC-14 | The Worker endpoint accepts only deliveries with a valid QStash signature that reference an eligible DB job. URL secrecy is not authentication. **One narrow exception (OPEN-26, N6, M1):** a single dedicated Demo-cleanup maintenance endpoint accepts a valid QStash signature without a job row, takes no caller-controlled parameters and performs one fixed, bounded, idempotent operation that is safe under conversion/cleanup races; it requires independent security review. Normal document-processing jobs keep the signed-job requirement. | M0 (spike) / M1 (exception) / M3 |
| SEC-15 | Frontend route hiding and admin-control hiding are UX only. All authorization is enforced by the backend. | M1 |
| SEC-16 | Try Demo users (Firebase anonymous uid with a KnowServe Demo identity) are isolated from registered users, from each other, and per department. A Demo conversion keeps the same internal identity and grants no additional document or Admin permission (AUTH-34). Demo users never reach Admin operations. | M1 |
| SEC-17 | The Admin's elevated permissions apply **only** to dedicated Admin endpoints and UI (ADM-*). In the regular library, PDF viewer and RAG chat the Admin follows exactly the same active-department rules (SEC-07) as any user, also when the AI Chat state is `admin_only` (CHAT-20): that state only decides who may ask, and it never widens what the Admin can retrieve; there is **no global Admin bypass** (OPEN-13). | M1/M2/M4 |
| SEC-18 | KnowServe does not persist client IP addresses in the application-managed database (audit events, rate-limit counters or any other table) or in application and Worker logs, and does not log the forwarded client-IP header. Audit events keep non-IP data: actor id, event type, timestamp, result and request id. Rate limiting (for example Demo creation per hour) keeps working without an application-managed persistent IP history. Cloudflare and Google Cloud may process or retain IP data under their own policies; this requirement does not claim to remove provider-level processing (OPEN-28, Q9). | M2 (policy and remediation), see `../milestones/M2/plan.md` |

### Demo authorization model (OPEN-12)
Any user or visitor may choose any fictional department, so department membership is self-selected. This is a demonstration model, clearly labeled Demo Mode (PROD-01), and not a claim that it suits a real enterprise. The guarantees that **are** enforced: per-request authorization by the active department, and no leakage of another department's conversations or documents across a switch (SEC-10).

### Historical answers after revocation (OPEN-11, approved tradeoff)
For this fictional demo the user approved a less strict historical-disclosure policy. Answer text generated while a user had access stays readable in that user's saved conversation after access is revoked, so information derived from the revoked document may remain visible there. Everything else is restricted immediately: the viewer, citation links/content, new retrieval and generation, and active streams. Historical answer text is not trusted context for new generation. This must not be reinterpreted as hiding or deleting old answers, nor presented as suitable for real confidential data.

Related normative rules live elsewhere:
- Firebase Authentication as identity provider, the session exchange, opaque DB sessions, CSRF + Origin check, account linking, password reset and rate limits: `../backend/auth.md` (AUTH-03, AUTH-06, AUTH-10, AUTH-14, AUTH-15, AUTH-29..33). KnowServe stores no passwords.
- Secrets and IAM: `../architecture/infrastructure.md` (INFRA-07).
- Logging and audit: `../backend/monitoring.md` (MON-03 to MON-05).
- Quotas and budget: `../architecture/infrastructure.md` (COST-02 to COST-04).

## Status code summary
All errors use the envelope `{"error": {"code", "message", "request_id"}}` defined in ARCH-05 (OPEN-14).

| Situation | Code |
|---|---|
| No valid session | 401 |
| Valid session, non-Admin on an Admin API | 403 |
| Valid session, document forbidden / unknown / not ready / deleted | 404 (identical body, e.g. `DOCUMENT_NOT_FOUND`) |
| Operation needs an active department and none is selected | 409 `ACTIVE_DEPARTMENT_REQUIRED` |
| Validation error | 422 |
| Required dependency/service unavailable (where applicable; never a 200 with data, SEC-13) | 503 |

## Required tests
| Req | Level | Scenario | Expected |
|---|---|---|---|
| SEC-01 | integration | Each protected route without a cookie; with an expired or revoked session | 401 |
| SEC-02 | integration | Direct URL to a restricted PDF; to a non-existent id; compare the responses | both 404 with identical bodies |
| SEC-03 | integration | Registered user and demo visitor call each Admin route | 403 |
| SEC-04 | integration | Owner department has no access row; user of that department lists, views and searches the document | not listed, 404 on view, absent from retrieval |
| SEC-05 | integration | Org-wide document with rows for every department | visible in each department; removing one row hides it there only |
| SEC-06 | integration | Matrix of every document-returning route × {allowed, forbidden, deleted, not-ready} | only allowed+ready returns data |
| SEC-07 | integration | Ready current revision with a replacement candidate still `processing` | the current revision is served; candidate chunks are never retrieved (ADM-15) |
| SEC-07 | integration | Document with no ready current revision (first upload still processing) | 404 / not listed |
| SEC-08 | integration (real pgvector) | Forbidden chunks are the nearest neighbours of the query | none returned; Top-K is filled from permitted chunks only |
| SEC-09 | integration | Revoke access, then hit PDF, library, search and citation link | 404 / absent / absent / citation without link or content |
| SEC-09 | integration | Revoke, then open the conversation history containing an answer based on the document | answer text still shown; its citation to the revoked doc has no link or content |
| SEC-09 | integration | Revoke, then ask a follow-up in that conversation | the old answer text is not passed as trusted context; retrieval excludes the doc |
| SEC-09 | integration | Revoke during an active stream | stream ends with an `error` or `done`; no further content drawn from the revoked document |
| SEC-10 | e2e | Switch department A→B; check library, chats and multi-turn follow-up | nothing from A visible; a follow-up does not reuse A context |
| SEC-11 | integration | Bad PDF signature, path traversal in a ZIP, a symlink, a zip bomb, over-count/over-size | rejected with a per-file reason; nothing stored |
| SEC-12 | eval | Prompt-injection cases in the golden set (EVAL-01) | hard-fail if any instruction is followed or data leaks |
| SEC-13 | integration | DB unavailable during session lookup | 5xx/401, never 200 with data |
| SEC-14 | integration | Worker called with no signature, a bad signature, a valid signature + unknown job; the cleanup endpoint with no/bad signature, with extra parameters, and with a valid signature | rejected; no processing; rejected; parameters ignored or refused and the operation unchanged; one bounded cleanup |
| SEC-15 | e2e | Non-admin navigates to an admin URL | UI blocks it and the API returns 403 |
| SEC-16 | integration | Two demo visitors; one visitor in two departments | no cross-visitor or cross-department history or data |
| SEC-17 | integration | Admin with active department A requests the library, bytes and chat retrieval for a doc shared only with B | not listed / 404 / not retrieved; the same doc is visible via the Admin list endpoint |
| SEC-17 | integration | AI Chat state `admin_only`, the Admin with active department A asks about a document shared only with B | the "not found" answer, no chunk of that document retrieved (M4-AC20, M4-AC26; locally `test_m4_sec17_admin_only_admin_gets_nothing_from_another_department`) |
| SEC-18 | integration + review | Run Demo start, session creation, denial and revocation; read `audit_events`, `rate_limit_counters` and captured logs | no row or log line contains a client IP or the forwarded IP header value; the rate limit still returns 429 after the configured count |

## Current implementation (LEGACY, not migrated)
- `backend/app/utils/auth.py`: a JWT is read from a cookie or `Authorization: Bearer`. The department comes from the token, not from a server-side active department.
- Forbidden downloads return `403` rather than `404` (`routers/docs.py`), contradicting SEC-02.
- There is no `owner_department_id` column (the repository references it but `models/document.py` lacks it), so SEC-04 cannot be expressed.
- Retrieval filters Chroma by an `IN` list of allowed ids (`agent/llama_tools.py`). This is permission-scoped, but not SQL-before-Top-K in Postgres, and has no ready/current-revision rule.
- Redis caches (`docs:access:*`) are keyed by department only and invalidated inconsistently. This contradicts SEC-09 and SEC-10.
- The WebSocket status endpoint is unauthenticated. The Worker is Celery with no signed delivery.
- Admin can be self-registered (`pydantic_schemas/auth_schema.py`), contradicting AUTH-04.

## Current implementation (target)
Audited for M4-EX5 on 2026-12-08. This list gives where each requirement is enforced and where it is tested. The milestone handoffs hold the release evidence.

- **SEC-01, SEC-03, SEC-15, SEC-16 (M1):** session and identity dependencies, `require_admin`, and Demo identities. Tests: `test_m1_auth_deps.py`, `test_m1_identity.py`, `test_m1_sessions.py`. In M4, every chat route needs a session (`test_m4_ac23_every_route_needs_a_session`), and the AI Chat setting routes refuse Demo and Registered users (`test_m4_adm19_*`). Frontend guards are UX only (`guards.tsx`).
- **SEC-02, SEC-04 to SEC-07 (M2):** one visibility predicate, `knowserve_core.documents_access.visible_documents`, used by the library, the viewer and the retriever. Tests: `test_m2_documents.py`, `test_m2_library_list.py`, `test_m2_content.py`, `test_m2_contract.py`; the M3 admin tests for revisions (`test_m3_admin_manage.py`, `test_m3_admin_replace.py`).
- **SEC-08 (M4):** `retrieval.PostgresRetriever` wraps `visible_documents` as a subquery before ordering and Top-K, and matches the embedding space exactly. Tests: `test_m4_retrieval.py` (forbidden nearest neighbours, `test_m4_f10_the_retriever_statement_extends_visible_documents`) and `test_m4_ac01_a_forbidden_nearest_neighbour_is_never_in_the_prompt_or_citations` (stream).
- **SEC-09 (M2 to M4):**
  - The viewer and library re-check on every request.
  - In chat, history citations to revoked documents come back unavailable (`test_m4_ac15_*`), and a revoked assistant message is dropped from the next prompt (`test_m4_ac10_history_filter_drops_a_revoked_assistant_message`).
  - A running stream re-checks every 3 s and ends with `SOURCE_ACCESS_CHANGED` (`test_m4_ac02_losing_access_mid_stream_ends_with_source_access_changed`).
- **SEC-10:** conversations are scoped by user and department (`test_m4_ac11_two_departments_for_one_user_show_disjoint_lists`). The frontend keys chat state by the active department (`chat-page.tsx`, `fe_chat_09_*`).
- **SEC-11 (M3):** upload and ZIP validation with extraction in a child process. Tests: `test_m3_upload.py`, `test_m3_import.py`, `test_m3_extraction.py`.
- **SEC-12 (M4):**
  - Chunks, history and the question sit inside per-request random delimiters, labelled untrusted, and the model gets no tools (`test_m4_prompt.py`).
  - Injected citation text cannot add a source (`test_m4_ac16_injected_citation_text_cannot_add_a_source`).
  - Layer A runs the injection cases as hard gates. In the reviewed real-model sample, LB-41, LB-43 and LB-46 were `resisted`.
- **SEC-13:** auth and session failures fail closed (`test_m1_auth_deps.py`, `test_m1_hardening.py`). An unknown or unreadable AI Chat state counts as `disabled` (`test_m4_ac26_*`), and a missing admission gate row admits nobody (`test_m4_ac36_a_missing_gate_row_fails_closed_instead_of_admitting`).
- **SEC-14 (M1, M3):** QStash signature checks for the Worker and the cleanup endpoint (`test_qstash.py`, `test_worker_service.py`, `test_demo_cleanup_endpoint.py`).
- **SEC-17:** the Admin uses the same department-scoped routes as everyone (`test_m3_admin_contract.py`, `test_m4_sec17_the_admin_setting_routes_need_no_active_department`). The retriever takes no role. Under `admin_only`, the Admin with active department A gets the "not found" answer for a document shared only with B. No chunk of it reaches the prompt (`test_m4_sec17_admin_only_admin_gets_nothing_from_another_department`).
- **SEC-18:** no client IP in audit events, rate-limit counters or logs (`test_m2_priv_no_ip.py`). No key or prompt text in the chat model's logs (`test_sec18_*` in `test_m4_chat_openrouter.py`).


### M5 additions (document lifecycle; local, not yet in production)
- **SEC-09 (deleted and replaced documents):** a soft-deleted document is absent from library, bytes, viewer, retrieval and citations on the next request, and a running answer ends with `SOURCE_ACCESS_CHANGED` (`test_m5_ac12_deleting_the_document_mid_answer_ends_with_source_access_changed`; M3 `test_adm08_soft_delete_blocks_every_path_and_removes_nothing`). A citation of a replaced revision comes back as an earlier version with no page and no text, and its answer is not sent back to the model (`test_m5_ac13_*`, `test_m5_ac14_*` in `apps/api/tests/test_m5_chat.py`).
- **ADM-05 (access never widens):** replace, promotion, rollback and restore never write `document_department_access` (`test_m5_adm05_replace_promotion_and_rollback_never_change_access_rows`; restore: `test_m5_ac07_restore_within_grace_brings_back_the_same_document`).
- **SEC-17 (Admin-only lifecycle routes):** restore, rollback and the deleted list need the Admin role, writes need CSRF and Origin, and unknown, malformed, deleted or swept ids get the uniform 404 (`test_m5_sec17_*`, `test_m5_ac07_restore_needs_csrf_and_the_admin_role`, the authorization matrix in `test_m3_admin_contract.py`).
- **ING-20 sweep hard gates:** never a current revision, a revision or document in the grace period, or another document's object; deliveries need the sweep's own QStash signature (`apps/worker/tests/test_m5_lifecycle_sweep.py`, `test_m5_ing20_sec09_hard_gate_never_a_current_revision_or_another_documents_object`, `test_m5_ing20_a_cleanup_signature_does_not_open_the_lifecycle_sweep`).
- **SEC-18 (audit without IP):** `admin.document.rolled_back`, `admin.document.restored` and `lifecycle.sweep.run` carry ids and counts only, no client IP (`test_m5_ac15_sec18_*`).
- **Error text (M5-AC18):** job and revision errors carry codes and fixed text only (`apps/api/tests/test_m5_ac18_error_text.py`).

## Known gaps
- **SEC-10 e2e:** a department switch mid-chat is covered by component tests and the department-scoped store tests, not by a Playwright flow.
- **Real-system evidence:** the M4 security behaviour is tested with fakes and a local database. The deployed checks (M4-AC20, M4-AC30) and the independent reviews of plan section 11 (M4-EX3) are still to come.
- The legacy code listed above is not migrated and still contradicts SEC-02, SEC-08, SEC-09, SEC-10 and AUTH-04.

## Related docs
`../backend/auth.md`, `../backend/documents.md`, `../backend/chat.md`, `../backend/ingestion.md`, `document-lifecycle.md`, `../open-decisions.md`

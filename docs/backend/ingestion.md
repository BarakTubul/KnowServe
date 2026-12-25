# Backend ingestion pipeline

**Status:** Target spec. M0 proves only the signed Worker, one idempotency path and manual-retry recovery feasibility (no scheduled recovery in M0). Full ingestion is M3 and lifecycle hardening is M5. Not implemented: the legacy pipeline is gdown → Celery → Chroma → Redis pub/sub → WebSocket.

## Purpose
Turn an uploaded revision into page-aware, embedded chunks in pgvector and publish it atomically. Delivery is at-least-once through a transactional outbox and QStash, and the DB holds the status.

## Flow
1. The API transaction writes the document, revision, job and **outbox** row together (ING-12).
2. After commit, the API publishes immediately to **QStash**, awaited inside the request with a bounded timeout (never unawaited background work). An outbox row left `pending` (publish failed, or the API crashed after commit) is recovered by an **admin-initiated manual retry** (ING-13, ADM-16). A scheduled dispatcher is optional and disabled by default.
3. QStash calls the **Worker** Cloud Run HTTPS service with `{schema_version, job_id}`. The job is linked to its revision by `document_revisions.job_id`, so the handler finds the revision from the job id. The Worker verifies the signature and job eligibility (ING-14) and atomically claims the job with a lease (ING-15).
4. `ProcessDocument(job_id)` runs these stages: secure read from R2 → PyMuPDF4LLM per-page extraction → SentenceSplitter chunks bounded by page → OpenAI embeddings → pgvector write → atomic publish (ING-17).
5. The DB status moves `queued` → `processing` (with a phase) → `ready` or `failed`, and an admin SSE stream reports it (ING-05, ING-07).

## Target requirements
| ID | Requirement | Milestone |
|---|---|---|
| ING-02 | Extraction uses PyMuPDF4LLM per page. Chunking uses LlamaIndex SentenceSplitter, initially **512 tokens with 64 overlap** (tunable, OPEN-03). Chunks **never span pages** in the MVP. Each chunk stores the document id, revision id and page number. | M3 |
| ING-05 | The DB is the source of truth for status: `queued`, `processing` plus an explicit phase, `ready` or `failed`, with a failure reason. | M3 |
| ING-07 | Admin status updates are delivered over **SSE**, derived from DB state. Meaningful stages are shown, with no invented progress percentages. | M3 |
| ING-09 | Every job reaches `ready` or `failed` (with a human-readable reason), never stays stuck in `queued`/`processing`. This covers download/read errors, invalid or unreadable PDFs, and PDFs with no extractable text (ING-23). The failure is recorded as a stable reason code plus a message. | M3 |
| ING-10 | Retries and duplicate deliveries never publish a partial index or create duplicate final chunks for a revision. | M0 (minimal) / M3 |
| ING-11 | The status SSE stream is Admin-only (SEC-03) and scoped to the requested document. | M3 |
| ING-12 | **Transactional outbox**: the document, revision, job and outbox rows are committed in a single PostgreSQL transaction. | M0 (feasibility) / M3 |
| ING-13 | **Immediate publish + admin manual retry; scheduled recovery optional/deferred.** After commit the API publishes to QStash immediately, awaited in the request with a bounded timeout. A row left `pending` is made discoverable (`publish_pending`, `unpublished_stuck`, `publish_failed`) and is republished by an admin manual retry that atomically claims the outbox row and publishes through the shared outbox code. QStash's own delivery retries are preserved. A periodic Recovery Dispatcher (Cloud Scheduler) is OPTIONAL and DISABLED by default (`KS_ENABLE_RECOVERY_DISPATCHER=false`, STACK-23); if enabled it uses the same DB claims and leases. No unawaited fire-and-forget delivery is relied on. | M0 (feasibility) / M3 |
| ING-14 | The Worker verifies the QStash signature, then checks that the job exists and is eligible, before doing any work (SEC-14). | M0 |
| ING-15 | Delivery is **at-least-once**. An atomic DB claim, leases, idempotent writes and fencing make duplicates safe. Docs and code must not claim exactly-once. | M0 (minimal) / M3 |
| ING-16 | Retries are bounded. Processing is limited to **4 total attempts** (`KS_JOB_MAX_ATTEMPTS=4`); the Worker releases the job to `queued` with `last_error` and returns HTTP 500 so QStash retries, and when `jobs.attempts` reaches the cap it marks the job `failed` and returns a non-2xx (it never acknowledges a failure with 200 while an automatic retry is pending; later redeliveries of a `failed` job get `200 {"result":"failed"}` to stop QStash). Reconciliation with QStash's real retry count/backoff is UNVERIFIED until a live test. Once `failed` (or stuck) the job can be retried manually (ADM-16). | M0 (mechanism) / M3 |
| ING-17 | A single `ProcessDocument(job_id)` orchestrates the stages (secure R2 read, extraction, chunking, embedding, vector write, atomic publish). It is split into more jobs only for demonstrated necessity. | M3 |
| ING-18 | Embeddings use OpenAI `text-embedding-3-small` directly. The embedding model/version and the index identity are recorded per revision. Changing the model requires rebuilding and revalidating the index, and vector spaces are never mixed. | M3 |
| ING-19 | After a Worker crash, an expired lease lets the job be reclaimed and retried from the start with idempotent writes; there are no stage checkpoints in M3 (OPEN-31 D9). The claim checks the attempt cap, so a crash loop ends `failed` with `PROCESSING_CRASHED`. | M3 |
| ING-20 | Durable asynchronous cleanup eventually removes objects, chunks and vectors of soft-deleted documents and orphaned revisions. M5: a nightly signed sweep, `POST /internal/maintenance/lifecycle-sweep`, bounded and idempotent (`../contracts/jobs-outbox.md`). | M5 |
| ING-21 | The job envelope is minimal and versioned: `{schema_version, job_id}`. All other data is read from the DB. | M0 |
| ING-22 | Worker processing is independent of the HTTP request lifecycle, so it can move to Cloud Run Jobs if limits require it. The Cloud Run request timeout vs job size is measured in the M0 spike (INFRA-03). | M0/M3 |
| ING-23 | **No extractable text** (OPEN-17): if PyMuPDF4LLM yields no usable text, the revision ends `failed` with reason `NO_EXTRACTABLE_TEXT`, since retrying cannot help. The document and its stored file are **retained** for Admin inspection (ADM-02), and are never published to the library, the regular viewer or retrieval (SEC-07). The Admin may replace the file from M3 (ADM-18) or retry (ADM-16). There is no OCR in the MVP and no `view_only` status. | M3 |

### Failure classes and derived states (M0, no schema change)
Derived from existing columns; no migration. Thresholds: `KS_PUBLISH_GRACE_SECONDS` (default 120), `KS_STUCK_AFTER_SECONDS` (default 2400, above QStash's longest default retry gap of about 30 min).
- **A. Publish failure** (never reached QStash; outbox row `pending`): `publishing` (live lease), `publish_pending` (no error, younger than the grace), `unpublished_stuck` (no error, older than the grace, lease free or expired, e.g. API crashed after commit), `publish_failed` (has `last_error`, lease free). Manual retry = republish: atomically claim the outbox row (ignoring backoff) and publish through the shared outbox code.
- **B. Processing failure** (delivered, handler failed): `failed` (terminal), `queued_stuck` (job `queued`, outbox published, older than the stuck threshold: message lost or QStash retries exhausted), `processing_stuck` (job `processing` with an expired lease). Manual retry = requeue: in one transaction set the job `queued`, `attempts` 0, clear lease and `claimed_by`, set the outbox row back to `pending` with `attempts` 0, then publish. Rejected with 409 for a `done` job or one with an active processing lease.
- Other states: `queued` (published, within threshold), `processing`, `done`.
- **Concurrency:** the outbox claim returns its attempt number; marking `published`/`failed` requires `attempts = claimed attempt AND lease still live` and checks the row count, so an expired claim holder never overwrites a newer claim. Of two concurrent retries one wins and the other gets 409.
- The batch dispatcher `POST /internal/outbox/dispatch` is not mounted unless `KS_ENABLE_RECOVERY_DISPATCHER=true` (404 otherwise); it is the only user of multi-row `dispatch_pending`.

### Retired IDs (do not reuse)
| ID | Was | Reason |
|---|---|---|
| ING-01 | Download the PDF from Google Drive with gdown | Drive/gdown removed; the source is an R2 object (ADM-03). |
| ING-03 | Publish `ingestion_complete` on Redis | Redis pub/sub is not the status truth (STACK-X); replaced by ING-05. |
| ING-04 | Publish `ingestion_failed` on Redis | Same as ING-03; replaced by ING-05 and ING-09. |
| ING-06 | Listener invalidates Redis caches | No Redis; SEC-10 and DOC-10. |
| ING-08 | WebSocket `/ws/documents/{id}` with buffering | WebSocket is not in the target; replaced by ING-07 (SSE). |

## Required tests
| Req | Level | Scenario | Expected |
|---|---|---|---|
| ING-02 | unit | Two-page PDF fixture | no chunk spans pages; metadata has doc, revision and page |
| ING-05 | integration | Run a job through success and failure (providers faked) | DB status transitions and the reason are recorded |
| ING-07 | integration | Subscribe to SSE during a job | stage events match the DB phases; terminal event; no percentages |
| ING-09 | integration | Corrupt PDF, text-less PDF, embedding provider error | `failed` + reason; never left `processing` |
| ING-10 | integration | The same job delivered twice concurrently | one claim executes; final chunk count = single run |
| ING-11 | integration | SSE as a non-admin / anonymous | 403 / 401 |
| ING-12 | integration | Fault injected after the outbox insert but before commit | no document, job or outbox row |
| ING-13 | integration | Immediate publish "crashes" after commit (job left unpublished) | job is reported `unpublished_stuck`; a manual retry publishes it exactly once (M0-AC10) |
| ING-13 | integration | Publish fails (publisher error) | row stays `pending` with `last_error` (`publish_failed`); manual retry republishes it |
| ING-13 | integration | Stale claim guard: claim A expires, claim B takes over, A tries to mark `published` | A's update affects 0 rows; B's claim is not overwritten |
| ING-13 | integration | Two concurrent manual retries of the same job | one publishes, the other gets 409; a single publish |
| ING-13 | integration | M0 default configuration | `POST /internal/outbox/dispatch` is not mounted (404); no batch path in M0 |
| ING-14 | integration | Missing signature / bad signature / valid signature + unknown or ineligible job | 401/403 / 401/403 / no-op response; no processing (M0-AC04) |
| ING-15 | integration | Redelivery after success | no re-execution; 2xx ack (M0-AC05) |
| ING-16 | integration | The handler fails on every attempt (`always_fail`, test-only hook) | job released to `queued` + HTTP 500 for attempts 1-3; at attempt 4 job `failed` and a non-2xx; redelivery of a `failed` job returns `200 {"result":"failed"}` |
| ING-16 | integration | Worker-failure manual retry on a `failed` or `queued_stuck` job | requeued (attempts 0, outbox `pending` then published); eventually `done` |
| ING-16 | integration | Manual retry on a `done` job, or a job with an active processing lease | 409; no state change |
| ING-17 | integration | Happy path with faked R2/embeddings on a two-page fixture | stages run in order; phase recorded per stage; revision `ready` with the expected chunks |
| ING-18 | unit | Revision metadata | model and index identity stored; a query across a mismatched index identity is refused |
| ING-19 | integration | Worker killed mid-job; lease expires | another delivery reclaims it and completes without duplicates |
| ING-20 | integration | Soft-delete, then run cleanup | object, chunks and vectors removed; user paths were already blocked |
| ING-23 | integration | Image-only PDF fixture | `failed` + `NO_EXTRACTABLE_TEXT` with no backoff retries; R2 object and document kept; no chunks; absent from library/retrieval, viewer 404; listed in the Admin list |
| ING-22 | spike report | Measure Cloud Run request timeout vs the processing time of the largest allowed PDF | documented limit and decision (M0-AC09) |
| ING-21 | unit | Envelope schema validation | extra or missing fields rejected; unknown version rejected |

## Current implementation (LEGACY, not migrated)
- `services/docs_service.add_document` calls `tasks/ingestion_task.run_ingestion_task.delay(...)` (**Celery**/**Redis** broker) after commit. There is no outbox.
- `services/ingestion_service.py` downloads with **gdown** from a Google Drive link to `app/static/docs/{id}.pdf`. It reads with PyMuPDFReader, uses `SentenceSplitter(1024, 100)` with no page boundary, and inserts into **Chroma** with `db_doc_id` only (no title, revision or page).
- The task publishes `ingestion_complete`/`ingestion_failed` on **Redis pub/sub**.
- `core/event_listener.py` updates `documents.status` and invalidates the wrong cache keys (`docs:department:*`).
- `core/websocket_manager.py` pushes to an **unauthenticated WebSocket** that keeps one socket per document and leaks buffered messages.
- There is no retry, lease, idempotency or duplicate-chunk protection, and no revision model.

## M3-02a implementation (extraction and chunking)
- `knowserve_core/pdf_extraction.py`: `extract_pdf(data, *, timeout_seconds, max_pages)` and `extract_pdf_async`. A fresh interpreter (`_pdf_extract_child`) parses the PDF with PyMuPDF4LLM, with no secrets in its environment and a hard timeout. Failures raise `PdfExtractionError` with a `FailureCode`: `INVALID_PDF`, `PDF_ENCRYPTED`, `TOO_MANY_PAGES`, `NO_EXTRACTABLE_TEXT` (terminal) and `PROCESSING_TIMEOUT`, `PROCESSING_CRASHED`, `INTERNAL_ERROR` (retryable). NUL characters are stripped. Page numbers are 1-based and empty pages are kept.
- `knowserve_core/chunking.py`: `chunk_pages(pages, *, chunk_size_tokens, chunk_overlap_tokens)` runs LlamaIndex `SentenceSplitter` on each page alone, so no chunk spans pages. Ordinals are 0-based and contiguous. The tokenizer is the `cl100k_base` vocabulary bundled in `knowserve_core/data/` (hash checked) and the sentence splitter is a regular expression, so nothing is downloaded (F17).
- Tests: `packages/backend_core/tests/test_m3_extraction.py` (ING-02, ING-23, SEC-11 extraction pieces, F17). Measurements and Worker sizing input: `../milestones/M3/measurements.md`.

## Known gaps
- M3-02a: PyMuPDF4LLM takes about 0.11 s per dense text page with graphics analysis, so a 300-page file needs about 34 s on a fast machine against a 60 s timeout, so the default is now 120 s (`../milestones/M3/measurements.md`). Table quality is not measured. **M6 (OPEN-37 point 5):** PyMuPDF4LLM reversed Hebrew word order (3 of 67 test sentences readable), so a page whose letters are at least 30% Hebrew or Arabic now takes PyMuPDF's plain text in logical order (60 of 67 verbatim, 90%; the misses are only a number's position around a line wrap); all other pages are unchanged (`_pdf_extract_child.py`, `test_m6_hebrew_extraction.py`). Right-to-left tables lose their Markdown structure. Extraction is single-threaded and uses no OCR.
M3-00a (done, local branch): the claim checks the attempt cap and a crash loop ends `failed`/`PROCESSING_CRASHED` (ING-19), the Worker renews the lease while a handler runs, pipeline writes are fenced on the claim, and the terminal-failure and requeue hooks keep job and revision consistent (ING-09, ING-16, ING-23). Details are in `../contracts/jobs-outbox.md`. The settings rule that the handler timeout stays below the lease is removed (the heartbeat makes it unnecessary) and the defaults are 240 s handler timeout and 120 s extraction timeout. Nothing here has run against real QStash or Cloud Run.

Every ING requirement is unimplemented in the target system except the M0 mechanism work tracked in `../milestones/M0/tasks.md`; none of the failure-class behaviour above is verified against live QStash/Cloud Run. The QStash retry count/backoff vs `KS_JOB_MAX_ATTEMPTS=4` reconciliation is UNVERIFIED until a live test. The batch dispatcher's lease-expiry issue (a 20-row batch claimed with one lease then published sequentially can outlive the lease) is DEFERRED and matters only if scheduled recovery is enabled (`KS_ENABLE_RECOVERY_DISPATCHER=true`). The legacy pipeline contradicts ING-05 (Redis holds the status), ING-07/ING-11 (WebSocket, no auth), ING-10 (duplicates possible) and ING-12/ING-13 (fire-and-forget).

M3-02b (done, local branch): `knowserve_worker/ingest.py` implements `ingest_revision` (ING-02, 05, 07, 09, 10, 17, 18, 19, 23). The Worker reads the revision by `job_id`, writes the phase before each stage, extracts through M3-02a, embeds through `EmbeddingProvider`, and publishes in one transaction that fences on the claim, locks the document row, checks `deleted_at`, replaces the revision's chunks, sets the revision `ready` with `page_count`, `ready_at`, `embedding_model` and `index_identity`, and sets `documents.current_revision_id` only when it is empty or already this revision. A delete that lands first ends the job with `DOCUMENT_DELETED`. Reindex mode (a `ready` revision with no chunks) writes only chunks and identity; a `ready` revision that already has chunks is left alone. `embeddings_openai.py` is the OpenAI provider (httpx, batches, bounded timeout, retries for 429 and 5xx; 401 and 403 are logged as a configuration error). Gaps: the OpenAI provider and the R2 read path have not run against the real services (tests use a mock transport, the fake store and the fake embedder); the Worker builds its object store and embedding provider on the first ingest job, so a missing R2 or OpenAI setting fails that attempt (`INTERNAL_ERROR`, retryable) instead of stopping startup; peak memory and time per document are measured by M3-00b, not here; a document with a different current revision keeps its pointer when a newer revision publishes (replacing a ready document is M5).

M3-02c (done, local branch): `python -m knowserve_worker.seed_ingest` (or `python -m knowserve_api.seed.documents --ingest`, the only change to the M2 seed) gives each `ready` revision of a live document that has no chunks (unless its job is processing under a live lease) a job and runs the same handler in reindex mode in process (outbox row created `published`, one attempt per run). Status, phase, page count, `ready_at`, pointer and ids stay unchanged; a failure leaves the revision `ready` and a rerun creates a new job; a second run after success selects nothing. It refuses `KS_ENV=production`, an R2 store, or fake embeddings on a non-local database without `--allow-production`, and prints the provider and model first. A missing object is terminal (`INVALID_PDF`, no better code exists); a storage outage stays retryable. The production reindex needs the Owner's approval (OPEN-31 D4) and a Worker-image job (the API image has neither PyMuPDF nor LlamaIndex); that job is M3-09's, not built here. Never run against production by the agents.

M5-03 (ING-20, local branch): `knowserve_core/lifecycle_sweep.py`, run by the signed Worker route `POST /internal/maintenance/lifecycle-sweep` (same verification as the Demo cleanup). One run removes at most `KS_LIFECYCLE_SWEEP_BATCH` items, oldest first: (a) documents deleted at least `KS_LIFECYCLE_GRACE_DAYS` ago (object, chunks and row of every revision, the revision's job and outbox row, then the access rows, the `import_batch_entries` rows that reference the document, and the document row); (b) revisions superseded at least the grace period ago that are not current; (c) leftovers: a `failed`, non-current revision of a live document that has a newer revision, created at least the grace period ago, whose job is not queued or processing. Each step (object, chunks, revision, document) is its own transaction that locks the document row and re-checks eligibility, so a restore or rollback that committed first wins. An object is deleted only when its key lies under `documents/{document_id}/` of its own document and no other revision row names it. A missing object is not an error; a failed item is counted, the run continues, and the route answers 500 `SWEEP_FAILED` so QStash retries. One `lifecycle.sweep.run` audit row per run (written for empty runs too) with the counts and the ids of the documents and revisions removed for good (ids only: no storage keys, titles or file names). The sweep takes only items older than the grace period plus a one-hour safety margin, so a restore or rollback at the very end of the grace period never meets a half-removed item, even with some clock difference between the API, the Worker and the database (M5-07). Schedule: `infra/qstash/lifecycle-sweep-schedule.sh` (03:30 UTC, Owner-run, not created yet). Tests: `apps/worker/tests/test_m5_lifecycle_sweep.py` (removal of everything listed and nothing else, the hard gates, the exact grace boundary, the batch bound, a crash at each step then a rerun, restore or rollback between steps, the 500 on a failed item, the audit row). Gaps: not run against real R2 or QStash; the Worker's R2 token must be allowed to delete (Owner check, plan 12.2); a sweep step holds one document row lock while it waits for the R2 delete; a job row still held under a live lease is left behind when its revision goes; a stray object whose key is outside the document's prefix is left in place and only logged.

## Error text review (M5-06)
M5-AC18: job and revision error text carries codes and safe text only, never file or PDF text, storage keys or bucket names, provider bodies, raw exception messages, tokens or client IPs. Review of every write and exposure point (2026-12-16):

| Point | Written by | Stores or shows |
|---|---|---|
| `jobs.last_error`, failed attempt (released to `queued`) | Worker `run_job` → `release_job` | `<CODE>` for a typed error (`EMBEDDING_FAILED`), `PROCESSING_TIMEOUT: handler timed out`, or `INTERNAL_ERROR: <ExceptionClass> <- <CauseClass>` for anything else. Class names that are not plain identifiers read `Exception`. |
| `jobs.last_error`, terminal failure | Worker `_fail_permanently` → `fail_job` | the same formats; a `NonRetryableJobError` stores its bare code; no handler: `INTERNAL_ERROR: no handler for job type` |
| `jobs.last_error`, crash guard | `claim_job` | `PROCESSING_CRASHED: attempt cap reached without a result` |
| `jobs.last_error`, manual requeue | `job_recovery._requeue` (SQL) | `manual retry requested; previous: <previous last_error>`, capped at 500 characters; the previous value is one of the above |
| `jobs.last_error`, done | `complete_job` | cleared |
| `jobs.last_error`, seed reindex | `seed_ingest` → `fail_job` | the bare code |
| `outbox.last_error` | `outbox._deliver` | fixed phrases: `publish timed out; delivery unconfirmed`, `unexpected <ExceptionClass>`, or the `PublishError` text, which `HttpPublisher` builds from the exception class or HTTP status only (never the response body) |
| `document_revisions.failure_reason` | `mark_revision_failed` (terminal hook); cleared by `requeue_revision` and the ingest phase and publish writes | a `FailureCode` value only; any other value raises before the write |
| Admin document detail and list, status stream (`event: status`) | `document_views.processing_status` | `failure_code` (an unknown stored value reads `INTERNAL_ERROR`) and `failure_message` from the `FAILURES` catalog, plus `delivery_state`. Neither `last_error` is ever returned to the Admin. |
| Admin API error envelopes | `ADMIN_ERRORS` catalog, Worker `AppError`s | fixed codes and messages |
| Spike operator routes (`/internal/spike/jobs`, off unless `KS_ENABLE_SPIKE_JOB_OPS`) | `operator.py` | `last_error` and `publish_error` as stored above |
| Worker and ingest logs | `run_job`, `ingest.py`, providers | the stored `last_error` text and failure codes; error types and HTTP statuses, never messages or bodies |

Enforcement: `job_claims.safe_job_error` gates every `release_job` and `fail_job` write. A text that is not `<CODE>` or `<CODE>: <plain words>` (letters, digits, underscores, spaces, ` <- `; at most 160 characters after the code) is cut to its leading code, or to the caller's code when it has none, so raw exception text cannot be stored even by a careless caller. Build the text with `job_error(code, detail)`. Tests: `apps/api/tests/test_m5_ac18_error_text.py` (poisoned exceptions with a fake storage key and bucket, a fake secret, PDF text and a provider body; generic, typed, terminal, timeout and oddly named exceptions; checked in the job, outbox and revision rows, the Worker answer, the logs, the Admin detail, list and stream, and against unsafe text already stored).

Left as is: the generic unhandled-exception handler in `knowserve_core/web.py` logs a traceback (with the exception message) for any exception that escapes a route. The Worker job path catches every handler exception before that, so it does not apply there; other API routes are outside this review.

## Related docs
`admin-docs.md`, `documents.md`, `../cross-cutting/document-lifecycle.md`, `../cross-cutting/security-and-permissions.md`, `../architecture/infrastructure.md`, `../milestones/M0/plan.md`, `../frontend/admin-upload.md`

## M3 contracts (fixed in M3-01, OPEN-31)
- Schema (migration `0004`): `document_chunks` with `embedding vector(1536)` and no vector index (D5), `document_revisions.job_id`, `admin_idempotency_keys`, `import_batch_entries`. See `../contracts/admin-api.md`.
- Seed reindex mode (D4): for a revision that is already `ready` and has no chunks, the handler writes the chunks and the index identity without changing the status, the current pointer or the ids. A failure in this mode leaves the revision `ready` and does not mark it `failed`. A second run changes nothing.
- A job whose document was soft deleted while it ran ends with `DOCUMENT_DELETED` and publishes nothing (D7).
- Extraction runs in a child process with a hard timeout (D11). A hang or crash fails the attempt and the Worker survives.
- Phases written before each stage: `fetching`, `extracting`, `chunking`, `embedding`, `publishing`. Failure codes and their retry class are in `../contracts/admin-api.md`.
- Worker credentials: up to M4 the R2 token was read only (D6) and the Worker never deleted objects. **Changed in M5:** the lifecycle sweep (ING-20) deletes objects from the Worker, so its token needs delete permission (Owner check, M5 plan section 12.2).
- Deliveries and attempts are different counters (`../contracts/jobs-outbox.md`). The D15 experiment verifies the real QStash behavior; until it runs, the reconciliation with `KS_JOB_MAX_ATTEMPTS=4` stays UNVERIFIED.

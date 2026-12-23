# Document lifecycle (submission → ready → change → delete)

**Status:** Target spec (M2/M3 core including failed-file recovery, M5 ready-document replace/delete hardening). M3 (Admin upload, ZIP import, ingestion, failed-document replace, status stream) is implemented locally and not yet deployed; ready-document replace and delete hardening are M5. The legacy flow (Drive URL → Celery → Chroma → Redis → WebSocket) is not migrated. Read this first for any submission, upload or ingestion task, then the linked detailed specs.

## Flow
1. **Submit** (`../frontend/admin-upload.md`): the Admin uploads a single PDF with metadata, or a ZIP + `manifest.json` through preview and explicit confirm (ADM-03, ADM-11 to ADM-14). Single upload preselects the owner department as a reader in the form; every ZIP entry must list `allowed_departments` explicitly, with no default (ADM-05).
2. **Store and record** (`../backend/admin-docs.md`): the bytes go to private R2. The document, revision, access rows, job and outbox row are written in one transaction (ING-12), and the status is `queued`.
3. **Dispatch** (`../backend/ingestion.md`): an immediate QStash publish after commit. A publish that was lost is republished once by the Admin's manual retry; the Cloud Scheduler dispatcher is optional and off (ING-13, STACK-23). Delivery is at-least-once.
4. **Process**: the Worker verifies the signature and job (ING-14), claims it with a lease (ING-15), and runs `ProcessDocument`: extract per page, chunk 512/64 within pages, embed, write pgvector, then atomically publish (ING-17). The status becomes `processing` (with a phase), then `ready` or `failed`.
5. **Observe**: the Admin UI follows the DB-derived SSE status (ING-07).
6. **Consume** (`../backend/documents.md`, `../backend/chat.md`): departments with access rows see the ready, current revision in the library and viewer and can retrieve it in chat (SEC-07, SEC-08).
7. **Change**: an access change is an immediate DB update with no re-embedding (ADM-07). **Recover (M3):** a `failed` document with no current revision can get a replacement file; ID, owner and access are kept and a fresh ingestion attempt starts (ADM-18). **Replace version (M5):** a ready document's new revision is processed privately and promoted atomically (ADM-15). Soft delete blocks access immediately and is followed by async cleanup (ADM-08, ING-20).

## Target requirements
| ID | Requirement | Milestone |
|---|---|---|
| LIFE-01 | A valid submission yields a `queued` document that is immediately visible in the Admin list. | M3 |
| LIFE-02 | A document without a ready current revision, and any candidate revision that is not yet promoted, is never visible to users, in retrieval or in citations (SEC-07). | M2/M3 |
| LIFE-03 | Every job reaches `ready` or `failed` with bounded retries, the failure reason is visible to the Admin, and manual retry is possible (ING-09, ING-16, ADM-16). | M3 |
| LIFE-04 | The Admin sees stage changes without reloading (SSE). Permitted users see the document on their next library request once it is `ready`. | M3 |
| LIFE-05 | Access changes take effect immediately on every path without re-embedding (ADM-07, SEC-09). | M3 |
| LIFE-06 | Soft delete blocks every user path immediately. Objects, chunks and vectors are cleaned up asynchronously and durably (ADM-08, ING-20). | M5 (basic M3) |
| LIFE-07 | Retries and duplicate deliveries never duplicate chunks or publish a partial index (ING-10). | M0/M3 |
| LIFE-08 | Replacement keeps the old ready revision served until the new one is fully published, and keeps the old one if the new one fails (ADM-15). | M5 |
| LIFE-09 | An outbox row whose immediate publish was lost is published once by the Admin's manual retry (ING-13, ADM-16). The optional recovery dispatcher does the same when enabled. | M0/M3 |
| LIFE-10 | Failed-document recovery: `failed` (no current revision) → replacement accepted → `queued` → `processing` → `ready` (now visible to permitted users) or `failed` again (recoverable again). Replacement is refused for `ready`/`queued`/`processing` documents; ready-document replacement is LIFE-08 (M5) (ADM-18). | M3 |

## Required tests (end-to-end; component tests are in the linked specs)
| Req | Level | Scenario | Expected |
|---|---|---|---|
| LIFE-01 | integration | Admin upload, then admin list | doc present, `queued` |
| LIFE-02 | integration | Doc in processing/failed; user lists, views, chats | absent / 404 / no chunks |
| LIFE-03 | integration | Provider always fails | `failed` + reason after the cap; manual retry re-queues |
| LIFE-04 | e2e | Upload a fixture on the local stack | the Admin UI shows the stages then `ready`; a user in a permitted department sees it |
| LIFE-05 | integration | Change access A→B | A loses and B gains access to the list, bytes and retrieval immediately; no job created |
| LIFE-06 | integration | Soft delete a ready doc (M3); then run cleanup (M5) | blocked on the next request; a job in flight never publishes it (M3); storage and vectors removed later (M5) |
| LIFE-07 | integration | Duplicate delivery | chunk count unchanged |
| LIFE-08 | integration | Replace with a failing / succeeding revision | old served / new served after publish only |
| LIFE-09 | integration | Lose the immediate publish; manual retry | job shows `unpublished_stuck`, the retry publishes it once, the job is processed once |
| LIFE-10 | e2e | Upload an image-only PDF → `failed`; replace with a text PDF on the local stack | Admin sees `failed` → `queued` → `ready`; a permitted user sees the doc only after `ready`, under the same ID |
| happy path | e2e | Upload → ready → a user asks about the content | answer cites filename + page; the citation opens the viewer at that page |

## Current implementation (LEGACY, not migrated)
The Admin posts a Google Drive URL, and the document is created `pending`. `Celery.delay` runs gdown → Chroma, and the result goes over Redis pub/sub to the API listener, which updates the status and sends it over an unauthenticated WebSocket. Legacy defects, all superseded by the target:
- stale caches from a key mismatch
- the PDF file is not removed on delete
- duplicate vectors on re-run
- no titles in the vector metadata
- the frontend shows `failed` as pending

## Current implementation (target, M5-02 and M5-03: LIFE-08, LIFE-06)
A ready document's replacement is a new revision processed privately while the current revision stays served in the library, the bytes route, the viewer and retrieval (`admin/replace.py`). The Worker promotes it with a compare-and-swap on `current_revision_id` in the publishing transaction, after every chunk is written, and marks the old revision `superseded_at`; a failed candidate, a deleted document or a lost race changes nothing users see (`knowserve_worker/ingest.py`). Within `KS_LIFECYCLE_GRACE_DAYS` the Admin can roll back to the previous revision in one atomic swap (`admin/rollback.py`). Tests: `apps/api/tests/test_m5_replace_rollback.py`, `apps/worker/tests/test_m5_promotion.py`. Details in `../backend/admin-docs.md` (M5-02).

LIFE-06 on the target: delete hides the document at once (M3, `admin/manage.py`), restore within `KS_LIFECYCLE_GRACE_DAYS` brings it back unchanged (`admin/lifecycle.py`), and the nightly lifecycle sweep (`knowserve_core/lifecycle_sweep.py`, Worker route `/internal/maintenance/lifecycle-sweep`) then removes its objects, chunks (vectors), revisions, access rows and the document row; superseded revisions and failed leftovers past the grace period go the same way. Details and gaps: `../backend/admin-docs.md` and `../backend/ingestion.md` (M5-03). Tests: `apps/api/tests/test_m5_lifecycle_restore.py`, `apps/worker/tests/test_m5_lifecycle_sweep.py`. The production sweep schedule is created by the Owner. M6-09 (M6-AC21): the "Recently deleted" list pages past 100 documents with a cursor (`../backend/admin-docs.md`, `../frontend/admin-upload.md`).

## Known gaps
- A replacement's file name is not stored per revision, so the Admin list, the library and citations keep the first upload's name after a replace or a rollback (M6-AC21 part 1, open: needs a schema change; `../backend/admin-docs.md`, Known gaps).
LIFE-06 and LIFE-08 are implemented on the target (M5-02, M5-03, above) and not yet run in production. The other LIFE requirements are described in the linked specs' own "Current implementation" sections; this summary is not yet updated for them.

## Related docs
`../backend/admin-docs.md`, `../backend/ingestion.md`, `../backend/documents.md`, `../backend/chat.md`, `security-and-permissions.md`, `../frontend/admin-upload.md`, `../frontend/my-documents.md`

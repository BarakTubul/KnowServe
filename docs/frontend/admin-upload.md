# Frontend admin document management

**Status:** Target spec (M3 upload, ZIP, status and failed-file replacement; M5 ready-document replacement/delete hardening). M3 is implemented in `apps/frontend/src/features/admin/` against the mocked API (see Current implementation, target). The legacy `/admin/upload` page (Google Drive URLs, WebSocket) is not migrated.

## Target requirements
| ID | Requirement | Milestone |
|---|---|---|
| FE-ADM-01 | Admin pages are shown only to the Admin (UX only, SEC-15). A non-Admin hitting the route sees a "not available" view, and the API also returns 403. | M3 |
| FE-ADM-02 | The admin list shows every document with status and phase, owner department, allowed departments and last failure reason, with a title search. | M3 |
| FE-ADM-03 | The single-upload form (RHF+Zod) takes a PDF file, title, owner department and allowed departments. Choosing the owner department **preselects** it as an allowed department; the Admin may deselect it or pick others before confirming. Submitting requires at least one allowed department (ADM-05, OPEN-16). This default applies to single upload only; ZIP import has none (FE-ADM-11). The form states that ownership alone does not grant access. Departments come from the API. | M3 |
| FE-ADM-04 | Submit sends multipart to the upload endpoint. The submit button is disabled while the upload is in flight. | M3 |
| FE-ADM-05 | On success the form resets, the document appears as `queued`, and the page subscribes to its SSE status stream (ING-07). | M3 |
| FE-ADM-06 | Status events update the stage display. `ready` shows success, and `failed` shows the server's reason (e.g. `NO_EXTRACTABLE_TEXT`: "no extractable text; OCR is not supported, replace the file") with a Retry action (ADM-16) and a **Replace file** action (FE-ADM-13). There are no invented progress percentages. Closing the page and reopening it recovers the state from the list (the DB is the truth). | M3 |
| FE-ADM-07 | Edit access opens a department checklist pre-filled from the document. Saving requires at least one department and refreshes the list. The UI notes that no reprocessing happens. | M3 |
| FE-ADM-08 | Delete asks for confirmation (an accessible dialog, not `window.confirm`), then soft-deletes and refreshes the list. Cancel does nothing. M5: the dialog states that the document can be restored for 7 days, and a "Recently deleted" section lists deleted documents with the removal date and a Restore action. Built in M5-04 against the mocked API. | M3/M5 |
| FE-ADM-09 | API errors show the server message, and the form keeps its values on failure. | M3 |
| FE-ADM-10 | The status badge distinguishes `queued`, `processing` (with its phase), `ready` and `failed`. | M3 |
| FE-ADM-11 | **ZIP import**: upload a ZIP to get a read-only **preview** with per-file validation. **Confirm** is an explicit action (double-click safe). Per-file results follow. There is no retry button: after a partial result the Admin imports a new ZIP with only the rejected files, because re-sending the same ZIP would create the created entries again (ADM-11 to ADM-14). The preview shows each entry's explicit `allowed_departments`. Entries with a missing, empty or unknown `allowed_departments` are shown as invalid with the server's actionable message and are excluded from confirmation; there is **no owner-department default for ZIP** (unlike single upload, FE-ADM-03; ADM-05, ADM-11, ADM-12). Confirm imports only the valid entries. | M3 |
| FE-ADM-12 | **Replace version of a ready document**: upload a new PDF for an existing ready document. The UI shows that the current version stays live until the new one is ready, and the outcome on failure (ADM-15). Not offered before M5. Built in M5-04 against the mocked API (see Current implementation, M5-04). | M5 |
| FE-ADM-13 | **Replace file of a failed document** (M3 recovery, ADM-18): shown only for documents in `failed` state with no current revision. The Admin picks a PDF; the dialog states that the document ID, owner and permissions are kept and that the document stays unavailable to users until processing succeeds. The action is disabled while the request is in flight; a 409 or 422 shows the server message and the row keeps its `failed` state. On success the row shows `queued` and follows the SSE status (FE-ADM-05/06). | M3 |
| FE-ADM-14 | **AI Chat state control** on the existing Admin screen (ADM-19, CHAT-20). It shows the current state (`disabled`, `admin_only` or `enabled`), whether the emergency override is active, and one control for each of the three states. Moving to a less restrictive state (`disabled` to `admin_only` or `enabled`, or `admin_only` to `enabled`) asks for a confirmation that names the new state. Moving to a more restrictive state needs no confirmation and says that running answers will stop within a few seconds. When the override is active the screen says it outranks the state. A failed change shows the server's message and keeps the old state on screen. The control exists only in the Admin area, and a non-Admin never sees it (the API still answers 403). All text is in the English and Hebrew catalogs. | M4 |

## Required tests
| Req | Level | Scenario | Expected |
|---|---|---|---|
| FE-ADM-01 | component | Render as a registered user | not-available view |
| FE-ADM-02 | component | Mocked list with 4 statuses; search | all rendered; the filter works |
| FE-ADM-03 | component | No file / no departments / non-PDF file | inline errors; no API call |
| FE-ADM-03 | component | Pick owner A; then deselect A and pick B; submit | A preselected; body sends allowed `[B]` only |
| FE-ADM-04 | component | Valid submit | multipart body correct; button disabled during the request |
| FE-ADM-05 | component | Success response | form reset; row `queued`; SSE subscription opened |
| FE-ADM-06 | component | Fake SSE emits phases, then failed (`NO_EXTRACTABLE_TEXT`) | stage text updates; reason + Retry shown |
| FE-ADM-07 | component | Edit [1,3] → [1,2] | PATCH body `[1,2]`; list refetched |
| FE-ADM-08 | component | Confirm / cancel | DELETE called / not called |
| FE-ADM-08 | component | Dialog text; Recently deleted list; restore; restore 404; list error; Hebrew | 7-day restore window stated; title, owner, deleted and removal dates shown; restore posts and refreshes both lists; catalog messages (`lifecycle.test.tsx`) |
| FE-ADM-09 | component | 422 / 400 response | message shown; inputs kept |
| FE-ADM-10 | component | Each status | distinct badge |
| FE-ADM-11 | component + e2e | ZIP preview with 1 bad file; confirm; partial result | preview lists the bad file; confirm creates the rest; the result lists each entry, tells the Admin to import a ZIP with only the rejected files, and offers no retry |
| FE-ADM-11 | component | Preview with an entry lacking `allowed_departments` and one with `[]` | both marked invalid with the server message and excluded from confirm; no owner default shown |
| FE-ADM-12 | component | Replace upload | "current version stays live" notice; result shown |
| FE-ADM-12 | component | Replace offered / not offered; processing notice; failed replacement; 409; rollback confirm / cancel / `ROLLBACK_NOT_AVAILABLE` / other error; Hebrew | per the server flags; notices and catalog messages shown; rollback posts the previous `revision_id` (`lifecycle.test.tsx`) |
| FE-ADM-13 | component | Rows in `failed`, `ready` and `processing`; replace a failed one; server 409 / 422 | action only on the failed row; dialog notice shown; success → `queued`; error message shown and row stays `failed` |
| FE-ADM-14 | component | Each state shown; override active; change to a less restrictive state; to a more restrictive one; server 403 and 422; a non-Admin render | confirmation only for less restrictive moves; override notice shown; the old state stays after an error; no control for a non-Admin (`ai-chat/ai-chat-control.test.tsx`) |
| FE-ADM-14 | e2e (mocked API) | Admin opens the screen, sets `admin_only`, then `disabled` | the state shown follows the server answers (`tests/e2e/chat.mocked.spec.ts`, `pnpm e2e:chat`) |

### Retired IDs (do not reuse)
None. FE-ADM-01..10 are kept with updated meaning.

## Current implementation (LEGACY, not migrated)
- `src/pages/AdminUpload.jsx` has a form with title, a Google Drive URL and hard-coded departments 1–5.
- After creation it opens `WebSocket /api/ws/documents/{id}`. The socket is not closed on unmount.
- The status badge checks `'error'` while the backend writes `'failed'`, so failed documents look pending.
- Dialogs use `window.confirm`/`alert`. There is no file upload, ZIP import, replace or retry.

## Current implementation (target, M3-06a/06b)
- **Route and guard:** `/admin/documents` inside `RequireAuth`, behind `RequireAdmin` (`guards.tsx`, identity `kind === 'admin'`; others see a "not available" view, FE-ADM-01). The dashboard shows a "Manage documents" link only for the Admin. Admin pages need no active department.
- **List** (`admin-documents-page.tsx`, `document-row.tsx`, `status-badge.tsx`): cursor paging, title search, status filter, a badge per status with the processing phase (FE-ADM-02/10). Failure reasons come from the frontend catalog by `failure_code`, never from the server text. Retry and Replace file show only where the server sends `can_retry` / `can_replace`; for terminal failure codes Replace file is placed first (presentation only).
- **Status stream** (`lib/api/sse.ts`, `use-document-events.ts`): one `EventSource` per `queued`/`processing` row. `status` events patch the cached row, `end` with `terminal` stops and refetches the list, `end` with `timeout` reconnects. A dropped stream is retried after 1 s, 3 s and 10 s, then the list is polled every 10 s and the row shows a notice. No event ids or replay; connecting never creates a job.
- **Forms:** `upload/upload-form.tsx` (React Hook Form + Zod; owner starts as the active department; choosing an owner adds it to the allowed set; allowed departments are explicit; the 20 MiB / PDF checks mirror D1), `upload/replace-dialog.tsx` (FE-ADM-13), `import/import-panel.tsx` (preview, explicit confirm, per-file results; after a partial result a note tells the Admin to import a new ZIP with only the rejected files). One `Idempotency-Key` per user action (`use-action-key.ts`): reused on a retry of the same request, new for different content.
- **Access editor and delete dialog** (`access-editor.tsx`, `delete-dialog.tsx`) on an accessible `modal-dialog.tsx` (focus in, Escape, focus restore).
- **Errors:** `admin-error-messages.ts` (English and Hebrew, typed on the generated codes) via `describeAdminError`; client-side validation uses the same catalog. Screens are English only (D8).
- **Tests:** Vitest in `features/admin/*.test.ts(x)` and `upload/forms.test.tsx`; Playwright `tests/e2e/admin.mocked.spec.ts` (`pnpm e2e:admin`) against `tests/e2e/support/admin-fake-api.ts`. Not yet run against the real API (lead's trial at CP6).

## Current implementation (M5-04, FE-ADM-08 and FE-ADM-12)
- **Replace version** (`document-row.tsx`, `upload/replace-dialog.tsx`): where the server sends `can_replace` and the document has a `current_revision_id`, the row offers "Replace version" (a failed document without one keeps "Replace file", FE-ADM-13). The same dialog then says that the current version stays live until the new one is processed and that a failure changes nothing for users. While the new revision is `queued` or `processing` and `current_revision_id` is set, the row says that users still see the current version; a failed candidate says the same next to the catalog failure reason.
- **Rollback** (`rollback-dialog.tsx`): where the server sends `can_rollback` with `previous_revision`, the row shows the deadline (`rollback_until`) and a "Restore previous version" button. The confirmation is a `modal-dialog.tsx` dialog; confirm posts `{revision_id: previous_revision.revision_id}` to `.../rollback`, patches the row and refetches the list. Errors go through `describeAdminError` (`ROLLBACK_NOT_AVAILABLE` has its catalog text); a 409 or 404 also refetches the list.
- **Delete and Recently deleted** (`delete-dialog.tsx`, `recently-deleted.tsx`): the dialog says the document can be restored from "Recently deleted" for 7 days (`GRACE_DAYS`; a document being deleted has no `purge_after` yet, so the exact date appears in the list). The section reads `GET .../documents/deleted` and shows title, file name, owner department, deleted date and the removal date (`purge_after`), with a Restore button per entry that posts `.../restore` and refetches both lists. A delete refetches both lists too.
- **Text:** all new texts and the delete dialog are in `lifecycle-messages.ts` (English and Hebrew); dates use `Intl.DateTimeFormat` in the interface language. The rest of the Admin screen stays English only (D8).
- **Tests:** `features/admin/lifecycle.test.tsx` against `test/fake-api.ts` (`makeReplacedDocument`, `makeDeletedDocument`, `ADMIN_DELETED`). Built against the mocked API; the backend routes are now implemented (M5-02, M5-03). Browser flow: `tests/e2e/admin.lifecycle.mocked.spec.ts` (replace and roll back; delete and restore), run with `e2e:admin` against the stateful mocked API.

## Current implementation (M4-05c, FE-ADM-14)
- `features/admin/ai-chat/ai-chat-control.tsx`, mounted by one line in `admin-documents-page.tsx`. It reads `GET /v1/admin/ai-chat` and shows the current state, the emergency override (with a notice that it outranks the state) and one button per state (`disabled`, `admin_only`, `enabled`; the current one is pressed and disabled). A move to a less restrictive state opens a confirmation that names the old and the new state. A move to a more restrictive one is sent at once, and the success message says that running answers stop within a few seconds. Errors go through `describeAdminError` (code to catalog text, never the server's words) and the old state stays on screen. The component renders nothing unless the identity is an Admin, and the page is behind `RequireAdmin`, so a non-Admin sends no request. Texts are in `ai-chat-messages.ts` (English and Hebrew). The tests cover 403 and 503 on save; the 422 case uses the shared `VALIDATION_ERROR` catalog entry and has no test of its own.

## Known gaps
- **No ZIP retry (decision, final review of M3):** the first version had a button that re-sent the ZIP with a new Idempotency-Key. The backend scopes idempotency per key, so that would create the already created entries again, and reusing the key would only replay the stored result. The button is removed. After a partial result the panel lists each entry and says to fix the problems and import a new ZIP that contains only the files that were not imported. A per-file retry would need a server-side rule first.
- FE-ADM-12, rollback and the M5 parts of FE-ADM-08 (M5-04) are tested with components and one Playwright flow, both against mocked APIs; the real routes are covered by the backend integration tests, and the end-to-end run against a real backend is the production check (M5-AC20).
- FE-ADM-14 (AI Chat state control) is built (M4-05c, `features/admin/ai-chat/`) and tested against the mocked API only; the real routes were stubs when it was built. Its texts are in English and Hebrew; the other Admin screens stay English only.
- The access editor and delete dialog are mocked-API tested only; the stream's reconnect/polling fallback is unit-tested, not exercised in a browser.
- The SSE `DocumentProcessingStatus` payload is typed locally because the OpenAPI schema does not expose it as a component.
- jsdom drops the multipart file name when undici re-reads it, so the file name is asserted only in the Playwright run.

## Related docs
`architecture.md`, `../backend/admin-docs.md`, `../backend/ingestion.md`, `../cross-cutting/document-lifecycle.md`

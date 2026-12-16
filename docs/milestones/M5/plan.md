# M5 Admin Lifecycle and Hardening: plan

Status: **approved by the Owner on 2026-12-16** ("Approved, start M5-01"). M5-01 to M5-07 are done on `claude/m5` (review: `m5-07-reviews.md`; criteria: `traceability.md`; handoff: `handoff.md`). The M5-00 decisions were taken with the Owner on 2026-12-16 and are recorded in `decisions-draft.md`; section 12 repeats them.

## 1. Goal

An Admin can replace a ready document, roll a replacement back, delete a document and restore it within a grace period, and the system later removes what is no longer needed. Revocation, replacement and deletion hold everywhere: library, viewer, retrieval, live answers and saved chats.

## 2. Where M5 starts

| Area | State on `main` (`cdc2e26`) | Source |
|---|---|---|
| Delete | `DELETE /v1/admin/documents/{id}` sets `documents.deleted_at` once and audits it. No job, no cleanup: the R2 object, revisions, chunks and vectors stay. A deleted document is hidden from every user path at once (`visible_documents` excludes it). | `apps/api/src/knowserve_api/admin/manage.py`, ADM-08 (M3 basic) |
| Replace | `POST /v1/admin/documents/{id}/replace` works only for a document with **no current revision** whose latest revision failed (ADM-18). Anything else is 409 `DOCUMENT_NOT_REPLACEABLE`. | `admin/upload.py`, `admin/replace.py` |
| Publish | The Worker sets `current_revision_id` only when it is null or already this revision, so a second revision can never take over a live one. | `apps/worker/src/knowserve_worker/ingest.py` (`_publish`) |
| Revisions | Status `queued`, `processing`, `ready`, `failed` (check constraint in `0003`). No notion of superseded. | `0003_m2_documents.py` |
| Retrieval and viewer | Use only the current revision (`DocumentChunk.revision_id == Document.current_revision_id`). | `retrieval.py`, `documents_access.py` |
| Chat | The stream re-reads the visibility of retrieved documents every `KS_CHAT_REVALIDATE_SECONDS` and ends with `SOURCE_ACCESS_CHANGED` when one is lost. History returns citations to documents no longer visible as unavailable, and drops answers whose citations are not all visible from the prompt. Saved citations hold plain `document_id`, `revision_id`, `chunk_id`, `page` (ADR 0011). | `docs/backend/chat.md`, `chat/store.py`, `models.py` |
| Worker maintenance | One signed QStash route, `POST /internal/maintenance/demo-cleanup`, on a daily 03:00 UTC schedule created with `infra/qstash/demo-cleanup-schedule.sh`. | `apps/worker/src/knowserve_worker/app.py` |
| Frontend | The Admin page lists documents with their access list, the access editor, the delete dialog and the failed-document replace dialog. The library shows the owner department only. | `apps/frontend/src/features/admin/`, `features/documents/library-page.tsx` |
| Test rule from M4 | A request must never hold a pool connection while it waits for another. CI runs the API suite with `KS_TEST_POOL_SIZE=1` (`python-one-connection`). | M4 handoff, `docs/workflow/testing.md` |

## 3. Scope

Requirements: ADM-08 (full), ADM-15, ADM-17 (new actions), ING-20, LIFE-06, LIFE-08, CHAT-13 and CHAT-15 (M5 part), SEC-09 (hardening part), PROD-09 (replace and delete), FE-ADM-08 (full), FE-ADM-12.

Added by the M5-00 decisions:
- Restore of a deleted document within 7 days, and rollback of a replacement within 7 days (decisions 1 and 3).
- A nightly cleanup sweep (decision 2).
- Citations to an earlier revision marked "from an earlier version" (decision 3).
- A review of what job `last_error` stores and shows, and a length cap on `display_name` (decision 4).
- A library note for documents shared from another department (decision 5).

### Out of scope

- Version history beyond the one previous revision (PROD-11), user administration, OCR.
- The four auth hardening items (Firebase disable or reset ending sessions, signup email enumeration, `users.email` refresh, certificate-fetch amplification): M6 (decision 4).
- Conversational chat and the model-driven design: M6 (M4 handoff, M6 row 16).
- The Stop race on very short answers: closed by the Owner on 2026-12-15, no fix.

## 4. Definition of Done

1. Every acceptance criterion in section 5 has its evidence: tests named with requirement ids, or a recorded production check.
2. The security tests in section 10 pass, including under `KS_TEST_POOL_SIZE=1`.
3. Specs updated in the same change (WF-15): requirements, required tests, "Current implementation" and known gaps in `admin-docs.md`, `ingestion.md`, `document-lifecycle.md`, `chat.md`, `security-and-permissions.md`, `admin-upload.md`, `my-documents.md`, the contracts and `openapi.json`.
4. The independent review (M5-07) has no open Critical or High finding.
5. The handoff (WF-12) is written and the Owner approves the milestone (WF-13).

## 5. Acceptance criteria

| ID | Criterion | Evidence |
|---|---|---|
| M5-AC01 | Replacing a ready document keeps the old revision served (library, viewer, retrieval) while the new one is `queued` or `processing` | integration (ADM-15, LIFE-08) |
| M5-AC02 | A failed replacement changes nothing users see; the Admin sees the failure and can retry or replace again | integration |
| M5-AC03 | A successful replacement switches the current revision atomically, only after the new index is fully published; the previous revision is marked superseded with a timestamp | integration |
| M5-AC04 | Rollback within 7 days makes the previous revision current again in one atomic step, audited; after 7 days rollback is refused (409) | integration |
| M5-AC05 | Two concurrent promotions (replace and rollback, or two replacements) cannot leave a document with a missing or wrong current revision | integration, concurrency |
| M5-AC06 | Delete hides the document from every user path on the next request (library, bytes, viewer, retrieval, citation links); a job in flight never publishes it | integration (LIFE-06, SEC-09) |
| M5-AC07 | Restore within 7 days makes the document visible again with the same id, access rows and current revision; after 7 days, or after the sweep removed it, restore is 404 | integration |
| M5-AC08 | The nightly sweep removes, for documents deleted more than 7 days ago, the R2 objects, revisions, chunks and vectors, then the document row | integration (ING-20, ADM-08) |
| M5-AC09 | The sweep removes superseded revisions older than 7 days and orphaned objects of failed uploads, and never touches a current revision or another document's object | integration, security |
| M5-AC10 | The sweep is bounded per run, idempotent, and resumes after a crash at any step; a missing object is not an error | integration |
| M5-AC11 | The sweep endpoint accepts only a valid QStash signature, like the Demo cleanup | integration |
| M5-AC12 | A stream whose document is deleted mid-answer stops with `SOURCE_ACCESS_CHANGED`; a replacement promoted mid-answer does not break the answer, and its citations are saved against the revision that was retrieved | integration (CHAT-13) |
| M5-AC13 | History shows a citation to a deleted document as unavailable, and a citation to a non-current revision as "from an earlier version" with a link to the current document, no page target and no quoted text; answer text unchanged (OPEN-11) | integration, component (CHAT-15, FE-CHAT-11) |
| M5-AC14 | An answer citing a non-current revision is not passed back to the model as history context | integration |
| M5-AC15 | Every new Admin action (replace ready, rollback, restore) and every sweep removal is audited, with no client IP | integration (ADM-17, SEC-18) |
| M5-AC16 | The Admin UI offers replace for ready documents with a "current version stays live" notice, rollback while allowed, a "Recently deleted" list with restore and the removal date, and the full delete dialog | component, Playwright (FE-ADM-08, FE-ADM-12) |
| M5-AC17 | The library shows "Shared with your department (owned by X)" when the owner department differs from the active department, in English and Hebrew, and nothing when they match | component (decision 5) |
| M5-AC18 | `last_error` and any error shown to the Admin carry codes and safe text only: no file contents, storage keys, provider bodies or secrets | unit, integration (decision 4) |
| M5-AC19 | `display_name` is capped at 80 characters: the provider name is stripped and shortened on every write path, and the database rejects a longer value | unit, integration (decision 4; done in M5-01) |
| M5-AC20 | Production: one replace, one rollback, one delete and restore, and one sweep run observed after deploy | production check (Owner-run sweep schedule) |

## 6. Findings in the current code that M5 must change

| # | Finding | Consequence |
|---|---|---|
| F1 | `_publish` refuses to replace a non-null `current_revision_id` | M5-02 changes it to a compare-and-swap on the expected current revision |
| F2 | The revision status check has no superseded state | Migration `0007` adds `superseded_at`; status values stay, so old code keeps working (INFRA-05) |
| F3 | ADM-02 lists only non-deleted documents | Restore needs a separate "recently deleted" list; the normal list stays as it is |
| F4 | `replace_failed_document_file` holds the ADM-18 rules | Replace of a ready document is a separate service path; ADM-18 stays unchanged |
| F5 | The Demo cleanup route is the only maintenance route and "there is no other maintenance route" is written in code comments | M5-01 adds the sweep route and updates those comments and the Worker contract |
| F6 | Citations to an older revision of a still-visible document look valid today, because history checks only document visibility | M5-05 adds the revision check |

## 7. Architecture and contract changes (fixed in M5-01)

### 7.1 Schema (migration `0007`, backward-compatible)

- `document_revisions.superseded_at timestamptz NULL`: set when a revision stops being current through a replace; cleared when a rollback makes it current again.
- No new status value and no column drop, so the M4 code still runs against `0007` during the deploy (rollback note in `docs/architecture/rollback.md`). One exception (M5-07 review): the new `users.display_name` check refuses a provider name over 80 characters, which M4 code still writes uncapped, so such a rare sign-in fails with a 500 while M4 code runs.
- Index to support the sweep: `documents(deleted_at) WHERE deleted_at IS NOT NULL` and `document_revisions(superseded_at) WHERE superseded_at IS NOT NULL`.
- A deleted document is removed row and all by the sweep. Saved citations keep plain ids (ADR 0011), so history copes with the missing row; audit rows keep the id as text.

### 7.2 Admin API (in `docs/contracts/admin-api.md` and `openapi.json`)

| Route | Change |
|---|---|
| `POST /v1/admin/documents/{id}/replace` | Also accepts a document with a ready current revision and no revision in progress (ADM-15). 409 `DOCUMENT_NOT_REPLACEABLE` while another revision is queued or processing. ADM-18 behaviour for failed documents unchanged |
| `POST /v1/admin/documents/{id}/rollback` | New. Makes the superseded revision current again if it is at most 7 days old and no revision is in progress. 409 `ROLLBACK_NOT_AVAILABLE` otherwise |
| `GET /v1/admin/documents/deleted` | New. Documents deleted within the grace period, with `deleted_at` and `purge_after` |
| `POST /v1/admin/documents/{id}/restore` | New. Clears `deleted_at` within the grace period; 404 after it or after the sweep |
| `GET /v1/admin/documents` and `GET .../{id}` | Add `previous_revision` (`ready_at`, `superseded_at`, `rollback_until`) when one exists |

All new mutations: Admin only, CSRF and Origin checks, idempotency where the existing routes use it, audited, uniform 404 for unknown or foreign ids.

### 7.3 Worker

- `POST /internal/maintenance/lifecycle-sweep`: signed like the Demo cleanup, verified against `KS_WORKER_PUBLIC_URL`.
- Order per item, each step idempotent and committed on its own: delete the R2 object (missing is fine), delete chunks, delete the revision row, and for a deleted document delete the document row last.
- Bounded per run: `KS_LIFECYCLE_SWEEP_BATCH` (default 50 items). A crash leaves the rest for the next night.
- Schedule: a second QStash schedule at 03:30 UTC, created by an Owner-run script (`infra/qstash/lifecycle-sweep-schedule.sh`, same shape as the Demo one). Grace period setting: `KS_LIFECYCLE_GRACE_DAYS` (default 7).

### 7.4 Chat

- Citations whose `revision_id` is not the document's current revision come back from history as `earlier_version` (new citation state in `chat-api.md`), with the document link and no page or text.
- Such answers are dropped from the prompt history, like answers with unavailable citations.
- A mid-stream promotion keeps the retrieved chunks valid (the superseded revision is kept 7 days), so the stream finishes; the saved citations point at the revision used.

### 7.5 Frontend

- Admin: replace for ready documents with the "current version stays live" notice; rollback button with its deadline; "Recently deleted" section with restore and the removal date; delete dialog text that states the 7-day restore window.
- Library: the shared-department note (decision 5).
- Chat: the "from an earlier version" citation state.

## 8. Failure modes

| Failure | Handling |
|---|---|
| The new revision fails ingestion | Old revision stays current; the Admin sees `failed` on the candidate and may retry or replace again |
| Replace and rollback race, or two replacements | Compare-and-swap on `current_revision_id`; the loser gets 409 and changes nothing |
| Delete during ingestion of a candidate | The job never publishes a deleted document (existing M3 rule); the sweep later removes the candidate |
| Restore while the sweep runs on the same document | The sweep re-checks `deleted_at` and the grace period inside its transaction and skips a restored document |
| R2 delete fails | The step stays undone, the item is retried next night; logged with a code only |
| QStash delivery missed | Next night catches up; the alert on Worker errors (M3) covers repeated failures |
| A crash between steps | Every step is safe to repeat; the next run continues |

## 9. Allocation, dependency graph and ownership (WF-16)

| Task | Objective | Depends on | Workstream | Size |
|---|---|---|---|---|
| M5-01 | Contracts: migration `0007`, Admin routes and error codes, citation state, Worker route and settings, `display_name` cap value, spec updates | plan approval | Owner | M |
| M5-02 | Backend replace of a ready document and rollback, compare-and-swap publish | M5-01 | Backend-Lifecycle A | L |
| M5-03 | Backend delete grace, restore, deleted list, lifecycle sweep in the Worker, schedule script | M5-01 | Backend-Lifecycle B | L |
| M5-04 | Frontend: Admin replace and rollback, recently deleted and restore, delete dialog, library shared note | M5-01 (mocks from the OpenAPI) | Frontend | M |
| M5-05 | Chat: earlier-version citations, history prompt rule, mid-stream delete and promotion tests | M5-01; M5-02 for the promotion tests | Backend-Chat | M |
| M5-06 | Hardening: `last_error` review and fixes (the `display_name` cap landed in M5-01) | M5-01 | Backend-Lifecycle B (after M5-03) or a separate agent | S |
| M5-07 | Independent review of replace, rollback, delete, restore and sweep | M5-02..06 | Review Agent | M |
| M5-08 | Integration, traceability, handoff, milestone PR | all | Owner | M |

```mermaid
graph LR
  P[plan approved] --> C[M5-01 contracts]
  C --> R[M5-02 replace + rollback]
  C --> D[M5-03 delete, restore, sweep]
  C --> F[M5-04 frontend]
  C --> H[M5-06 hardening]
  C --> CH[M5-05 chat]
  R --> CH
  R --> V[M5-07 review]
  D --> V
  F --> V
  CH --> V
  H --> V
  V --> I[M5-08 integration + PR]
```

Parallel work after M5-01: M5-02, M5-03, M5-04 and M5-06 can run at the same time, each in its own worktree. M5-05 starts on history and delete while M5-02 finishes the promotion path.

Files more than one slice touches, and who owns them: `ingest.py` (`_publish`) M5-02 only; `apps/worker/src/knowserve_worker/app.py` M5-03 only; `admin/manage.py` M5-03 (delete, restore, deleted list) and M5-02 (rollback in a new module, list fields through M5-01's schema); `chat/store.py` M5-05 only. Shared contracts change only through the Owner (WF-03).

Integration checkpoints: after M5-01 (contracts merged into the integration branch), after M5-02 and M5-03 (backend complete, full suite in both pool modes), before M5-07.

## 10. Test strategy

- Tests named with requirement ids (`test_m5_adm15_...`, `test_m5_ing20_...`), next to the existing M3 and M4 suites.
- Every new route runs in `python-one-connection` as well.
- Concurrency tests for compare-and-swap (M5-AC05) and sweep-versus-restore.
- Crash tests for the sweep: stop after each step, run again, assert the end state.
- Frontend: component tests for every new dialog and state; one Playwright flow for replace, rollback, delete and restore against the local stack.
- No paid model calls; the fake LLM and embedder cover chat and ingestion.

### Security tests that are hard gates

| Test | Requirement |
|---|---|
| The sweep never deletes a current revision, a revision in the grace period, or another document's object | ING-20, SEC-09 |
| Replace and rollback cannot widen access: access rows are unchanged by both | ADM-05 |
| A deleted document is absent from library, bytes, viewer, retrieval and citation links on the next request, including during a live stream | SEC-09, LIFE-06 |
| Restore, rollback and the deleted list are Admin-only, CSRF-checked and return a uniform 404 for unknown ids | SEC-17 |
| The sweep route rejects unsigned or wrongly signed deliveries | SEC-14 |
| No client IP in the new audit rows | SEC-18 |

## 11. Review points

- M5-01 contracts: the Owner, before parallel work starts.
- M5-07: independent review of the lifecycle paths (replace, rollback, delete, restore, sweep, last_error).
- M5-08: the milestone PR, approved by the Owner (WF-13).

## 12. Decisions and actions

### 12.1 Owner decisions (M5-00, 2026-12-16)

| # | Decision |
|---|---|
| 1 | 7-day grace period for deleted documents, with Admin restore |
| 2 | Cleanup by a nightly sweep, bounded and idempotent, which also removes leftovers |
| 3 | After a replace the previous revision is kept 7 days for Admin rollback; citations to it are marked "from an earlier version" |
| 4 | M5 takes the `last_error` review and the `display_name` cap; the four auth items stay in M6 |
| 5 | Library note for documents shared from another department |

### 12.2 Owner-only actions

1. Approve this plan (WF-16).
2. Approve migration `0007` before it runs in production.
3. Check that the Worker's R2 credentials may delete objects (read-only check in the Cloudflare dashboard; the API token's permissions).
4. Create the 03:30 UTC lifecycle-sweep QStash schedule with the new script (the QStash token is an Owner secret).
5. Approve the merge, the deploy and the production checks (M5-AC20).

## 13. Cost

No new paid AI calls. The sweep is one Worker request a night. Storage kept for the grace periods is a few MB at most. Expected monthly change: $0.

## 14. Deployment gates and order

1. CI green on the milestone PR (both pool modes).
2. Owner approves the merge.
3. Deploy from `main`: migration `0007` runs first (backward-compatible), then the API and Worker roll.
4. Owner creates the sweep schedule.
5. Production checks (M5-AC20). The first real removal happens 7 days after the first delete, so the sweep check first confirms a run with nothing to remove, then one removal of a test document deleted more than 7 days earlier, or a production check with a shortened grace setting approved by the Owner.

## 15. Rollback

- Code: Cloud Run revision rollback. Migration `0007` adds a nullable column, partial indexes and the `display_name` check; M4 code runs against it, except that a sign-in with a provider name over 80 characters fails (500) until M5 code is back (`docs/architecture/rollback.md`).
- If the sweep misbehaves: delete or pause its QStash schedule (Owner), which stops all removals at once.

## 16. Risks

| Risk | Mitigation |
|---|---|
| The sweep deletes something still needed | Hard-gate tests, the 7-day grace, re-checks inside the sweep transaction, the independent review, and the schedule as a kill switch |
| Orphaned vectors or objects after partial failures | Idempotent steps and the leftovers pass of the same sweep |
| Replace racing with chat retrieval | Compare-and-swap promotion; the superseded revision stays 7 days, so a running answer keeps valid chunks |
| This milestone changes the delete behaviour M3 shipped | Restore makes the change reversible for users; specs and the Admin dialog say it plainly |
| A request holding two pool connections (the M4 deadlock) | The one-connection CI job and the rule in `testing.md` |

## 17. Items settled in M5-01

- `display_name` maximum: 80 characters. The name comes from the identity provider, not from a KnowServe form, so it is stripped and shortened on write instead of refused; migration `0007` shortens longer existing values and adds a check constraint.
- Citation field: `earlier_version: bool` on `ConversationCitationOut` (additive, default false), not a new state value.
- "Recently deleted" is its own route (`GET /v1/admin/documents/deleted`); the frontend may show it as a section of the Admin page.
- Rollback takes `{revision_id}` so a repeated or stale request cannot flip the document back; restore of a document that is not deleted returns it unchanged.

## Related docs

`decisions-draft.md`, `../ROADMAP.md` (section 7), `../M4/handoff.md`, `../../backend/admin-docs.md`, `../../backend/ingestion.md`, `../../backend/chat.md`, `../../cross-cutting/document-lifecycle.md`, `../../cross-cutting/security-and-permissions.md`, `../../frontend/admin-upload.md`, `../../frontend/my-documents.md`, `../../architecture/rollback.md`, `../../open-decisions.md`

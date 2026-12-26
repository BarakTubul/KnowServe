# M5 handoff: Admin lifecycle and hardening

**Status:** built and reviewed locally on `claude/m5` (2026-12-16). The milestone PR, CI, merge, deploy, the Owner's go-live actions and the production checks (M5-AC20) are recorded below as they happen. Plan: `plan.md`. Decisions: `decisions-draft.md`. Review: `m5-07-reviews.md`. Criteria and tests: `traceability.md`.

## What the milestone adds

| Area | What | Spec |
|---|---|---|
| Replace a ready document | The current version stays served while the new one is processed; it switches over in one step only after the new index is fully published. A failed replacement changes nothing users see | ADM-15, LIFE-08; `docs/backend/admin-docs.md`, `docs/cross-cutting/document-lifecycle.md` |
| Rollback | For 7 days after a replacement, an Admin can switch back to the previous version | ADM-15, decision 3; `docs/contracts/admin-api.md` |
| Delete with a grace period | A deleted document disappears for everyone at once; an Admin can restore it for 7 days ("Recently deleted") | ADM-08, decision 1 |
| Nightly lifecycle sweep | A Worker route, signed by QStash, removes documents and old versions past the grace period plus a one-hour safety margin, and failed leftovers, in bounded batches; safe to repeat; one audit row per run with the removed ids | ING-20, decision 2; `docs/backend/ingestion.md`, `docs/contracts/jobs-outbox.md` |
| Chat and changing documents | A citation of a replaced version shows "earlier version" with no page; its answer is no longer sent to the model as history; deleting a document stops a running answer that uses it | CHAT-13, CHAT-15, OPEN-11; `docs/backend/chat.md` |
| Library note | "Shared with your department (owned by X)" on documents owned by another department | decision 5; `docs/frontend/my-documents.md` |
| Hardening | Job and revision errors carry codes and fixed text only; the provider display name is capped at 80 characters | decision 4 |
| Admin screens | Replace for ready documents, rollback dialog, delete dialog with the restore date, Recently deleted, in English and Hebrew | FE-ADM-08, FE-ADM-12; `docs/frontend/admin-upload.md` |
| Migration `0007` | `superseded_at`, two partial indexes for the sweep, the display-name check | `docs/architecture/rollback.md` |

## Decisions taken during implementation

- The five Owner decisions of 2026-12-16 (`decisions-draft.md`).
- M5-07: the sweep waits one hour past the grace period, because restore, rollback and the sweep read three different clocks (API, database, Worker).
- M5-07: the sweep's audit row lists every removed document and revision id (M5-AC15), ids only.
- Migration `0007` is backward compatible except for one rare case: an M4 revision fails a sign-in whose provider name is longer than 80 characters (`rollback.md`).

## Evidence (local, 2026-12-16)

- Full Python suite and the API suite with `KS_TEST_POOL_SIZE=1`: results in the milestone PR description.
- Frontend: lint, format, types, the API type check and the unit tests.
- Playwright Admin (mocked API): 6 passed, including the two M5 lifecycle flows.
- Independent review: no Critical or High; 5 Medium fixed (`m5-07-reviews.md`).

## Acceptance criteria that stay open

- None. **M5-AC20** (production) passed. Deployed 2026-12-16 (`f144a81`, run 49795013578; migration `0007` ran). The Owner changed the Worker's R2 token to Object Read & Write and created the 03:30 UTC sweep schedule the same day. Replace, rollback, delete and restore passed on production the same day. The Worker log, read on 2026-12-26, shows ten nightly sweep runs (2026-12-17 to 2026-12-26), all HTTP 200 with no failed items, and removals on 2026-12-17 (3 documents), 2026-12-22 (1 document, 1 revision) and 2026-12-24 (1 document, 2 revisions); the last two match the two deleted test documents by date and counts (`traceability.md`, which also says what was not checked).

## Steps only the Owner can approve (plan 12.2 and 14)

1. Approve the milestone PR merge (CI green on both pool modes).
2. Approve migration `0007`, knowing its one rollback caveat.
3. **Before the deploy:** check that the Worker's R2 API token may delete objects (Cloudflare dashboard, R2 API tokens). Without it the sweep fails every night with a 500 and removes nothing. If R2 allows it, scope the token to the documents bucket.
4. Approve the deploy from `main` (migration first, then API and Worker).
5. **After the deploy:** create the 03:30 UTC QStash schedule with `infra/qstash/lifecycle-sweep-schedule.sh` (the QStash token is an Owner secret). Deleting or pausing that schedule stops all removals at once.
6. Run the production checks (M5-AC20).

## Limits and known gaps

- The deferred Low review findings (`m5-07-reviews.md`, "Low findings deferred"): sweep lock order against `fail_job`, retry after a rollback, two candidates in progress, a generic failure for a lost promotion, no paging past 100 deleted documents, exception messages in the catch-all log, and small frontend points.
- A deleted document's files stay in R2 for up to about 8 days (7 days, the one-hour margin and up to one night).
- After a replace, the Admin list still shows the original file name: `filename` is a document field, not a revision field. Seen in the AC20 check; cosmetic.
- The browser flows for M5 run against the mocked API; the real backend is covered by integration tests and the production check.

## Notes for the next milestones

- The one-connection rule still holds: a request never holds a pool connection while waiting for another (CI job `python-one-connection`).
- M6 keeps the conversational chat redesign, answer quality and the four auth security items.

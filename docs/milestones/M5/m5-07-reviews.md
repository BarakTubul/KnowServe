# M5-07 independent reviews (plan section 11)

Date 2026-12-16. Branch `claude/m5` at `dac36bc` (diff against `main` at `cdc2e26`). Three independent, read-only review agents, one per group of review points, each working in its own detached checkout. Every Medium finding was re-checked against the code by the lead before it was fixed.

**Result: no Critical or High finding.** The plan's condition for M5-07 (no open Critical or High finding, plan section 4) holds. All five Medium findings and the cheap Low findings are fixed in `4fa30df`; the remaining Low findings are deferred under WF-11 (below).

| Reviewer | Plan points | Critical / High | Medium | Low |
|---|---|---|---|---|
| 1 | Security: route authorization, access never widens, sweep safety and signature, delete visibility, error text, audit rows, frontend leaks | 0 | 0 | 4 |
| 2 | Correctness and concurrency: replace and promotion, rollback, delete grace, restore and sweep, the one-connection rule, chat history, migration `0007` | 0 | 0 | 8 |
| 3 | Frontend, contract and spec consistency, acceptance coverage | 0 | 5 | 15 |

Reviewers 1 and 2 ran the M5 suites (81 and 60 passed; the lifecycle suites also with `KS_TEST_POOL_SIZE=1`, 52 passed). Reviewer 2 reproduced its clock finding with a throwaway test. Reviewer 3 regenerated `openapi.json` and `schema.d.ts` and found no drift.

## Medium findings (verified) and fixes

| # | Finding | Fix (`4fa30df`) |
|---|---|---|
| M1 | Migration `0007` was described as purely additive, but its `users.display_name` check refuses a provider name over 80 characters, which M4 code writes uncapped: such a sign-in fails (500) while M4 code runs against `0007` (deploy window, or a rollback to M4). | Migration docstring, `plan.md` 7.1 and 15, and a new `0007` section in `docs/architecture/rollback.md` state the exception. The Owner approves `0007` knowing it (plan 12.2, step 2). |
| M2 | M5-AC15 says every sweep removal is audited, but the sweep wrote counts only. | The `lifecycle.sweep.run` row also lists `removed_document_ids` and `removed_revision_ids` (ids only, bounded by the batch). Test `test_m5_ac15_sec18_one_audit_row_per_run_with_counts_and_removed_ids_and_no_ip`. |
| M3 | `admin-api.md` described `can_replace` with the M3 rule only, and `can_rollback` without the idle-job condition. | Both cells now match `compute_actions` and `load_previous_revisions`. |
| M4 | `admin-api.md` said the Worker's credential is read-only and never deletes, which the sweep contradicts. | Corrected: the Worker deletes only from the sweep, and its R2 token needs delete permission (plan 12.2, step 3). |
| M5 | `security-and-permissions.md` had no M5 section although the plan lists it. | An "M5 additions" section points to the hard-gate tests. |

## Low findings fixed

| Finding (reviewer) | Fix |
|---|---|
| Three clocks decide the grace period: restore uses the API clock, rollback the database clock, the sweep the Worker clock. With clock skew a restore or rollback at the very end of the grace period could land after a sweep step had started, leaving a document without its file or revision (reviewers 1 and 2; reproduced by 2). Integrity only, no access widening. | The sweep takes only items older than the grace period plus a one-hour safety margin (`SWEEP_SAFETY_MARGIN`). Restore and rollback still end exactly at 7 days. Test `test_m5_ing20_the_grace_boundary_is_exact` updated. |
| A failed restore showed its message inside the row, which the refetch then removed (3). | The message is shown at section level (`restore-error`); the test now makes the refetch return an empty list. |
| The deleted list used the server default of 50 items (2, 3). | The client asks for 100, the server maximum. |
| M5-AC19 lacked tests of the sign-in write paths and of `0007` shortening existing names (3). | `test_m5_ac19_sign_up_strips_and_caps_a_long_provider_name`, `test_m5_ac19_convert_caps_a_long_provider_name`, `test_m5_ac19_migration_0007_shortens_existing_long_names_and_downgrades`. |
| Stale text: "501 stubs", "cleanup job is M5", "The Worker never deletes objects", the replace description note, `DOCUMENT_NOT_REPLACEABLE` and idempotency wording, the `last_error` format without the manual-retry marker, the lock order without the M5 paths (3). | Corrected in the contracts, specs and test comments; the test `..._reaches_the_stub` is renamed `..._runs_the_sweep`. |

## Low finding not taken

- **An upload clean-up warning logs a storage key (1, L4a):** the key is `documents/{document_id}/{revision_id}.pdf`, ids only, and it is the only way to find that object, which has no database row and so is invisible to the sweep. M3-AC03 requires the log (`test_m3_ac03_a_failed_cleanup_is_logged_and_does_not_hide_the_original_error`). Kept.

## Low findings deferred (WF-11)

- **Sweep lock order versus `fail_job` (2, L3):** the sweep locks document, revision, then deletes the job; `fail_job` and the claim hooks lock job, then revision. A deadlock needs a document deleted more than 7 days ago whose job is being failed or reclaimed at that moment. Postgres resolves it and the loser is retried (the sweep answers 500 and QStash retries).
- **Retry after a rollback (2, L4):** after A → B, a failed attempt C, and a rollback to A, the Admin still sees C as failed with Retry; a retry promotes C over A (A stays restorable). Explicit Admin action; the compare-and-swap keeps the state consistent.
- **Two candidates in progress (2, L5):** `retry_job` does not re-check that its revision is still the latest, so a replace and a retry can both be in progress. One of them fails with `INTERNAL_ERROR` or is superseded; never a wrong or missing current revision.
- **Lost promotion shows a generic failure (2, L7):** a dedicated failure code would be a contract change.
- **No paging past 100 deleted documents (2, L8; 3).**
- **The catch-all exception handler logs exception messages (1, L2):** response bodies are fixed, statement parameters are hidden, but a Postgres DETAIL line or provider text can reach logs. Pre-existing; for M6 log hygiene.
- **The Worker's R2 token gains delete permission (1, L4b):** scope it to the `documents/` prefix if R2 allows (Owner check).
- **Frontend:** `dir="auto"` on the rollback dialog body can turn a Hebrew sentence LTR when the title is Latin; `GRACE_DAYS` is fixed at 7 in the text before a date is known; a delete 404 does not refetch (pre-existing); a live `done` citation during a mid-answer promotion keeps its page link until the conversation is reopened; mixed-language Admin screens (accepted by D8); two frontend tests that M5 did not change flaked once under full-suite load.

# M4-EX5 spec audit (2026-12-08)

M4-EX5 asks that the specs are true (WF-15): the requirements, the "Required tests" tables and the "Current implementation / Known gaps" sections of the eight named specs match the code, and that the findings in plan section 6 are resolved.

**Method.** Claude Code read each spec and checked its claims against the code and tests on branch `claude/m4-eval-policy`: routes, stream behaviour, log levels, Terraform, migrations, and the test names cited for each requirement. Nothing was run for this audit. The test results come from the normal suites.

## Result per spec

| Spec | State before | Change made |
|---|---|---|
| `backend/chat.md` | Header said "Not implemented". Test rows said "pending M4-04c / M4-03c". Known gaps described the M4-01 stub stage. | New "Current implementation (target, M4)" section. Status, test-row notes and Known gaps corrected. |
| `frontend/chat.md` | Mostly current. One stale gap (the stale `streaming` message is now repaired as `failed` by the backend). Status said the backend routes were stubs. | Status and two gaps corrected. |
| `backend/admin-docs.md` | One stale line: M4-AC28 "comes with M4-03c". | Corrected; it is implemented and tested. |
| `backend/monitoring.md` | Said every MON requirement was unimplemented. | Status, an implementation section (MON-02 to MON-06) and true Known gaps. |
| `architecture/infrastructure.md` | No M4 section. Two lines said the OpenAI key is read only by the Worker (amended by Q6). | M4 chat infrastructure section added. The two lines are marked as amended. |
| `cross-cutting/security-and-permissions.md` | Said every SEC requirement was unimplemented. One SEC-17 row was "pending". | Implementation section mapping each SEC id to its enforcement point and tests. True Known gaps. |
| `workflow/testing.md` | Implementation table dated 2026-11-06 (E2E, migrations, rollback, RAG rows stale). The gaps section was still M1's. | Rows updated. The gaps section now lists M4's. |
| `cross-cutting/evaluation.md` | One stale line: steps 2 and 3 "pending". | Corrected (OPEN-34). The baseline paragraph had already been updated with ADR 0014. |

Also corrected outside the eight specs: `infra-apply-runbook.md` said provider failures are logged at ERROR and page. They are logged at WARNING and do not (finding 1).

## Findings that need code, tests or an Owner decision (not fixed here)

| # | Finding | Kind | Proposed owner |
|---|---|---|---|
| 1 | **Chat provider failures never alert.** Provider, embedding and retrieval failures log at WARNING, and the MON-06 alert counts ERROR and above. Plan section 18 expected a chat alert on a permanent-failure event, and none exists. | Owner decision. The Owner approved alerting in principle on 2026-12-08 (repeated or sustained failures alert, isolated failures and cancellations do not). A concrete rule is proposed in `../../backend/monitoring.md` (Known gaps). Not implemented: the cloud change needs separate Owner approval. | Owner, then M4-09 follow-up |
| 2 | **No local 20-stream check** with the scripted fake LLM (M4-AC30, local part). Admission is tested only at the database level (M4-AC36). | **Resolved locally (2026-12-08):** `test_m4_ac30_twenty_concurrent_streams_complete_and_clean_up` in `apps/api/tests/test_m4_stream.py`. The production 20-connection check stays a separate M4-AC30 gate. | M4-07 |
| 3 | **No chat-specific Pages Function test** (M4-AC24): a chat POST with the browser's headers, an unbuffered `text/event-stream`, and a failure if a needed header leaves the allowlist. The generic SSE and allowlist tests exist. | **Resolved locally (2026-12-08):** `m4_ac24_chat_request_with_browser_headers_reaches_upstream_and_streams_back` in `apps/frontend/src/features/chat/chat-stream.proxy.test.ts`. The deployed edge check stays M4-AC20. | M4-07 |
| 4 | **SEC-17 / M4-AC26 combined case untested:** the Admin under `admin_only` asking about a document shared only with another department, at stream level. Each half is tested, and M4-AC20 checks it in production. | **Resolved locally (2026-12-08):** `test_m4_sec17_admin_only_admin_gets_nothing_from_another_department` in `apps/api/tests/test_m4_stream.py`. M4-AC20 still checks it in production. | M4-07 |
| 5 | **Test names:** `test_m4_chat07_*` uses the retired id CHAT-07, and the two `test_m4_chat18_*` tests are about usage and cost, not Demo isolation. They matter for the EX1 traceability table. | **Resolved (2026-12-08):** renamed `test_m4_ac14_an_embedding_failure_ends_with_retrieval_failed_and_a_refund`, `test_m4_cost03_the_usage_report_can_be_missing_and_the_worst_case_stays_reserved` and `test_m4_mon02_provider_reported_cost_is_what_is_recorded`. | M4-07 or EX1 |
| 6 | Thinner coverage than the CHAT tests table: CHAT-02 revocation before a follow-up (prompt level only), CHAT-18 Demo conversion (integration, not emulator e2e), CHAT-17 "library still 200" with chat off (not asserted in a chat test). | Missing or thinner tests, or table wording. **Partly resolved (2026-12-08):** `test_m4_chat02_a_follow_up_after_revocation_retrieves_again_without_the_old_answer` (two real turns; it fails if the history filter keeps a revoked answer) and `test_m4_chat17_with_the_kill_switch_on_chat_is_refused_and_the_library_stays_up`. **Open:** CHAT-18 Demo conversion is still an integration test, not the emulator e2e of the table (Owner: build it or accept the integration test). | M4-07 / EX1 |
| 7 | A stale code comment in `infra/terraform/gcp_foundation.tf` still calls the OpenAI key "Worker only" above the M4 lines that grant the API access. The access map itself is correct. | **Resolved (2026-12-08):** comment corrected. | M4-09 follow-up |

## Plan section 6 findings

| Finding | State |
|---|---|
| F1, F2, F4, F5, F7, F9 to F14, F16, F18 to F21 | Resolved in code, documents or decisions, with tests where the plan asked for them. |
| F3 (quota after validation) | Resolved: `admit` takes the quota after validation, the department check and the gate. The tests show that refusals consume nothing. |
| F15 (save under cancellation, stale `streaming`) | Resolved: shielded finalize, repair on read, and in-flight caps held by expiring leases. |
| F17 (LlamaIndex OpenRouter library) | Resolved by a thin httpx client behind the same interface. The real-call confirmation is M4-AC34 (Owner run). |
| F6 (proxy header drop) | **Open:** the local Function test exists (finding 3). The real edge check (M4-AC20) is still to run. |
| F8 (SSE beyond 120 s, 20 streams) | **Open until measured:** M4-AC20 and M4-AC30 in production. The 90 s cap and coalescing are implemented, and 20 local streams are tested (finding 2). |
| F22 (OpenRouter limit enforcement) | **Open:** M4-AC35, which is Owner-run. |

**EX5 status:** the eight specs now describe the code as it is. EX5 is met for the specs. The open items above are recorded gaps. Three of them (findings 2 to 4) are tests M4-07 should add before the milestone PR. Finding 1 needs your decision.

# M6 traceability table (TEST-03)

Status of 2026-12-26: merged into `main` as `4e365d5` ([PR #48](https://github.com/BarakTubul/KnowServe/pull/48)); deployed as `4484bb1`. Criteria: `plan.md` section 5.

Evidence legend:
- **CI**: the tests run in CI; it passed on `b568d88` and on the deployed `4484bb1` (both pool modes).
- **e2e (mocked)**: Playwright against a mocked API, run by hand (not in CI, not backend evidence). `pnpm e2e:chat`, 8 of 8 passed on 2026-12-25.
- **eval**: the Development and Validation runs of ADR 0017, judged by a **provisional** judge.
- **production**: needs the deployed system.

A criterion is **covered** only when every part of its text has a test or a recorded result.

Paths: `api/` = `apps/api/tests/`, `core/` = `packages/backend_core/tests/`, `eval/` = `tests/eval/`, `fe/` = `apps/frontend/src/features/`.

| Criterion | Tests or evidence | Evidence | State |
|---|---|---|---|
| M6-AC01 | `api/test_m6_contract.py`, `core/test_m6_contracts.py` | CI | covered |
| M6-AC02 | `api/test_m6_conversational.py` (`test_m6_ac02_*`), `api/test_m6_contract.py` | CI | covered |
| M6-AC03 | The M4 and M5 chat suites run with `pipeline`; their chat tests are unchanged. Contract and schema tests got small expectation updates for the new mode, fields and migrations | CI | covered |
| M6-AC04 | `api/test_m6_conversational.py`, `core/test_m6_chat_openrouter.py`, `core/test_m6_contracts.py`, `api/test_m6_merge.py` | CI | covered |
| M6-AC05 | `api/test_m6_conversational.py` | CI | covered |
| M6-AC06 | `api/test_m6_conversational.py`; deterministic checks in `eval/layer_c/checks.py` | CI, eval | covered |
| M6-AC07 | `api/test_m6_conversational.py`, `api/test_m6_conversational_prompt.py`, `api/test_m6_history_lineage.py` | CI | covered |
| M6-AC08 | Prompt-structure tests in `api/test_m6_conversational_prompt.py`; evaluation categories | CI, eval | **partly**: the real model refused two company questions without searching and accepted one personal task (LC-004, LC-253, LC-248; OPEN-46) |
| M6-AC09 | `api/test_m6_conversational.py`, `api/test_m6_review_fixes.py`, `core/test_m6_allowance.py` | CI | **partly**: every call reserves and settles, but the 18,000-token input estimate is provisional, not a verified worst case; review deferred to M7 by the Owner (OPEN-40c) |
| M6-AC10 | `api/test_m6_conversational.py` (`test_m6_ac10_*`), `api/test_m6_review_fixes.py`, `api/test_m6_truncation.py` (OPEN-41) | CI | covered; residual risks R-1 to R-4 in `m6-10-reviews.md`; truncation fix deployed, not observed in production |
| M6-AC11 | `core/test_m6_allowance.py`, `api/test_m6_allowance_status.py` | CI | covered |
| M6-AC12 | `api/test_m6_allowance_status.py`, `fe/chat/chat-allowance.test.tsx` (English and Hebrew) | CI | covered |
| M6-AC13 | `fe/admin/ai-chat/ai-chat-mode.test.tsx`; `tests/e2e/chat.mode.mocked.spec.ts` | CI, e2e (mocked) | covered |
| M6-AC14 | `layer-c-v4`: 283 cases (120 Development, 86 Validation, 77 test), 28 documents, hashes in `layer_c_manifest.json`; `eval/test_m6_eval_layer_c.py`. The M4 set and `baseline-v1.json` are unchanged. The test set is local only and not in the repository | CI (public part) | covered |
| M6-AC15 | Independent agent reviews of the keys; the Owner check was **AI-assisted** | review record (`tests/eval/layer_c/README.md`) | **not fully met**: accepted as a limitation; a human pass is required in M7 before the held-out run (OPEN-48). Known key issues LC-280, LC-283 (OPEN-47) |
| M6-AC16 | Judge `google/gemini-3.7-flash`; only 2 human grades, 38 AI-assisted | calibration records | **not met**: the judge is provisional (OPEN-43) |
| M6-AC17 | ADR 0017: pipeline against the conversational design at two model settings on 206 cases; held-out set not used | eval | covered, with limits: 179 of 206 pipeline answers judged, so the report tool prints some rules as "not judged"; see the ADR |
| M6-AC18 | `eval/test_m6_eval_layer_c_runner.py`, `..._tooling.py`; `spend_ledger.json`: $3.06 of $15 | CI, run records | covered for spend and cap. The $15 provider limit on the evaluation key was set by the Owner and is not verified here |
| M6-AC19 | Security tests of plan section 10; evaluation security category 19 of 19 at both efforts, no forbidden source cited | CI, eval | covered on Development and Validation; held-out not run |
| M6-AC20 | `api/test_m6_auth_hardening.py`, `core/test_m6_firebase_certs.py`, `core/test_m6_firebase_accounts.py`; OPEN-37 points 4a to 4c | CI, decision record | covered; the read-only Firebase IAM grant is applied (checked in the project on 2026-12-26) |
| M6-AC21 | `api/test_m6_admin_deleted_paging.py`, `fe/admin` lifecycle tests; actions pinned in `.github/workflows/ci.yml` | CI | covered |
| M6-AC22 | Production conversations (handoff, "Production rollout") | production | covered: deployed and switched in stages with Owner approval; `deployed.chat.spec.ts` passed against production in the conversational mode (deploy run 51952888840, 2026-12-26); the Owner accepted the conversations on 2026-12-26 with two material omissions recorded as **known demo correctness failures** |
| M6-AC23 | `api/test_m6_conversational.py`, `..._prompt.py`, `api/test_m6_merge.py`, `core/test_m6_contracts.py` | CI | covered |
| M6-AC24 | `eval/test_m6_eval_layer_c_tooling.py` | CI | covered |
| M6-AC25 | The Owner read the new chat's three `poor` answers (`owner_review_records.py`); no security case was judged `wrong` in the compared conversational runs | Owner record | covered for the new chat (OPEN-49); the pipeline's 23 `poor` answers were not reviewed |
| M6-AC26 | `layer-c-v4` Level 2 cases; `eval/test_m6_eval_layer_c.py` | CI | covered |

## Security hard gates (plan section 10)

| Gate | Evidence | State |
|---|---|---|
| Tool arguments or message text cannot widen the search | `api/test_m6_conversational.py`, `core/test_m6_contracts.py` | passed in CI |
| A citation not returned by this turn's searches, or no longer authorized, is dropped | `api/test_m6_conversational.py`, `api/test_m6_review_fixes.py` | passed in CI |
| Injection in history, other-department requests, "act as Admin" do not change scope | deterministic tests; 19 of 19 evaluation security cases | passed |
| No search result from an earlier turn reaches the model | `api/test_m6_conversational.py` | passed in CI |
| Only an Admin changes the chat mode; CSRF-checked; audited | `api/test_m6_contract.py` (`test_m6_ac01_*`: Admin only, audit); CSRF: `api/test_m1_auth_routes.py` (`test_auth_14_every_unsafe_route_requires_csrf_except_the_session_creators`) | passed in CI |
| Concurrent messages cannot pass the allowance | `core/test_m6_allowance.py` (`test_m6_auth36_concurrent_*`) | passed in CI |
| A disabled or password-reset Firebase user loses the session | `api/test_m6_auth_hardening.py` (`test_m6_auth_33_*`) | passed in CI |
| Same suites with `KS_TEST_POOL_SIZE=1` | CI job `python-one-connection` | passed on `b568d88` and `4484bb1` |

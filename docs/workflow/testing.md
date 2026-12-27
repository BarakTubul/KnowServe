# Testing strategy and traceability

**Status:** Approved process and target tooling. The target monorepo has backend, frontend and Playwright tests and a CI workflow (see "Current implementation (target tree)"); the legacy trees have no tests. The Testing & Deployment Policy (TEST-10..TEST-18 below) was approved by the user on 2026-11-06 and is adopted **incrementally**: nothing in it requires new infrastructure before the milestone that needs it.

## Requirements
| ID | Requirement |
|---|---|
| TEST-01 | Acceptance criteria produce an **early Test Plan** during milestone planning. Tests are written in parallel with the code, and the plan is updated for the edge cases actually found. |
| TEST-02 | Tests run in tiers: targeted tests while coding; cross-module integration tests at merge points; full CI tests, security tests and the relevant evaluation at the milestone PR; production smoke tests after deployment. |
| TEST-03 | The milestone **Review Package** has a requirement-to-test traceability table: requirement id, acceptance criterion, test path/type, actual CI result/evidence, positive/negative/error scenarios, uncovered gaps and quality-gate state. Critical functional, security or auth gaps block merge; non-critical gaps are shown for human decision. |
| TEST-04 | A **test impact map** is maintained manually per module and risk. There is no automatic impact engine. |
| TEST-05 | AI evaluation is progressive, per EVAL-06. Security checks are hard gates from day one (EVAL-05). |
| TEST-06 | Tooling: backend uses pytest, pytest-asyncio and HTTPX, with integration tests against **real PostgreSQL + pgvector** (not SQLite or mocks for permission SQL). Frontend uses Vitest + React Testing Library. E2E uses Playwright, staged by milestone. |
| TEST-07 | Test names or docstrings reference the requirement id they cover (for example `test_sec_02_forbidden_pdf_returns_404`). |
| TEST-08 | Every testable requirement has at least one positive test, and a negative or error test where applicable, listed in its spec's "Required tests" table. |
| TEST-09 | External providers (QStash, R2, OpenRouter, OpenAI embeddings, Firebase token verification) are faked in unit and integration tests. Real-provider calls happen only in deployment smoke tests and opt-in real-model eval runs. |

## Test levels used in specs
| Level | Meaning |
|---|---|
| unit | one function or class; dependencies faked |
| component | one React component/page with mocked API (Vitest + RTL) |
| integration | API/Worker via HTTPX against a real Postgres+pgvector; external providers faked |
| e2e | Playwright against the local Compose stack or a deployment smoke |
| eval | evaluation harness case (`../cross-cutting/evaluation.md`) |
| review / spike report | documented evidence, not automated |

## Testing and deployment policy (approved 2026-11-06)
This section is the policy. It sits on top of TEST-01..09 and does not replace them. Each row is a rule for how we work, not a claim that the tooling already exists; the sections after it say what exists.

### Merge gate (risk-based)
| ID | Requirement |
|---|---|
| TEST-10 | Every relevant PR passes the basic CI checks (the `ci-required` aggregate, `../contracts/ci-and-branch-protection.md`). On top of that, the PR adds or runs the tests its actual risk calls for: a schema change needs a migration test, an API contract change needs the OpenAPI drift check and contract tests, a UI flow change needs component tests and, if it touches a core flow, the E2E smoke. Changes to authorization, sessions, CSRF, secrets handling or document access need targeted positive **and** negative tests (the SEC-xx hard gates) before merge. Evidence that is still valid is reused: do not re-run or re-prove a check when the code it covered has not changed (cite the earlier run in the handoff). |

### Unit and integration tests
| ID | Requirement |
|---|---|
| TEST-11 | Unit tests cover isolated logic with dependencies faked. Database integration tests run against PostgreSQL + pgvector in Docker (local Compose `db`, CI service container), never SQLite or mocks for permission SQL (TEST-06). The Docker image tracks the production major version where practical; a known difference is recorded, not hidden (see "Deployment today vs the policy"). Migrations run on the local Docker database (`alembic upgrade head`, plus downgrade or forward-fix reasoning for rollback-sensitive ones) before they are applied anywhere in the cloud. Neon is used for tests only when provider-specific behavior, configuration or compatibility must be validated (for example pooled vs direct URLs, extension versions), and each such run is recorded as spike or release evidence. |

**Connection pool (added 2026-12-14).** The shared `engine` fixture uses SQLAlchemy's NullPool: every session opens its own connection, so a request that holds one connection while asking for a second never waits. Production uses a real pool (5 plus 10 overflow per instance, 30 s wait). `KS_TEST_POOL_SIZE=N` runs the suite on a real pool of N connections with no overflow and a 3 s wait (`conftest.py`, `_test_engine`). With `KS_TEST_POOL_SIZE=1`, any route that holds its request session while opening another session from the same pool times out instead of passing. The M4-AC30 production run found exactly that in the Admin status stream (`admin/events.py`); the stream tests in `test_m3_admin_manage.py` fail on the old code in this mode and pass on the fix. Tests that open several sessions on purpose (the concurrency tests) need a larger N or the default mode. First full scan (2026-12-14): 204 of 717 API tests failed on a one-connection pool, all from one pattern, a request session that kept the connection of an earlier read while other code took a second one. Fixed in `auth/deps.py` (the session lookup ends its transaction), `admin/document_views.py` (job status is read on the caller's session), `admin/manage.py` (the retry route releases before `retry_job`) and `chat/stream.py` (admission releases before the lease is taken). After the fixes: 721 passed and 2 failed, both needing two connections by design (since 2026-12-15 they carry the `needs_two_connections` marker and skip themselves when `KS_TEST_POOL_SIZE` is below 2, and CI runs the API tests in this mode as `python-one-connection`): `test_m4_ac12_a_conversion_holding_the_row_lock_wins_against_the_cleanup` holds a row lock in its own session while the cleanup runs, and `test_m4_ac06_the_cap_runs_from_admission_so_slow_work_after_it_times_out` queries the session it wraps just before the lease release takes its own connection.

### External services
| ID | Requirement |
|---|---|
| TEST-12 | External services (QStash, R2, OpenRouter, OpenAI embeddings, Resend, Neon) are mocked in fast unit tests. Local integration flows use controlled substitutes where useful (for example the simulated queue `QStashSim` and signed test deliveries). Real-service tests run only when a change affects that service's behavior. They are not required for every PR or deployment. When a change does require one, it is completed **before** the release or operation that depends on it, and its evidence goes in the handoff. This refines TEST-09: real-provider calls stay out of PR gating. |

### End-to-end
| ID | Requirement |
|---|---|
| TEST-13 | Keep a small, stable Playwright smoke suite and grow it by risk and by what is implemented. Target core flows: authentication, document authorization, the document library and RAG chat. A flow joins the smoke suite in the milestone that implements it. RAG answer quality is not an E2E concern: it is validated through the evaluation strategy (`../cross-cutting/evaluation.md`). A full E2E run is not required for a minor change. |

### RAG quality changes
| ID | Requirement |
|---|---|
| TEST-19 | Material changes that may affect RAG quality need a targeted regression comparison against an established benchmark baseline before approval. Examples: an embedding model change, a chunk size or overlap change, a retrieval threshold or ranking change, a chat model change, a prompt change that materially affects answers. (1) The baseline is versioned and built from representative, verified evaluation data (`../cross-cutting/evaluation.md`, EVAL-11). (2) The proposed change runs under equivalent conditions: same dataset and corpus versions, only the changed component differs. (3) The metrics relevant to the changed component are measured. (4) The report states regressions, improvements, cost and latency trade-offs. (5) The Owner approves any accepted material quality regression and any change to the established architecture. Unrelated benchmarks are not rerun for every small change. M4 creates the first baseline (`../milestones/M4/plan.md` section 10.1). M6 owns the comprehensive evaluation and final optimization. Real-provider runs stay out of PR gating (TEST-09, TEST-12). |

### Deployment
| ID | Requirement |
|---|---|
| TEST-14 | Ordinary changes deploy automatically after a successful merge to `main`. Sensitive production operations need explicit human approval first: production database migrations, and infrastructure or security configuration changes (Workload Identity, IAM, secrets wiring, proxy/CORS/CSRF settings, Terraform apply). The existing GitHub `production` Environment approval and the restricted Workload Identity Federation trust (one repository, `refs/heads/main`, `deploy.yml`, the named environment) stay as they are. A dependent deployment (for example an API or Worker roll that needs a new migration, or a frontend deploy that needs a new API) must not bypass an approval gate its prerequisite needs: it runs in the same approved run or `needs` the approved job. There is no dedicated staging environment at this stage (INFRA-01, ADR 0003). **Not yet in effect:** see "Deployment today vs the policy" and OPEN-27. |
| TEST-15 | After each deployment, run lightweight, non-destructive smoke checks: service health (Pages proxy status, Worker readiness, direct-API denial) plus the functionality the release changed. No destructive writes, no bulk data, and no expensive or unnecessary external calls (no LLM or embedding call just to check health). |

### Failure and recovery
| ID | Requirement |
|---|---|
| TEST-16 | Recovery is a controlled, human-driven rollback, not automatic rollback machinery. For Cloud Run, route traffic back to an existing healthy revision when it is compatible with the current database schema (INFRA-05). Database rollback is decided separately from application rollback. Prefer backward-compatible migrations (expand first, contract in a later release) so the previous revision keeps working against the new schema. Before any rollback, check data integrity and compatibility; a rollback-incompatible migration is called out explicitly in its PR (INFRA-05). |

### Responsibilities and adoption
| ID | Requirement |
|---|---|
| TEST-17 | **Claude Code:** implementation and authorized local testing. **GitHub Actions:** automated checks and the configured deployment gates. **Human owner:** authorizes sensitive production and cloud operations. No unauthorized cloud mutations, secret access or production changes (AGENTS.md hard limits). |
| TEST-18 | Incremental adoption. The full testing infrastructure is not built up front. Each milestone adds the tests and tooling it needs. A milestone's Definition of Done includes: its acceptance criteria have the evidence the policy asks for (TEST-03 table), the risk-based tests of TEST-10 ran, security hard gates passed, and any policy-required real-service test or migration check is recorded. Review is targeted at integration points and the milestone PR. No extra PRs, frameworks or validation layers are added for their own sake. |

## Current implementation (target tree), from repository evidence
Read from the repository on 2026-11-06, updated for M4 on 2026-12-08 (M4-EX5 audit). Nothing was re-run for this document; "Evidence" points to recorded results.

| Capability | State | Evidence |
|---|---|---|
| Backend tests | Implemented: tests in `apps/api/tests`, `apps/worker/tests` and `packages/backend_core/tests`, run with `uv run pytest` against a real pgvector database | `ci.yml` job `python`; `../milestones/M0/test-plan.md` evidence table |
| Frontend tests | Implemented: Vitest via `pnpm -r test` | `ci.yml` job `frontend` |
| E2E | Partial: `tests/e2e/smoke.spec.ts`, `smoke.mocked.spec.ts`, `proxy.spec.ts`, `deployed.library.spec.ts`, and one spec per area against fake APIs, each with its own config and script: `auth.flows.spec.ts` (`e2e:auth`, optional real API plus Firebase Auth Emulator), `library.mocked.spec.ts` (`e2e:library`), `admin.mocked.spec.ts` (`e2e:admin`), `chat.mocked.spec.ts` (`e2e:chat`), and `trial.admin.spec.ts` (`e2e:trial`, a local real-API trial of the Admin flows). The smoke runs in the deploy workflow against the deployed URL. `ci.yml` does not run Playwright. The mocked smoke, library, admin and chat specs run in the separate, non-blocking `e2e-mocked.yml` (pull requests and pushes to `main` that touch the frontend, E2E, seed data or pnpm files); `ci-required` does not depend on it. No spec runs chat against the real API | `.github/workflows/e2e-mocked.yml`; `deploy.yml` last step; `tests/e2e/README.md`; `apps/frontend/package.json` |
| CI | Implemented and run on GitHub: format, lint, pyright, pytest, OpenAPI drift, frontend, docker build with a container start and health check, terraform validate, gitleaks, one `ci-required` check | `ci.yml`; test plan AC07 |
| Branch protection | Implemented: PR and `ci-required` (strict) required, applies to administrators | test plan AC07 (verified live 2026-11-06) |
| Deployment | Implemented as **manual** `workflow_dispatch` from `main`: gate (`ci-required` on the same commit), GitHub Environment approval, WIF login, image build and push by digest, Cloud Run roll, Pages deploy, smoke checks. The workflow targets `production` since PR #27; the recorded positive and negative runs (M0-AC08) used the earlier `spike` environment | `deploy.yml`; test plan AC08; `../contracts/ci-and-branch-protection.md` |
| Post-deploy smoke | Implemented: Pages proxy `/api/v1/status`, direct API 403, Worker `/health/ready`, Playwright smoke. On one Demo session the smoke checks department isolation and refused requests (anonymous, non-Admin, missing or wrong CSRF token, foreign origin) before chat; it needs the seeded documents (`tests/e2e/support/permission-checks.ts`). Run locally only so far, not yet against production | `deploy.yml` |
| Migrations | Local and CI migration tests exist for `0001` to `0005` (`0005_m4_chat`: `test_m4_migration_0005_upgrades_over_m3_data_and_downgrades_cleanly`). `deploy.yml` runs migrations through the Cloud Run job `knowserve-migrate` before rolling the API and Worker; the deployer reads no database credential. The job has run in production for `0003` and `0004` (M2 and M3 handoffs). `0005` has not run in production yet (plan 12.2 step 7) | `deploy.yml`; `infra/terraform/gcp_migration_job.tf`; `../milestones/M3/handoff.md` |
| Rollback | Written down, not exercised: `../architecture/rollback.md` (M2-RB, Cloud Run revision rollback; application and database rollback are separate decisions). Exercising it once is M6-03 (TEST-16) | `../architecture/rollback.md` |
| RAG evaluation | Partial: layer A (deterministic, fake embeddings, scripted fake LLM) is in `tests/eval/` and runs in the normal `uv run pytest` of `ci.yml` (markers `m4`, `eval`). All 23 samples run, including the eight chat cases (LA-16 to LA-23) on the real prompt builder, citation validator and stream route; the pending registry in `tests/eval/PENDING.md` is empty. Layer A is a deterministic, mandatory correctness and security suite: its pass or fail gates are permissions, isolation, API behavior, errors, stream lifecycle, citation identifier validation and history filtering. Recall@K, precision@K and MRR are diagnostics only. The fake model proves mechanics, not semantic answer quality, faithfulness, abstention, real-model injection resistance or conflict handling; those belong to layer B. Verdict classes are `hard_fail`, `regression_review` and `diagnostic` (`../cross-cutting/evaluation.md`). Layer B (real embeddings, opt-in, not PR-gated) has the 68-question set with verified ground truth, the threshold sweep and chunk-size comparison, the comparison tool and the first verified baseline `tests/eval/layer_b/baselines/baseline-v1.json` (ADR 0014, accepted 2026-12-08), plus a human-reviewed real-model answer sample (OPEN-33) | `../cross-cutting/evaluation.md`; `tests/eval/` |
| Real-service tests | Only the M0 spike runs (QStash, Neon), recorded in the test plan | test plan evidence table |

## Deployment today vs the policy
- **Automatic deploy.** The policy says ordinary changes deploy after merge. Today they do not: `deploy.yml` runs only by manual dispatch, and the `push: main` trigger was disabled on purpose (security review M2). Enabling it is a separate decision that needs the user's approval (OPEN-27). Until then the manual, approved dispatch is the only deploy path.
- **Approval model.** The `production` Environment has a required reviewer, so as configured every run waits for approval, including ordinary ones. The user decided on 2026-11-13 to keep one approved `deploy` job with one click, where each rollout, Pages and smoke step runs only if the migration (or the step before it) succeeded. Automatic `push: main` deploy stays out of scope.
- **PostgreSQL version.** CI and Compose use `pgvector/pgvector:0.8.6-pg18` since M2-PG (ADR 0002, OPEN-28 Q11), matching the Neon database verified in the M0 spike (PostgreSQL 18.6, pgvector 0.8.6, test plan AC03). Neon-only behavior stays release evidence (TEST-11). Before M2-PG the images were `pg16`.

## Gaps for the current and next milestone
M4 (RAG chat), as of 2026-12-08. The M1 items that were listed here are closed by the M1 to M3 handoffs, except the auto-deploy decision (item 4).
1. **Real-provider and deployed chat evidence.** The recorded real-model run of M4-AC34, the Admin-only deployed check (M4-AC20), the cost measurement (M4-AC21) and the production 20-connection check (M4-AC30) are not done. They are Owner-run, and each needs its own approval.
2. **Tests found missing by the M4-EX5 audit, added locally on 2026-12-08.** They do not replace the deployed checks in item 1:
   - M4-AC30, local part: `test_m4_ac30_twenty_concurrent_streams_complete_and_clean_up` (`apps/api/tests/test_m4_stream.py`). Twenty streams on the scripted fake LLM all finish; a 21st user gets `CHAT_BUSY`; no database connection is held while the streams wait on the model; and no lease is left afterwards;
   - M4-AC24: `m4_ac24_chat_request_with_browser_headers_reaches_upstream_and_streams_back` (`apps/frontend/src/features/chat/chat-stream.proxy.test.ts`). The request is built by the real chat client and passed through the Pages Function with browser headers. Every client header must arrive upstream, and the event stream must come back unbuffered;
   - SEC-17 with M4-AC26: `test_m4_sec17_admin_only_admin_gets_nothing_from_another_department` (`apps/api/tests/test_m4_stream.py`).
3. **E2E placement.** The mocked Playwright specs, chat included, are run locally and before the milestone PR, not by `ci.yml` (TEST-13); `e2e-mocked.yml` also runs them without blocking, to measure reliability. Making them required is a separate decision. Chat joins the deployed smoke only after the Owner moves production to `enabled`. The Owner confirmed this deferral on 2026-12-12; the deployed `admin_only` checks are M4-AC20, and the non-chat smoke specs stay as they are. Local run of 2026-12-12: chat 7, admin 4, library 4, mocked smoke 2 and auth 8 (with the CHAT-18 conversion test), all passed.
4. **Auto-deploy decision.** OPEN-27, together with OPEN-22, before the deploy trigger changes.

## Overlap with OPEN-22 (CI/CD efficiency and change policy)
OPEN-22 was decided by the user on 2026-11-13 (docs-only PRs skip the five heavy jobs, `m0/**` trigger dropped). See `contracts/ci-and-branch-protection.md`.
- TEST-10 (risk-based gate, reuse valid evidence) fits OPEN-22(b): a docs-only PR may need only the quick jobs. Any such narrowing must keep `ci-required` failing on failed or cancelled jobs, and the deploy gate must still see `success` on the deployed commit.
- OPEN-22(a) drops the `m0/**` push trigger. TEST-10 assumes a PR-run check, so the two are consistent.
- TEST-14 depends on the same CI triggers and on `ci-required` semantics. Any change to either goes to the user, as OPEN-22 already says for branch protection.
- Branch protection is unchanged: the required check stays `ci-required`.

## Current implementation (LEGACY)
- There are no backend or frontend tests. A `tests/` tree existed earlier in git history and was deleted.
- `pytest-asyncio` is configured in `pytest.ini` but is not in `requirements.txt`.
- The frontend has no test runner, only `npm run lint`.

## Related docs
`agent-workflow.md`, `../cross-cutting/evaluation.md`, `../architecture/infrastructure.md` (INFRA-04/05), `../contracts/ci-and-branch-protection.md`, `../milestones/M0/plan.md`, `../milestones/M1/plan.md`, `../open-decisions.md` (OPEN-22, OPEN-27), `../README.md`

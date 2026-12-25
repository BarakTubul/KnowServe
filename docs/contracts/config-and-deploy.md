# Configuration and deployment interface (M0)

Requirements: ARCH-12, INFRA-01, INFRA-04..07, STACK-35, STACK-36.

## Configuration keys
All keys use the `KS_` prefix, are read by `knowserve_core.settings.Settings`, and appear in `.env.example` with placeholders. `.env` is git-ignored. Local test secrets contain `local-only` and `not-a-secret` so they cannot be mistaken for real ones.

| Key | Used by | Notes |
|---|---|---|
| `KS_ENV` | all | `local`, `ci` or `production` |
| `KS_LOG_LEVEL` | all | default `INFO` |
| `KS_DATABASE_URL` | API, Worker, migrations | `postgresql+asyncpg://…`. A plain `postgresql://…?sslmode=require&channel_binding=require` URL (Neon style) is normalized automatically (`sslmode`→`ssl`, `channel_binding` dropped). Use Neon's **direct** host for migrations and the **pooled** (`-pooler`) host for API/Worker runtime; the engine then disables asyncpg's prepared-statement cache. Only `KS_`-prefixed keys are read: plain `DATABASE_URL` / `DATABASE_URL_POOLED` in a local `.env` are ignored until copied into `KS_DATABASE_URL`. |
| `KS_TEST_DATABASE_URL` | tests only | disposable database whose schema is dropped and recreated |
| `KS_API_ALLOWED_ORIGINS` | API | comma-separated explicit origins; in production the single `pages.dev` app origin (used by the Origin check) |
| `KS_PROXY_SHARED_SECRET` | API | secret shared with the Pages Function; required when `KS_ENV=production`; when set the API rejects requests without `X-KS-Proxy-Secret` except `/health/*` (`proxy.md`) |
| `KS_ENABLE_SPIKE_ENDPOINTS` | API | default `false` (M0-08 only) |
| `KS_QSTASH_URL`, `KS_QSTASH_TOKEN` | API, Worker (publish) | token is a secret. The URL is region specific (EU: `https://qstash-eu-central-1.upstash.io`); the default is the US endpoint and rejects EU tokens. Upstash console names `QSTASH_*` are not read: copy them into the `KS_` keys. |
| `KS_QSTASH_CURRENT_SIGNING_KEY`, `KS_QSTASH_NEXT_SIGNING_KEY` | Worker (verify) | secrets |
| `KS_WORKER_PUBLIC_URL` | publisher | destination QStash calls, path `/internal/jobs/run` is appended |
| `KS_ENABLE_RECOVERY_DISPATCHER` | Worker | default `false`: `/internal/outbox/dispatch` is not mounted (404). Optional scheduled recovery only; not required in M0 |
| `KS_DISPATCHER_OIDC_AUDIENCE`, `KS_DISPATCHER_OIDC_SERVICE_ACCOUNT` | Worker | production dispatcher authentication; required **only** when `KS_ENABLE_RECOVERY_DISPATCHER=true`. No longer required for the Worker to start in production |
| `KS_DISPATCHER_LOCAL_TOKEN` | Worker | local/ci only; the settings validator rejects it when `KS_ENV=production` |
| `KS_OUTBOX_LEASE_SECONDS`, `KS_OUTBOX_BATCH_SIZE`, `KS_JOB_LEASE_SECONDS` | Worker/core | defaults 60 / 20 / 120 (`KS_OUTBOX_BATCH_SIZE` matters only for the optional batch dispatcher) |
| `KS_JOB_MAX_ATTEMPTS` | Worker | default `4` total processing attempts; the job is then `failed` (ING-16). Reconciliation with QStash retry behaviour is UNVERIFIED |
| `KS_STUCK_AFTER_SECONDS` | API/core | default `2400` (above QStash's longest default retry gap, about 1808 s, measured live): a published `queued` job with no activity for longer than this is `queued_stuck` |
| `KS_PUBLISH_GRACE_SECONDS` | API/core | default `120`: a `pending` outbox row without error older than this is `unpublished_stuck` |
| `KS_PUBLISH_TIMEOUT_SECONDS` | API/Worker | default `5`: bound on one QStash publish; a timeout is recorded as `delivery unconfirmed` and the row stays retryable |
| `KS_JOB_HANDLER_TIMEOUT_SECONDS` | Worker | default `240` (was 90 before M3): a handler that runs longer counts as a failed attempt. Keep it below the Worker's Cloud Run request timeout (300 s). The lease heartbeat (M3-00a) keeps a running job claimed, so it no longer has to stay below `KS_JOB_LEASE_SECONDS` |
| `KS_ENABLE_SPIKE_JOB_OPS` | API | default `false`. Mounts the spike-only operator routes `/internal/spike/jobs` only when `KS_SPIKE_OPERATOR_EMAILS` and `KS_SPIKE_OIDC_AUDIENCE` are also set; otherwise 404 |
| `KS_SPIKE_OPERATOR_EMAILS` | API | comma list of the identities allowed on the operator routes (non-secret). In the spike this is the operator **service account** `ks-spike-operator@<project>.iam.gserviceaccount.com` (Terraform sets it), never a human account |
| `KS_SPIKE_OIDC_AUDIENCE` | API | audience the operator's Google OIDC ID token must carry (Terraform sets it to the API origin). Human accounts mint it by impersonating the operator service account (`jobs-outbox.md`) |
| `KS_ENABLE_SPIKE_FAILURE_HOOKS` | API | default `false`; test-only `skip_publish` and job types `always_fail` and `fail_then_ok`, additionally require `KS_ENABLE_SPIKE_JOB_OPS=true`. Set only in the isolated spike environment |
| `KS_FIREBASE_PROJECT_ID` | API | Firebase project id the ID token audience must match (the permanent production project). Required by the API when `KS_ENV=production`. Locally `demo-knowserve`. Not a secret. |
| `KS_FIREBASE_AUTH_EMULATOR_HOST` | API | local/ci only, for example `localhost:9099`; the settings validator refuses it when `KS_ENV=production` |
| `KS_SESSION_COOKIE_NAME` | API | default `ks_session` |
| `KS_SESSION_TTL_SECONDS` | API | default `86400` (24 h, absolute, every session kind; OPEN-25) |
| `KS_AUTH_MAX_AGE_SECONDS` | API | default `300`; a sign-in older than this cannot start a session (ADR 0004) |
| `KS_DEMO_RETENTION_SECONDS` | API, Worker | default `172800` (48 h from Demo creation; AUTH-35) |
| `KS_DEMO_CLEANUP_BATCH_SIZE` | Worker | default `500` rows per cleanup batch |
| `KS_IP_HASH_PEPPER` | API | secret (Secret Manager in production), at least 16 characters; the pepper of the HMAC-SHA256 that turns the client address into the Demo rate-limit key `demo:client:<hex>` (SEC-18, OPEN-28 Q9). Required when `KS_ENV=production`: the API refuses to start without it (the Worker does not read it). Optional elsewhere: a random per-process pepper is used, so local keys do not survive a restart. Counter rows live for their window plus 15 minutes (`EXPIRY_GRACE_SECONDS`) and are deleted by the next Demo hit. Changing it only resets the current windows. Wire it in Terraform and Secret Manager before rolling out the image |
| `KS_DEMO_START_LIMIT`, `KS_DEMO_START_WINDOW_SECONDS` | API | defaults `5` per `3600` s per client (keyed hash of the address) |
| `KS_QUOTA_DEMO_DAILY`, `KS_QUOTA_REGISTERED_DAILY`, `KS_QUOTA_ADMIN_DAILY` | API | defaults `20`, `100`, `100` AI questions per UTC day per user (AUTH-36; applied to chat in M4) |
| `KS_AI_GLOBAL_DAILY_QUOTA`, `KS_AI_KILL_SWITCH` | API | default `100` questions per UTC day across KnowServe and `false`; an operational usage guard, not a spending cap (OPEN-26 N1) |
| `KS_ADMIN_FIREBASE_UID`, `KS_ADMIN_EMAIL` | provisioning command | the one Admin (AUTH-04); neither is a secret; used only by the idempotent provisioning command |
| `KS_OBJECT_STORE`, `KS_OBJECT_STORE_PATH` | API and Worker (M3) | `filesystem` (default, local), `fake` (tests) or `r2` (production). `fake` and `filesystem` are refused by the store factory when `KS_ENV=production` (Q6). `KS_OBJECT_STORE_PATH` is the filesystem root, default `.local/objects`. In production the API refuses to start unless `KS_OBJECT_STORE=r2` and all four `KS_R2_*` keys are set (ADR 0007, M2-03); set them before rolling out the M2 image |
| `KS_R2_ENDPOINT`, `KS_R2_BUCKET` | API | R2 S3 endpoint and bucket; not secrets. Used by `R2ObjectStore` (M2-03) |
| `KS_R2_ACCESS_KEY_ID`, `KS_R2_SECRET_ACCESS_KEY` | API, Worker (M3) | secrets, Secret Manager only; values never enter the repo or Terraform state. From M3 the two services use different tokens under the same names (OPEN-31 D6): the API's allows read, write and delete; the Worker's is read only. Both are bucket-scoped and created by the Owner in Cloudflare. Terraform creates the secret containers and the per-service access bindings only. The seed job writes objects, so it uses the API's secrets |
| `KS_DOCUMENTS_PAGE_DEFAULT`, `KS_DOCUMENTS_PAGE_MAX` | API | library page size, defaults `20` and `50` (Q3). The route stub currently fixes the same constants |
| `KS_UPLOADS_ENABLED` | API | default `true`. When `false`, the routes that produce uploads (upload, replace, ZIP preview and confirm) answer 503 `UPLOADS_DISABLED`; reads, access changes, delete and retry keep working and running jobs continue (OPEN-31 D14). No Admin UI for it |
| `KS_UPLOAD_MAX_PDF_BYTES`, `KS_UPLOAD_MAX_PDF_PAGES` | API (bytes), Worker (pages) | defaults 20 MiB and 300 (OPEN-31 D1). The Cloud Run request limit is 32 MiB and multipart adds overhead; the real limit through the Pages proxy and Cloud Run is checked once in M3-AC22 |
| `KS_UPLOAD_MAX_ZIP_BYTES`, `KS_UPLOAD_MAX_ZIP_FILES`, `KS_UPLOAD_MAX_ZIP_UNCOMPRESSED_BYTES`, `KS_UPLOAD_MAX_ZIP_RATIO`, `KS_UPLOAD_MAX_MANIFEST_BYTES` | API | defaults 25 MiB, 20 PDFs, 100 MiB, ratio 20 to 1 per entry, 256 KiB. The compressed size must not exceed the uncompressed total |
| `KS_UPLOAD_MAX_IN_FLIGHT`, `KS_UPLOAD_MAX_PER_DAY` | API | defaults 10 documents `queued` or `processing` at once and 50 new documents per UTC day (429 `UPLOAD_BACKLOG_FULL`, `DAILY_UPLOAD_LIMIT`) |
| `KS_CHUNK_SIZE_TOKENS`, `KS_CHUNK_OVERLAP_TOKENS` | Worker | defaults 512 and 64 (ING-02); the overlap must be smaller than the size. Tunable under OPEN-03 |
| `KS_EMBEDDING_PROVIDER` | Worker | `openai` (default) or `fake` (deterministic, local and tests). `fake` is refused when `KS_ENV=production`, like the fake object store. The API does not need it or the key |
| `KS_EMBEDDING_MODEL`, `KS_EMBEDDING_DIMENSIONS`, `KS_EMBEDDING_BATCH_SIZE`, `KS_EMBEDDING_TIMEOUT_SECONDS` | Worker | defaults `text-embedding-3-small`, 1536, 64 and 30. The dimension must equal the width of `document_chunks.embedding`; another width needs a new migration and a re-embed |
| `KS_OPENAI_API_KEY` | Worker | secret, Secret Manager only, in a dedicated OpenAI project with a monthly budget (OPEN-31 D3). Required when the provider is `openai` and the Worker builds it |
| `KS_PDF_EXTRACTION_TIMEOUT_SECONDS` | Worker | default 120 (measured 34 s for 300 pages on a fast machine, `docs/milestones/M3/measurements.md`). Hard limit for the child process that extracts text (OPEN-31 D11) |
| `KS_SSE_KEEPALIVE_SECONDS`, `KS_SSE_MAX_SECONDS` | API | defaults 15 and 120 for the Admin status stream |
| `KS_LLM_PROVIDER` | API (M4) | `openrouter` (default) or `fake` (scripted, local and tests). `fake` is refused when `KS_ENV=production`. The OpenRouter client itself is built in M4-03b; until then `openrouter` fails at construction |
| `KS_OPENROUTER_API_KEY`, `KS_OPENROUTER_BASE_URL` | API (M4) | the key is a secret, Secret Manager only, in a dedicated OpenRouter account with prepaid credit and no auto top-up (ADR 0013, OPEN-32). The base URL defaults to `https://openrouter.ai/api/v1` |
| `KS_CHAT_MODEL`, `KS_CHAT_REASONING_EFFORT`, `KS_CHAT_MAX_OUTPUT_TOKENS` | API (M4) | defaults `openai/gpt-6-luna`, `none` and 700 (ADR 0013, Owner-approved). There is no automatic fallback to another model or provider |
| `KS_CHAT_MAX_QUESTION_CHARS`, `KS_CHAT_HISTORY_MESSAGES` | API (M4) | defaults 2000 (also the schema maximum; a larger value is refused at start) and 6 earlier messages in the prompt |
| `KS_CHAT_MAX_STREAM_SECONDS`, `KS_CHAT_FIRST_TOKEN_TIMEOUT_SECONDS`, `KS_CHAT_KEEPALIVE_SECONDS`, `KS_CHAT_REVALIDATE_SECONDS` | API (M4) | defaults 90, 20, 15 and 3. The last three must each be below the stream cap. The cap stays under the Cloud Run request timeout and the proxy limit (`proxy.md`) |
| `KS_CHAT_STOP_POLL_SECONDS` | API (M4 follow-up) | default 1. How often a running stream reads `chat_messages.stop_requested_at` for a Stop request (CHAT-12). One small read per stream per period |
| `KS_LIFECYCLE_GRACE_DAYS` | API and Worker (M5) | default 7 (1 to 90). Days a deleted document can be restored and a replaced revision rolled back; after that the lifecycle sweep removes them |
| `KS_LIFECYCLE_SWEEP_BATCH` | Worker (M5) | default 50 (1 to 500). Items the nightly lifecycle sweep removes per run |
| `KS_CHAT_MAX_IN_FLIGHT_GLOBAL`, `KS_CHAT_LEASE_GRACE_SECONDS` | API (M4) | defaults 20 and 30. At most 20 answers stream at once, and one per user (fixed by the schema, not a setting). A stream lease lasts the stream cap plus the grace (120 s by default), so a crashed instance gives its slot back by itself (ADR 0015, M4-AC36) |
| `KS_RETRIEVAL_TOP_K`, `KS_RETRIEVAL_MIN_SIMILARITY` | API (M4) | defaults 5 and 0.30. **0.30 is the M4 value approved by the Owner in ADR 0014 (2026-12-08)**, chosen from the benchmark for its safety margin and not claimed optimal. The final values are M6 (OPEN-03) |
| `KS_AI_DAILY_BUDGET_USD` | API (M4) | default 0.20 USD per UTC day, reserved atomically before each model call and reconciled afterwards (ADR 0015, COST-03) |
| `KS_CHAT_CONVERSATIONAL_HISTORY_MESSAGES`, `KS_CHAT_MAX_SEARCHES_PER_ANSWER`, `KS_CHAT_CONVERSATIONAL_WORST_CASE_INPUT_TOKENS` | API (M6) | defaults 10 earlier messages (answers only), 2 searches per answer (0 to 5), 18000 input tokens assumed for the cost hold before each model call (a provisional estimate, not a limit on the model input; OPEN-40). Used only by the conversational design (chat mode, `docs/contracts/chat-api.md`) |
| `KS_CHAT_CONVERSATIONAL_REASONING_EFFORT` | API (M6) | default `none`. The conversational chat's own reasoning effort. `KS_CHAT_REASONING_EFFORT` applies to the pipeline only, so selecting an effort for the new chat never changes the pipeline or a rollback to it. ADR 0017 provisionally selects `low`; it is not set anywhere yet |
| `KS_ALLOWANCE_DEMO_DAILY_USD`, `KS_ALLOWANCE_REGISTERED_DAILY_USD`, `KS_ALLOWANCE_ADMIN_DAILY_USD`, `KS_CHAT_DAILY_MESSAGE_CAP` | API (M6) | defaults 0.01, 0.05, 0.10 USD per user per UTC day and 200 messages per user per UTC day (AUTH-36 revised, M6 decision 9). Example values until M6-07; the conversational design only |
| `KS_CHAT_PRICE_INPUT_USD_PER_MTOK`, `KS_CHAT_PRICE_OUTPUT_USD_PER_MTOK` | API (M4) | defaults 0.10 and 0.50 USD per million tokens, the public price of the chosen model on the date of ADR 0013. Used for the reservation and the recorded estimate; update them when the model or its price changes |
| `VITE_FIREBASE_API_KEY`, `VITE_FIREBASE_AUTH_DOMAIN`, `VITE_FIREBASE_PROJECT_ID`, `VITE_FIREBASE_AUTH_EMULATOR_URL` | Frontend | public Firebase web config (not secrets, build-time); the emulator URL only in local/e2e builds |
| `VITE_API_BASE_URL` | Frontend | optional; defaults to `/api` (same-origin proxy); no secrets in `VITE_*` |

Production values come from Google Secret Manager through per-service service accounts. Terraform creates secret *containers* and access bindings only; values are entered by the user and never enter Terraform state.

## Local conventions
- Python: `uv sync --frozen`, `uv run ruff format --check .`, `uv run ruff check .`, `uv run pyright`, `uv run pytest`.
- Frontend: `pnpm install --frozen-lockfile`, then `pnpm -r lint`, `pnpm -r typecheck`, `pnpm -r test`, `pnpm -r build`.
- Database for tests and local runs: `docker compose up -d db` (host port 5433, local-only credentials). The full stack: `docker compose up --build`.
- Ports: frontend 5173, API 8000, Worker 8001, database 5433.
- Lockfiles `uv.lock` and `pnpm-lock.yaml` are committed. Dependency additions are announced to the Owner, who re-locks at integration.

## Deployment interface
| Item | Value |
|---|---|
| Images | `api` built from `apps/api/Dockerfile`, `worker` from `apps/worker/Dockerfile`; build context is the repository root; both run as non-root and listen on `$PORT` (default 8000 / 8001) |
| Cloud Run services | `knowserve-api`, `knowserve-worker` (region `europe-west1`; min instances 0, max instances 2 each) |
| Migrations | run by the deploy workflow with `alembic -c packages/backend_core/alembic.ini upgrade head` before traffic shifts; never at service start |
| Health | liveness `/health/live`, readiness `/health/ready` on both services |
| Smoke entry points | `GET <pages-url>/api/v1/status` (through the proxy), a direct `GET <api>/v1/status` that must return 403, `GET <worker>/health/ready`, and the Playwright deployed specs in `tests/e2e/` |
| Secrets | mounted from Secret Manager as env vars named exactly as the keys above |
| Frontend | static build of `apps/frontend` plus its Pages Function (`functions/`, `_routes.json`) deployed with wrangler to Cloudflare Pages; Pages project `knowserve-m0-spike` (origin `https://knowserve-m0-spike.pages.dev`; the first apply must confirm the real pages.dev host equals `api_allowed_origins[0]`), Pages variable `API_ORIGIN` and Pages secret `PROXY_SHARED_SECRET` (`proxy.md`) |

No cloud resource is created or changed by any file in this repository until the user authorizes it (M0 plan, approvals A3/A4).

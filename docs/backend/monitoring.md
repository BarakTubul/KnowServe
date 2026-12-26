# Backend observability, audit and usage accounting

**Status:** Target spec (M0 logging foundation; M1 audit; M3 alerts; M4 usage accounting). **Implemented on the target tree** (see "Current implementation (target)", audited for M4-EX5 on 2026-12-08). The legacy code (`print`, a placeholder `/monitor` route) is not migrated.

## Purpose
Structured logs, correlation ids, audit events, basic metrics and AI usage records. There is no Sentry or full distributed tracing (STACK-X).

## Target requirements
| ID | Requirement | Milestone |
|---|---|---|
| MON-02 | AI usage is recorded per request: identity type, identity, department, model, tokens in/out, estimated cost, outcome (`done`, `aborted`, `failed` or `not_found`), latency and time to first token. Reasoning tokens are counted separately. The record holds no question, answer, prompt or chunk text. The table is `ai_usage_events` (migration `0005`). The user link is set to null when the user is deleted, so the cost record outlives an expired Demo (ADR 0011). These records feed the quotas and the budget (COST-02, COST-03). | M4 |
| MON-03 | Both services log structured JSON to stdout/stderr, which goes to Google Cloud Logging. Every log line carries a request/correlation id, which is propagated from the API through the outbox and the job to the Worker phases. | M0 |
| MON-04 | Audit events are recorded for auth, admin and security actions: signup, verification, login success/failure (by method), Demo start and conversion outcome, quota refusals, Demo cleanup runs, logout, admin document actions, permission changes, and rejected Worker signatures. Audit events carry no client IP (SEC-18); they keep actor id, event type, timestamp, result and request id. | M1/M3 |
| MON-05 | Logs never contain passwords, Firebase ID tokens, CSRF or session tokens, cookies, API keys, full document or chat content, client IP addresses or the forwarded client-IP header (SEC-18). | M0 |
| MON-06 | Basic Cloud Monitoring metrics and alerts cover error rate, job failures and stuck outbox rows, plus provider billing alerts (COST-04). | M0/M3 |

### Retired IDs (do not reuse)
| ID | Was | Reason |
|---|---|---|
| MON-01 | Admin-only `GET /monitor/` placeholder | No monitor page is in the target product. Observability is through Cloud Logging and Monitoring. |

## Required tests
| Req | Level | Scenario | Expected |
|---|---|---|---|
| MON-02 | integration | A completed, an aborted and a failed chat | three usage rows with the correct outcome and token counts |
| MON-02 | integration | A "not found" answer with no model call; an expired Demo with usage rows | an event with outcome `not_found` and no tokens; the user link is null, the numbers stay (columns: `test_m4_schema.py`; writer: `test_m4_ac17_a_usage_event_stores_numbers_only_and_survives_the_user`; the `not_found` path: `test_m4_chat08_nothing_above_the_threshold_gives_the_fixed_text_and_no_model_call`) |
| MON-03 | integration | API request that enqueues a job processed by the Worker | the same correlation id appears in the API and Worker logs; lines parse as JSON |
| MON-04 | integration | Failed login; admin access change | audit entries exist |
| MON-05 | unit | Logging filter with a password, Firebase ID token, cookie, CSRF or session token in the context | redacted |
| MON-06 | review | Alert policies in Terraform or in the documented manual steps | present |

## Current implementation (LEGACY, not migrated)
- `routers/monitor.py` returns a static placeholder. The `MonitorLog` and `ChatHistory` models are unused.
- Logging is `print` with emoji everywhere; `routers/auth.py` uses `logging`.
- `services/chat_service.py` and `agent/llama_tools.py` print tool outputs, which include document content (this contradicts MON-05).

## Current implementation (target)
Paths are under `packages/backend_core/src/knowserve_core/` unless stated.

- **MON-03:** `logging.py` writes one JSON line per record with the service name and the correlation id from `request_context.py`. The id travels from the API through the outbox and the job to the Worker phases (`outbox.py`, `jobs.py`, `job_claims.py`). Tests: `packages/backend_core/tests/test_logging.py` and `test_mon03_correlation_id_from_enqueue_appears_in_worker_logs` in `apps/worker/tests/test_worker_service.py`.
- **MON-04:** `audit.py` records actor, event type, result and request id, with no IP (M2-PRIV). This covers the M1 auth events, the M3 admin document events and the M4 `admin.ai_chat.set` event (ADM-19, `apps/api/tests/test_m4_ai_chat_setting.py`).
- **MON-05:** `redact` masks passwords, tokens, cookies, keys and address-like fields (`test_logging.py`, `apps/api/tests/test_m2_priv_no_ip.py`). The chat code logs error classes and status codes only, never prompt or answer text (`test_sec18_no_key_or_prompt_text_in_any_log` in `test_m4_chat_openrouter.py`).
- **MON-06:** `infra/terraform/gcp_monitoring_m3.tf` holds two log-based metrics (application ERROR logs of the API and the Worker), two alert policies and an email channel. They are behind `enable_m3_alerts`, which defaults to false. The repository does not record whether it is on in production. Provider billing alerts are manual (COST-04).
- **MON-02** (M4): `ai_budget.record_usage` writes one `ai_usage_events` row per chat request from the stream's single terminal path. The row holds identity kind, user, department, message, model, tokens in and out, reasoning tokens, cost in micro-USD (provider-reported, or the reserved worst case if usage is missing), outcome (`done`, `aborted`, `failed` or `not_found`), latency and time to first token. It holds no text. The user link is set to null on user deletion.

## Known gaps
- **Chat failure alert (M4, Owner-approved 2026-12-14; off until applied).** Provider failures log at WARNING (`chat model failed`), and the MON-06 metrics count ERROR and above, so before this change a provider outage paged nobody. `infra/terraform/gcp_monitoring_m4.tf` adds, behind `enable_m4_chat_alerts` (default false):
  - **Metric** `knowserve_chat_model_failures`: `resource.type="cloud_run_revision"`, the `knowserve-api` service, the stdout or stderr log, `jsonPayload.logger` either `knowserve.chat.stream` or `knowserve.chat.conversational` (the second added for OPEN-51, so provider errors and cut answers of the conversational chat are counted; applied on 2026-12-26) and `jsonPayload.message="chat model failed"`, labelled by `jsonPayload.error_class`.
  - **Policy:** fires when the sum over a **15 minute** window is **at least 3** (`COMPARISON_GT 2`, `ALIGN_SUM` and `REDUCE_SUM` over 900 s, duration 0) and closes after 30 quiet minutes. It uses the M3 email channel and needs `alert_email`.
  - **Why these numbers.** Demo traffic is a few requests an hour. One or two failures in 15 minutes are treated as isolated, and a user retrying once stays under the threshold. During an outage every attempt fails, so three attempts by anyone page within the window.
  - **What counts.** Each failed answer logs exactly one matching record: a provider error, and since this change a model-phase `ANSWER_TIMEOUT` (no first token in time, or the 90 s cap), logged with `error_class="answer_timeout"` and `limit` = `first_token` or `deadline`. `knowserve.chat_openrouter` also writes "chat model failed kind=..." for provider errors; the exact message and logger filter counts one record per request. A client stop or disconnect raises `CancelledError` and logs nothing, so cancellations are excluded. `test_m4_mon_chat_failure_log_contract_one_record_per_failed_answer` pins this contract.
  - **Not counted.** Embedding and retrieval failures (`chat retrieval failed`, OpenAI; a retrieval-phase timeout now logs there with `error_class="answer_timeout"`).
  - **Limits.** With no chat traffic there is nothing to count, so an outage with no users is silent (a synthetic probe would mean paid calls).
  - **Production state (read-only check, 2026-12-13).** Production has **no alert policies at all**: `enable_m3_alerts` is off too, so neither the MON-06 ERROR alerts nor this one exist yet. Enabling both is one Owner-approved apply (`docs/milestones/M4/infra-apply-runbook.md`, "Chat alert").
- **API uptime check (M4 follow-up, Owner decision 2026-12-15; off until applied).** The alerts above only see failing requests, so an outage with no traffic was silent. `infra/terraform/gcp_monitoring_uptime.tf` adds, behind `enable_api_uptime_check` (default false):
  - **Check:** `GET /health/live` on the API's Cloud Run URL every **5 minutes** from **3 regions** (Europe, US Virginia, Asia Pacific), HTTPS, 2xx expected, 30 s timeout to cover a cold start. `/health/live` needs no proxy secret and does not touch the database, so it never wakes Neon Free (`/health/ready` would, around the clock).
  - **Policy:** fires when more than one region fails (`check_passed`, `ALIGN_NEXT_OLDER` and `REDUCE_COUNT_FALSE` over 1200 s, `COMPARISON_GT 1`, duration 60 s) and closes after 30 quiet minutes. It uses the M3 email channel and needs `alert_email`.
  - **Cost:** about 25,920 runs a month against the 1 million free uptime-check runs per project; alerting on uptime metrics is not charged. One week after enabling, compare the Cloud Monitoring and Cloud Run billing with the week before; lower the frequency or turn it off above $1 a month.
  - **Side effect:** the pings usually keep an API instance warm, which shortens cold starts for users. Google may still stop an idle instance, so this is not a guarantee.
  - **Review of 2026-12-26 (read-only; estimates from metrics and list prices, not billing data):** expected bill about **0 USD a month** (about 0.08 USD ignoring the free tiers), under the 1 USD limit, so the check stays at 5 minutes and no warm instance is added. About 864 probe requests and 86 s of billable API time a day on quiet days. Cold starts since the startup-probe fix (2026-12-15): 11 seen, 5.4 to 14.6 s, median 7.3 s (5 before the fix: median 10.4 s). The Neon database wake was not measured, so a first visit after a quiet period may still be slow.
  - **Limits:** it shows the API answers. OpenRouter, embedding and database failures stay with the chat-failure alert, which needs traffic.
- MON-06 has no alert for stuck outbox rows or stuck jobs. Those states are derived when the Admin list is read and nothing is logged for them (M3 handoff). The ERROR filter also counts retried transient failures.
- `audit_events.ip` stays as an always-NULL column until a later contract migration drops it.

## Related docs
`architecture.md`, `../architecture/infrastructure.md`, `chat.md`

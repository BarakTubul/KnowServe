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
- **Chat failures do not alert.** Provider, embedding and retrieval failures are logged at WARNING (`chat model failed`, `chat retrieval failed`), and the MON-06 metrics count ERROR and above. So a provider outage shows in the logs and in the `ai_usage_events` outcomes, but pages nobody. Only internal chat failures log at ERROR: `chat runtime unavailable`, and the save, budget-settlement, usage-record and lease-release failures. Plan section 18 expected a chat alert on a permanent-failure event, and M4-09 did not add one (`../milestones/M4/infra-apply-runbook.md`). On 2026-12-08 the Owner approved alerting in principle: repeated or sustained OpenRouter failures alert, but isolated failures and expected cancellations do not. The rule below is a proposal. The cloud change needs separate Owner approval and is not implemented.
  - **Proposed rule (not applied).** A new log-based counter in `gcp_monitoring_m3.tf`, `knowserve_chat_model_failures`. It matches `resource.type="cloud_run_revision"`, the `knowserve-api` service, the stdout or stderr log, `jsonPayload.logger="knowserve.chat.stream"` and `jsonPayload.message="chat model failed"`. It carries a label from `jsonPayload.error_class`. One alert policy uses the existing email channel and fires when the sum over a **15 minute** window is **at least 3** (`COMPARISON_GT 2`, alignment `ALIGN_SUM` over 900 s, duration 0). It closes after 30 quiet minutes. It sits behind its own flag, default false, which needs `alert_email` like `enable_m3_alerts`.
  - **Why these numbers.** Demo traffic is a few requests an hour. One or two failures in 15 minutes are treated as isolated, and a user retrying after one failure stays under the threshold. During an outage every attempt fails, so three attempts by anyone page within the window.
  - **Why this filter.** Each model failure logs twice: `knowserve.chat_openrouter` writes "chat model failed kind=...", and `knowserve.chat.stream` writes exactly "chat model failed". Matching the exact message and logger counts one per failed request. A client stop or disconnect raises `CancelledError`, which logs no failure, so cancellations are excluded by construction. Embedding and retrieval failures (`chat retrieval failed`, OpenAI) are a separate event and are not counted.
  - **Limits.** With no chat traffic there is nothing to count, so an outage with no users is silent (a synthetic probe would mean paid calls). A model-phase `ANSWER_TIMEOUT` (no first token in time, or the 90 s cap) logs nothing today, so a hung provider would not count. Covering it needs a one-line WARNING with the same message and `error_class="answer_timeout"` in `stream.py`: a code change for the Owner to approve with the rule. No test pins the log contract the filter relies on (one record per failure, none on cancellation); that test belongs with the change.
  - **Production state unverified.** Whether `enable_m3_alerts` is on in production is not recorded in the repository. A read-only check on 2026-12-08 could not confirm it: the local gcloud account has no access to the project, and no `terraform.tfvars` is present locally.
- MON-06 has no alert for stuck outbox rows or stuck jobs. Those states are derived when the Admin list is read and nothing is logged for them (M3 handoff). The ERROR filter also counts retried transient failures.
- `audit_events.ip` stays as an always-NULL column until a later contract migration drops it.

## Related docs
`architecture.md`, `../architecture/infrastructure.md`, `chat.md`

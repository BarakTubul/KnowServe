# Backend observability, audit and usage accounting

**Status:** Target spec (M0 logging foundation; M1 audit; M4 usage accounting). Not implemented: the legacy code uses `print` and has a placeholder `/monitor` route.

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
| MON-02 | integration | A "not found" answer with no model call; an expired Demo with usage rows | an event with outcome `not_found` and no tokens; the user link is null, the numbers stay (the column behavior is tested in M4-01 and the usage writer in M4-04b; the `not_found` event is written by M4-03c) |
| MON-03 | integration | API request that enqueues a job processed by the Worker | the same correlation id appears in the API and Worker logs; lines parse as JSON |
| MON-04 | integration | Failed login; admin access change | audit entries exist |
| MON-05 | unit | Logging filter with a password, Firebase ID token, cookie, CSRF or session token in the context | redacted |
| MON-06 | review | Alert policies in Terraform or in the documented manual steps | present |

## Current implementation (LEGACY, not migrated)
- `routers/monitor.py` returns a static placeholder. The `MonitorLog` and `ChatHistory` models are unused.
- Logging is `print` with emoji everywhere; `routers/auth.py` uses `logging`.
- `services/chat_service.py` and `agent/llama_tools.py` print tool outputs, which include document content (this contradicts MON-05).

## Known gaps
Every MON requirement is unimplemented, except that M2-PRIV applies SEC-18 to MON-04 and MON-05 in the current code: no `ip` in audit events, no address or forwarded header in logs, and `redact` masks address-like keys (`apps/api/tests/test_m2_priv_no_ip.py`). `audit_events.ip` stays as an always-NULL column until a later contract migration drops it.

## Related docs
`architecture.md`, `../architecture/infrastructure.md`, `chat.md`

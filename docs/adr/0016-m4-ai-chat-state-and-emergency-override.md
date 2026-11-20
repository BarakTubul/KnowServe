# ADR 0016: Three-state AI Chat setting and the emergency override

Status: contracts approved by the Owner at CP1 on 2026-11-20. The Owner decided this on 2026-11-20 (Q7 and follow-up 2) and approved the ids CHAT-20, ADM-19 and FE-ADM-14. The gate rule and the table are implemented in M4-01. The Admin routes and the stream behavior come in M4-04c, M4-03c and M4-05c.

## Context
The only AI switch was an environment variable, so turning chat off needed a Terraform apply or a new Cloud Run revision. The deployed check also needed chat on without exposing it to every signed-in user.

## Decisions
- **Three states**, stored in PostgreSQL in `operational_settings` under the key `ai_chat_state`:
  - `disabled`: nobody may ask, the Admin included.
  - `admin_only`: an authenticated Admin may ask, with the normal active-department and document rules and no bypass (SEC-17). Registered and Demo users may not.
  - `enabled`: every eligible user may ask, still subject to authentication, quotas and budget.
- **Initial state `disabled`.** Migration `0005` seeds the row. The database check allows only the three values for this key, and the code allow-lists the key.
- **Emergency override.** `KS_AI_KILL_SWITCH` stays as an independent environment switch and outranks all three states. It cannot change inside a running process, so a stream on an older revision ends at the 90 s cap at the latest, and the documentation says so.
- **One pure rule**, `decide_gate(state, override_active, identity_kind)` in `knowserve_core/chat_contract.py`, tested as a table of states, override and identity. Unknown, missing or unreadable values count as `disabled`, so the gate fails closed (SEC-13).
- **Read on every request, and every 3 s while streaming** (`KS_CHAT_REVALIDATE_SECONDS`). A change applies to the next request with no deploy. A more restrictive state cancels the provider call of each stream it no longer permits, ends it with the `error` event `AI_UNAVAILABLE`, saves the partial text as `failed`, records the usage event and releases the stream slot. The Admin's own stream under `admin_only` continues.
- **Every refusal is the same** friendly 503 `AI_UNAVAILABLE`. The status route reports `ai_disabled`, `admin_only` or `emergency_override`. A refusal causes no embedding, retrieval, quota use or model call.
- **Admin control.** `GET` and `PUT /v1/admin/ai-chat`, Admin only, CSRF and Origin on `PUT`, idempotent, body `{state}` only, audit event `admin.ai_chat.set` with the Admin id, old state, new state, result and request id. No Redis, no new service and no Terraform apply for a normal change.
- **Screen (FE-ADM-14).** Shows the state, the override, one control per state, and a confirmation before a less restrictive move.

## Consequences
- Production ships `disabled`. The Owner sets `admin_only` for the deployed check and decides separately about `enabled` after the evidence and ADR 0014 are accepted.
- Rollback is a state change on the Admin screen, and the override is the second line.
- The state read adds one primary-key lookup per request and one per stream every 3 s.

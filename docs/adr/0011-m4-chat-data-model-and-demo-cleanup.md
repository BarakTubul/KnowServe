# ADR 0011: M4 chat data model, Demo cleanup rule and citation storage

Status: contracts approved by the Owner at CP1 on 2026-11-20. The Owner decided the rules on 2026-11-20 (Q4). The schema is implemented in migration `0005` (M4-01).

## Context
Chat needs conversations, messages, citations and a usage record. Two things shape the model. A Try Demo visitor's data must go away with the visitor but survive conversion to a Registered account (AUTH-16, AUTH-34). And citations point at documents that M5 may hard delete, so they must not block that delete.

## Decisions
- **Ownership and cascade.** `conversations.user_id` references `users` with `ON DELETE CASCADE`. Messages cascade from their conversation and citations from their message. The existing Demo cleanup already deletes the user, so conversations, messages and citations go with an expired, unconverted Demo and no cleanup code is added.
- **Conversion.** A Demo that converts keeps its user row, so its conversations and departments stay as they are. Nothing is merged and nothing is deleted. A conversion racing with the cleanup either keeps everything or loses everything, because both act on the one user row (M4-AC12).
- **Per department.** A conversation has one `department_id`. A user in two departments sees two disjoint lists. A conversation id from another user, another department or another Demo visitor returns the same 404 as an unknown id.
- **Usage events outlive the user.** `ai_usage_events.user_id` is `ON DELETE SET NULL`. The events hold numbers only (identity kind, department, model, tokens, cost, outcome, latency) and no text, so keeping them after an expired Demo keeps the cost evidence and no personal content (MON-02).
- **Citation rows have no foreign key to documents or chunks.** They store plain ids. A hard delete of a document in M5 then needs no change here. Whether a citation can still be opened is computed at read time with one query that joins the conversation's citations to `visible_documents` for the active department. Citations that fail it come back as `available: false` with no link, page, title or content (CHAT-15).
- **Messages.** `role` is `user` or `assistant`, `status` is `done`, `streaming`, `failed` or `aborted`, and a user message is always `done`. `seq` is unique per conversation. A partial index on `streaming` rows supports the stale-message rule: a `streaming` row older than the stream cap plus a margin counts as finished and failed, and is repaired on read.
- **Titles** come from the first message, cut to 120 characters, with no model call.
- **No vector index** and no change to the M3 tables.

## Consequences
- Deleting a user removes their chat content in one cascade, which the tests exercise on real PostgreSQL (`packages/backend_core/tests/test_m4_schema.py`).
- Citation availability costs one join per history read. At the expected size this is negligible.
- A hard delete of a document (M5) leaves citation rows that point at nothing. They show as unavailable, which is the intended behavior.

## Not decided here
Retention of conversations for Registered users. They are kept until the user deletes them, as the spec says. A retention limit would be a new decision.

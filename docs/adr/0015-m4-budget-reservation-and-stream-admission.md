# ADR 0015: M4 budget reservation, refund and atomic stream admission

Status: contracts approved by the Owner at CP1 on 2026-11-20, with the clarification that the 90 s cap starts at admission. The Owner decided the limits on 2026-11-20 (Q3, follow-ups 5 and 6) and required atomic admission as correction A. The admission mechanism is implemented and tested in M4-01. The budget reservation is built in M4-04b.

## Context
COST-03 asks for an atomic dollar reservation before each model call. The question counters from M1 count questions only. Chat also needs a cap on simultaneous streams, and counting active messages and then inserting is racy: two requests can both read 19 and both insert.

## Decisions: budget (built in M4-04b)
- The daily budget is `KS_AI_DAILY_BUDGET_USD` (0.20 USD per UTC day). `ai_usage_daily.cost_micro_usd` holds reserved plus spent micro-dollars.
- Before the model call the worst case (4,500 input tokens at the input price plus 700 output tokens at the output price, about 0.0008 USD) is reserved with one conditional update, so reserved plus spent never exceeds the ceiling under parallel requests.
- After the answer the reservation is reconciled to the provider's reported usage. A failure before the first token refunds the question and the reservation, unless the provider reported usage for that call: then the question is still refunded but the reservation is reconciled to the reported cost, because the provider billed it (amended 2026-12-12 after the M4-EX3 review, finding R2). A failure after it keeps the question used and reconciles to what was spent.
- Question quotas stay as they are (Demo 20, Registered 100, Admin 100, global 100 per UTC day). The budget is a safety net for a wrong price, a longer prompt, a model change or a pricier route, and at the chosen model's price the question count stops chat first.
- Provider-side bounds: a 5 USD prepaid OpenRouter balance with automatic top-up off, and a key spending limit that is set and read back. The enforcement of that limit is not verified (M4-AC35), and the handoff says so.

## Decision: atomic stream admission (correction A, implemented in M4-01)
One short transaction on the request's own database session, in `PostgresStreamAdmission`:

1. Lock the single row of `chat_admission_gate` with `SELECT ... FOR UPDATE`. Admissions queue on this lock, so no two requests read the count at the same time.
2. Delete leases whose `expires_at` has passed.
3. `INSERT INTO chat_stream_leases ... ON CONFLICT (user_id) DO NOTHING`. The unique `user_id` is the limit of one active stream per user, fixed by the schema. No returned row means `user_busy`.
4. Count the leases. If the count is above `KS_CHAT_MAX_IN_FLIGHT_GLOBAL` (20), roll back and refuse with `global_busy`. A refused admission leaves no row.
5. Commit and return the lease id.

Both refusals map to `429 CHAT_BUSY`.

**Failure handling.**
- Normal end, cancel, error or client disconnect: the stream releases its lease in the shielded cleanup, by deleting the lease id. `release` is idempotent, and an unknown id is a no-op.
- A crashed or killed instance: nobody releases, and the lease expires on its own at the stream cap plus a grace (`KS_CHAT_MAX_STREAM_SECONDS` + `KS_CHAT_LEASE_GRACE_SECONDS`, 90 + 30 = 120 s). The next admission removes it. A user whose lease expired can be admitted again, so capacity is never consumed for good.
- **The 90 s cap starts at admission.** The 90 s total cap is measured from the instant `acquire` returns, and covers everything after it: quota and budget, the message writes, embedding, retrieval and generation. The handler takes one monotonic timestamp right after admission and derives the deadline from it. The 30 s lease grace then covers only the cleanup after the deadline (the final save, the usage record and the release), so a running stream always still holds its lease. M4-03c tests it (M4-AC06).
- The transaction holds the gate lock for milliseconds and is released before the model call. No connection or lock is held while the model generates.
- A missing gate row (migration not applied) raises an error and admits nobody.
- Time comes from the injected `Clock`, so expiry is tested without waiting.

**Why this mechanism.** It uses only PostgreSQL, which the API already has. A gate-row lock is the simplest way to make the count and the insert one atomic step. The alternatives were worse for this size: advisory locks add a second concept that the tests and operators must know, a counter column needs its own crash recovery, and Redis or a distributed lock is new infrastructure that the Owner excluded. The lease table is no framework: two small tables and one class.

**Limits of the claim.** The limit of 20 is an initial value, not a verified capacity. The lock serializes admissions, which is fine at this rate (each holds it for a few milliseconds). The concurrency tests release 16 contenders at once at a limit of 5, repeat the round, race for the last slot and race eight requests of one user. A mutation check that removes the row lock makes them fail (7 failures), so the test does detect a count-then-insert race. The existing 90 s stream cap, the stale-message rule and the Demo cleanup cascade are unchanged: a deleted user's lease goes with the user.

## Consequences
M4-AC36 holds the admission tests. M4-03c calls `acquire` before the quota and `release` in the shielded cleanup, and M4-AC30 repeats the check at 20 streams with the fake model.

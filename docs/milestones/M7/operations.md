# M7-07: operations record

## Rollback exercise (M7-AC12), 2026-12-26

No migration files differ between the two releases.

| Time (UTC) | Step | Result |
|---|---|---|
| 15:37 | Production smoke before | 2 passed |
| 15:38:14 | API traffic to `knowserve-api-00020-cp9` | switched |
| 15:38:24 | Worker traffic to `knowserve-worker-00018-rbf` | switched |
| 15:38 | Smoke on the previous revisions | 2 passed |
| 15:38:46 to 15:38:54 | Both services back with `--to-latest` | `00021-2jr` and `00019-9m7` at 100%, following latest |
| 15:39 | Smoke after | 2 passed |

Production ran the previous release for about 40 seconds. That release has the answer-truncation bug fixed in `4484bb1`.

### Cloudflare Pages

| Time (UTC) | Step | Result |
|---|---|---|
| 17:01 | Dashboard rollback to the previous production deployment (PR 49 merge) | active |
| 17:01 to 17:03 | Smoke on the previous deployment | status page passed; chat test **failed**: "Too many requests" at Demo start |
| 17:03 | Dashboard rollback forward to the PR 51 deployment | active |
| 17:04 | Status page smoke | passed |

The chat failure came from the Demo creation limit (5 an hour per address), which the capacity check running from the same machine had used up.

**Repeated after the limit reset:**

| Time (UTC) | Step | Result |
|---|---|---|
| 20:01 | Rollback to the PR 49 deployment | active |
| 20:01 to 20:03 | Smoke on it | 2 passed, including chat |
| 20:03 | Rollback forward to the PR 51 deployment | active |
| 20:04 | Smoke | 2 passed |

M7-AC12 is met: API, Worker and frontend were each rolled back and restored with smoke checks.

## Restore drill (M7-AC11), 2026-12-26

| Item | Result |
|---|---|
| Method | New Neon branch `m7-restore-drill` from `production` at 15:57:46 UTC (one hour earlier) |
| Time to a usable branch | about 10 seconds; creation to first verified query about 3 minutes |
| Schema version | 0009 |
| Rows | users 16, documents 32, revisions 38, chunks 237, chat messages 122 |
| Point in time | newest user 15:41:00 UTC, before the restore point |
| Cleanup | branch deleted; the project has only `production` |

Production was not touched. The drill restored into a separate branch; it did not exercise pointing the application at a restored database, and it covers the database only, not stored files.

## Alerts (M7-AC13)

Read from the live project on 2026-12-26; all four policies are enabled and email the Owner.

| Policy | Covers | Misses |
|---|---|---|
| API application errors | any ERROR log from the API in 5 minutes | failures logged below ERROR |
| Worker application errors | any ERROR log from the worker | the same; a job that never runs |
| Repeated chat model failures | 3 or more `chat model failed` lines in 15 minutes, both chat loggers | one or two failures; search failures; refused or empty answers |
| `/health/live` not answering | the API unreachable from more than one region | a live API whose database or providers fail; the frontend |

No alert covers cost. **Stated gap:** the chat failure alert has not been shown to count a real failure, because producing one in production would mean breaking the provider call for users. Its filter is applied (OPEN-51) and names both loggers.

## Capacity check (M7-AC14), 2026-12-26

20 temporary Demo users on production each sent one question at the same moment (19:01 UTC), through the frontend proxy. Once.

| Measure | Result |
|---|---|
| Answered | 20 of 20 |
| Errors | 0 |
| Time to first word | median 10.9 s, fastest 8.8 s, slowest 14.4 s |
| Slowest complete answer | 15.9 s |
| Cleanup | 20 Firebase test accounts deleted; app sessions expire by the normal Demo retention |

**What is verified about concurrency** (Cloud Run request logs for `/chat/stream`, read on 2026-12-27): all 20 requests started within 127 ms (19:01:09.77 to 19:01:09.90 UTC), each stayed open at least 6.98 s, all returned 200 and all ran on one API instance. So 20 stream requests were open at the API at the same time. The 20 successful answers are a separate fact, recorded by the test script (HTTP 200 and a `done` event for each). Not shown: that the model generated the 20 answers in parallel.

**The times above need care.** The API's own request durations were 7.0 to 9.6 s, while the script measured up to 15.9 s for a complete answer. At least 6 s of the slowest one therefore falls outside the API's timing, and the evidence does not show where (proxy, network, queuing or the test computer). The first-word figures are what the script saw, not model or API time.

For comparison, the median first word in the one-at-a-time held-out run was 2.05 s (measured locally, not through production, so not a like-for-like figure). The cause of the slower start under load was not investigated; no new API instance was logged during the burst. Answer content was not checked.

Preparing the users took about 3.3 hours because of the Demo creation limit (5 an hour per address). A first attempt stopped on a script error and left one unused anonymous Firebase account without an app session.

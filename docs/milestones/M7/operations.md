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

**Cloudflare Pages rollback: not done.** It needs the Owner signed in to the Cloudflare dashboard. M7-AC12 is partly met.

## Restore drill (M7-AC11)

**Not done.** It needs the Owner signed in to the Neon console.

## Alerts (M7-AC13)

Read from the live project on 2026-12-26; all four policies are enabled and email the Owner.

| Policy | Covers | Misses |
|---|---|---|
| API application errors | any ERROR log from the API in 5 minutes | failures logged below ERROR |
| Worker application errors | any ERROR log from the worker | the same; a job that never runs |
| Repeated chat model failures | 3 or more `chat model failed` lines in 15 minutes, both chat loggers | one or two failures; search failures; refused or empty answers |
| `/health/live` not answering | the API unreachable from more than one region | a live API whose database or providers fail; the frontend |

No alert covers cost. **Stated gap:** the chat failure alert has not been shown to count a real failure, because producing one in production would mean breaking the provider call for users. Its filter is applied (OPEN-51) and names both loggers.

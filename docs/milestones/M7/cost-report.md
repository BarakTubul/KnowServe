# M7-09: cost report (M7-AC15), 2026-12-26

Target: 0 to 5 USD a month (OPEN-10).

**Result: about 0.75 USD a month at current use, within the target.** Usage figures are read from the live services; the money figures for Google Cloud are estimates from published list prices. The Google Cloud billing report was not read.

| Service | Real usage | Estimated per month |
|---|---|---|
| Secret Manager | 15 enabled secret versions (6 free) | 0.54 |
| Artifact Registry | 1.96 GB of images (0.5 GB free) | 0.15 |
| Model and embedding calls (application) | December: 0.028 USD over 5 active days; highest day 0.016 | 0.03 |
| Cloud Run (API, Worker) | about 11,300 requests in 30 days; no minimum instances; request-based CPU | 0 (free tier) |
| Logging, monitoring, uptime check | 4 alert policies, 1 uptime check | 0 (free tier) |
| Neon | 2.8 CU-hours since 1 December, 43 MB | 0 (free plan) |
| Cloudflare Pages and R2 | small demo documents | 0 (free tier) |
| Firebase Authentication | demo users | 0 (free tier) |
| QStash | scheduled jobs and ingestion messages | 0 (free tier, not read) |

**Worst case.** The application's daily AI budget is 0.20 USD, about 6 USD a month, which with the fixed items (about 0.70) would exceed the target. It needs sustained full use every day; the budget setting is what to lower if that happens.

**Not monthly running cost:** evaluation and investigation spend, 3.19 USD in total in the spend ledger, of which the held-out run and its judging were 0.13.

**Possible saving, not applied:** removing unused secrets and old secret versions and old images. A secret named `OPENROUTER_API_KEY` exists beside `openrouter-api-key` and Terraform references only the latter; check before removing anything.

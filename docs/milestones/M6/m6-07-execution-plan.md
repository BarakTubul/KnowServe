# M6-07 paid evaluation: cost estimate and execution plan (draft for Owner approval)

- Date: 2026-12-22. Status: **plan only. No paid call has been made.**
- Dataset: layer-c-v2, development (116) and validation (82) only: 198 cases per run. The sealed test split (77) is not run (M7).
- Key: `KS_EVAL_OPENROUTER_API_KEY`, set by the Owner in their own Windows environment (OpenRouter limit $15). Checked for presence only, never printed. **Not yet present** at the time of writing.
- Cap: $15 in the tool's spend ledger (`tests/eval/layer_c/spend_ledger.json`), plus the provider's own key limit.

## Prices (OpenRouter public model list, read 2026-12-22, USD per million tokens)

| Role | Model | Input | Output | Notes |
|---|---|---|---|---|
| Chat, today's model | `openai/gpt-6-luna` | 0.10 | 0.50 | tools, reasoning |
| Chat, same price | `openai/gpt-6-luna-pro` | 0.10 | 0.50 | tools, reasoning |
| Chat, stronger | `openai/gpt-6.1-terra` | 1.00 | 5.00 | tools, reasoning |
| Judge (recommended) | `google/gemini-3.7-flash` | 0.75 | 3.75 | non-OpenAI |
| Judge (cheaper) | `google/gemini-3.5-flash-lite` | 0.30 | 2.50 | non-OpenAI |

The tool's placeholder judge, `google/gemini-2.5-flash`, is **not on the list**: the judge id must be chosen before the first run. All prices go in a `prices.json` passed with `--prices`, so no placeholder is used.

## Estimate (from the tool's own cost model, real prices)

| Run (198 cases) | Typical | Worst case |
|---|---|---|
| Pipeline, `gpt-6-luna`, effort none | $0.07 | $0.25 |
| Conversational, `gpt-6-luna`, none | $0.18 | $0.99 |
| Conversational, `gpt-6-luna`, low | $0.18 + reasoning tokens | $0.99 + reasoning |
| Conversational, `gpt-6-luna-pro`, none | $0.18 | $0.99 |
| Conversational, `gpt-6.1-terra`, none | $1.78 | $9.90 |
| **Chat, all five runs** | **about $2.40** | $13.12 |
| Judge, all five runs, `gemini-3.7-flash` | about $4.00 | $8.17 |
| Judge, all five runs, `gemini-3.5-flash-lite` | about $1.85 | $4.06 |

- Typical total with the chosen judge: **about $2.85 without phase 2** (chat $0.43 + judge $2.40), **about $3.80 with it** (first estimate, all five runs: about $6.40), below the plan's $6 to 12 range. One full re-judge after calibration adds about $2.40 (about $3.20 with phase 2).
- The worst cases cannot all happen together within $15, so the stronger model runs last and only if the cheaper settings leave room; the cap stops any case that could pass it.
- "Typical" does not include reasoning tokens for effort `low`; the first small run measures them.
- Embeddings for indexing the corpus use the production OpenAI embedding key (`KS_OPENAI_API_KEY`), outside the $15 cap: a few cents for 30 documents. That key must also be in the Owner's shell for a real run (open item below).

## Execution plan (each paid step needs the Owner's go-ahead on the day)

1. **Prepare (free):** confirm the key is present (presence only); write `prices.json` from the table; pick the judge model; create a local database whose name contains `test` or `bench`.
2. **Smoke run (cents):** 10 development cases per setting for the pipeline and `gpt-6-luna` none, with `--confirm-spend`; check records, tool calls, real token counts and cost against the estimate; re-estimate.
3. **Phase 1 (about $0.45 chat):** full development and validation for the pipeline, `gpt-6-luna` none and `gpt-6-luna` low.
4. **Judge phase 1 (about $2.40):** judge the three runs.
5. **Calibration:** the tool picks 40 answers from phase 1 (development and validation, spread over categories and Hebrew) into a blind Owner pack (about 45 minutes of Owner time). Agreement must reach 85%; if not, the judge instructions are tuned on development items only and the runs are re-judged.
6. **Phase 2, only if no phase 1 setting passes (about $0.18 chat + $0.80 judge):** `gpt-6-luna-pro` none. `gpt-6.1-terra` is not run (Owner, 2026-12-23).
7. **Report:** `compare_report.py` applies the seven switch rules (rule 6 on the average cost per answer) and names the cheapest passing setting; the measured cost per answer sets the allowance values (M6-AC18), and ADR 0017 records the model choice.

## Open items for the Owner

1. The judge model: **decided (Owner, 2026-12-23): `google/gemini-3.7-flash`, provisional.** It is kept only if calibration against the Owner-graded answers shows at least 85% agreement; the agreement is measured, not assumed. If it misses, the judge prompt is tuned or the judge is changed, and the runs are judged again.
2. The extra conversational settings: **decided (Owner, 2026-12-23): `gpt-6-luna-pro` only, and only if neither `gpt-6-luna` setting passes the switch rules in phase 1.** `gpt-6.1-terra` is dropped: its average answer (about $0.009) makes 100 answers a day about $0.90, so it cannot pass switch rule 6 (the $0.20 daily ceiling) whatever its quality, and its worst case alone could use most of the $15 cap.
3. The embedding key for real runs: the production OpenAI key is in Secret Manager; a run needs it in the Owner's shell as `KS_OPENAI_API_KEY` (never in a file).

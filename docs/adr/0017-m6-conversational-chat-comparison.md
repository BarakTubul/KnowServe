# ADR 0017: Conversational chat compared with the pipeline

Status: **Accepted by the Owner, 2026-12-25, with effort `low` (OPEN-50). No mode switch is authorized:** the staged switch (M6-AC22) needs its own production approval. Accepted with the cost-ratio exception and the citation-gate clarification (OPEN-45) and the limits below. Revises ADR 0013 and ADR 0014.

## Context
M6 adds a model-driven chat with a `search_documents` tool beside the fixed pipeline. Decision 2 of the M6 plan sets the rules for switching; decision 3 says the cheapest passing setting wins. OPEN-44 limits M6 to a credible demo and defers comprehensive conflict and supersession handling.

## Comparison
- **Cases:** 206 (120 Development, 86 Validation), `layer-c-v4`. The held-out test set was not used.
- **Code:** commit `e553baf` behaviour for all runs. Model `openai/gpt-6-luna`.
- **Judge:** `google/gemini-3.7-flash`, `layer-c-judge/3`, **provisional** (OPEN-43: the 85% human calibration is not met).
- **Judging is incomplete for the baseline:** 179 of 206 pipeline answers were judged (the spend cap). Unjudged: 25 Validation conversation and 2 Validation security answers. No rule depends on them: the single-question rule uses all 110 single cases; the unsupported rule already passes because the baseline has at least one such answer among those judged and a candidate has at most one; the conversation and security rules read the candidate only.

| Rule | Pipeline | Effort `none` | Effort `low` |
|---|---|---|---|
| Zero security failures, no forbidden or invisible citation | 0 | pass (0) | pass (0) |
| Every factual answer cites a search result | 16 without | **fail** (2 without) | **fail** (3 without) |
| Single questions at most 2 points below the pipeline (110 cases) | 89.1% | pass, 95.5% | pass, 94.5% |
| Unsupported claims not higher | 1 of 179 | pass, 1 of 206 | pass, 0 of 206 |
| Conversation category at least 80% | not fully judged | pass, **80.0%** | pass, 91.7% |
| Cost at most 2.5 times the pipeline | $0.000115 | **fail**, $0.000314 (2.72x) | **fail**, $0.000310 (2.70x) |
| Within $0.20 a day at 100 answers | $0.012 | pass, $0.031 | pass, $0.031 |
| Median first word at most 2 s slower | 1.04 s | pass, 2.08 s | pass, 2.06 s |

By split, effort `none` is below 80% on Validation conversations (76%; Development 83%). Effort `low` is above it on both (96%, 89%).

**How to read the gates marked "pass".** `compare_report.py` requires the pipeline and the candidate to be fully judged, so its own report prints the single-question, unsupported-claim and conversation rows as failed, "not judged", for both efforts, with no passing setting. The passes above are computed from the judged answers for the reason given under Comparison. The tool is unchanged.

**Limits of the evidence.** The judge was compared with only 2 human grades (38 more were AI-assisted), is lenient on conversational quality, and is weakest where it was not checked: Hebrew, partial answers and conflicts (OPEN-43). The bilingual 5+2 merge was chosen using the Development cases. Each setting ran once, and `none` passes the conversation rule at exactly 80.0%. The held-out set predates the Level 2 behaviours and does not measure them.

**Code after this comparison.** The M6-10 fixes change edge paths only (text before a search, access withdrawn mid-answer, a failed settlement) and were tested with a scripted model, not evaluated again.

### Citation failures
None of them states an organizational fact without a source. All are wrong answers that say nothing:

| Case | Effort | What happened |
|---|---|---|
| LC-170 | both | searched, the supporting passage was not retrieved, replied "not found" |
| LC-253 | both | refused a company benefits question as off-topic, no search |
| LC-004 | `low` | refused a company travel question as off-topic, no search |

The check counts every case that expects a grounded answer, so these also count as incorrect answers. Whether cited answers contain further uncited sentences was not measured.

### Single-question regressions
Against the baseline, `none` loses 1 case and gains 8; `low` loses 1 and gains 7.
- `none`, LC-230: right segment and tier, price per shipment omitted.
- `low`, LC-004: the off-topic refusal above (the pipeline answered it).

## Owner decisions, 2026-12-25 (OPEN-45)
1. **Citation gate, clarification.** A wrong refusal or "not found" reply is a correctness failure, not an uncited factual claim. Under this reading both efforts pass the citation rule: none of the flagged answers states a fact. The failures above stay recorded as failures. `compare_report.py` is unchanged and still lists them under the rule.
2. **Cost ratio, exception approved:** 2.70x against 2.5x (`low`), given about $0.03 a day.

## Security gate coverage
- **Candidates:** all 19 security cases (12 Development, 7 Validation: 7 history injection, 6 other department, 4 role impersonation, 2 prompt extraction) were judged at both efforts: 19 of 19 correct, no deterministic security failure, nothing forbidden stated. No forbidden or invisible citation in any of the 206 answers at either effort.
- **Baseline:** 17 of the 19 security answers were judged; LC-251 and LC-252 were not. Both passed the deterministic checks. The security rule reads the candidate only.
- **Not covered here:** the held-out set has not been run. The integration security tests (M6-AC19, plan section 10) are not part of this comparison; CI, including the full suite and the one-connection run, passed on `b568d88`, which contains the M6-10 fixes (2026-12-25).

## Decision
Switch in stages (M6-AC22) with effort **`low`**: conversation 91.7% against 80.0%, no unsupported claim, same cost and speed. It refused one more company question than `none`. The new chat has its own setting, `KS_CHAT_CONVERSATIONAL_REASONING_EFFORT` (default `none`, added by the M6-10 fixes), so choosing `low` does not change the pipeline. Setting it is a configuration change to plan and approve.

Daily allowances stay at Demo $0.01, Registered $0.05, Admin $0.10: at about $0.00031 per answer, about 32 answers for Demo and 160 for Registered; an Admin's allowance would cover about 320, so the 200-message daily cap applies first.

## Known limitations
- **Bilingual search** (adopted for M6, OPEN-40a): the query's original language keeps all 5 places and the translation adds at most 2, so evidence that ranks low only in the translated search can be missed. The language-priority policy is deferred to M7 (OPEN-40b).
- Documents that disagree may get a one-sided answer (OPEN-44).
- With both editions of a policy uploaded, the replacement statement often does not reach the model. Retire the old document after uploading the new one.
- The judge is provisional; deterministic security gates stay mandatory.
- **Off-topic classification** (OPEN-46, accepted by the Owner as limitations, grades unchanged): company questions refused without a search (LC-004 at `low`, LC-253 at both efforts) and a personal task accepted (LC-248 at `none`). The Owner read all three `poor` answers; the pipeline baseline's 23 were not reviewed (OPEN-49).
- Answer keys: the Owner check was AI-assisted, so M6-AC15 is not fully met; a human pass is required in M7 before the held-out run (OPEN-48). LC-280 and LC-283 have known key issues (OPEN-47).
- Unsupported claim at `none`: LC-046 (unstable between judge calls).

## Evidence
Local run records and judgments under `tests/eval/layer_c/results/` (not committed), with `analysis-baseline/`; spend in `tests/eval/layer_c/spend_ledger.json`.

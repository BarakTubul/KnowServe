# M6-10: independent review brief

Prepared and run 2026-12-25; results in [m6-10-reviews.md](m6-10-reviews.md). Pass bar (M6 plan, Definition of Done 5): no open Critical or High finding.

## What is reviewed
- `claude/m6-public` against `origin/main`: commit `e553baf` plus the uncommitted documents (ADR 0017, decision log, plan, evaluation spec, spend log, two calibration pack files).
- Four commits are not pushed and have not been through CI: `51a4a2b`, `bb534fe`, `58027b0`, `e553baf`. PR #48 is at `0d1728c`.
- Scope (plan M6-10): the tool loop, the allowance, the auth items and evaluation integrity.

## Rules for reviewers
- Read-only. No paid calls, commits, pushes, deploys or cloud access. Report findings; do not fix.
- **Held-out data:** do not open `tests/eval/layer_c/heldout/`, and do not read other branches or older commits outside `origin/main..HEAD` (some contain the held-out cases).
- Run only focused tests, on a local test database. Set `KS_LAYER_C_PUBLIC_ONLY=1`.
- Each finding: severity (Critical, High, Medium, Low), file and line, a concrete failure scenario, the requirement id, and whether it was verified by a test or by reading.

## Three reviews

### R1: authorization, grounding and security
Files: `apps/api/src/knowserve_api/chat/` (`conversational.py`, `prompt.py`, `merge.py`, `citations.py`, `embedder.py`, `store.py`, `stream.py`), `chat_contract.py`, `chat_openrouter.py`, `retrieval.py`, the auth items (`firebase_accounts.py`, `firebase_certs.py`, `firebase_verifier.py`, `sessions.py`), `gcp_firebase_auth_iam.tf`.
Check: AC04 to AC08, AC19, AC20, AC23 and every hard gate in plan section 10. In particular: model arguments (including `translated_query`) cannot widen scope; the merge cannot bring in a chunk that bypassed the filter or threshold; citations only from this turn and still authorized; revoked or replaced content never returns through history; a missing and a forbidden document give the model the same input; mid-stream revalidation during a search; the Firebase re-check fails open only as decided (OPEN-37).

### R2: money, limits and reliability
Files: `allowance.py`, `ai_budget.py`, `quotas.py`, `ai_settings.py`, `settings.py`, `conversational.py` (reserve and settle), `chat_model.py`, `chat_openrouter.py`, migrations `0008` and `0009`, the chat mode Admin route.
Check: AC01 to AC03, AC05, AC09 to AC13: reserve before and settle after every model call; concurrency cannot bypass allowance or global ceiling; Stop, errors, deadline and cancellation release holds; one-connection pool behaviour (no connection held across model calls); migrations backward compatible; the pipeline unchanged in `pipeline` mode.

### R3: evaluation integrity and the ADR
Files: `tests/eval/layer_c/` (without `heldout/`), `docs/adr/0017-*.md`, `docs/open-decisions.md` (OPEN-39 to OPEN-46), `.githooks/heldout-guard`.
Check: AC14 to AC18, AC24 to AC26: no held-out content in tracked files, commits of `origin/main..HEAD` or results; the numbers in ADR 0017 match the run and judgment files; the matched-baseline handling is sound; spend matches the ledger and stays under $15; what the judge was not calibrated for is stated.

## Evidence that already exists (reuse, do not regenerate)
| Evidence | Where |
|---|---|
| Switch comparison | ADR 0017; `tests/eval/layer_c/results/analysis-baseline/` |
| Bilingual retrieval runs | `results/bilingual_5plus2_development.md`, `validation_e553baf.md` |
| Rejected conflict rule | `results/analysis-conflict-rule/report.md` |
| Calibration | `results/analysis-calibration/`, `calibration/` |
| Spend | `spend_ledger.json` ($3.06 of $15 on 2026-12-25) |
| CI | green on `0d1728c` only |
| Focused tests after it | 215 (`58027b0`), 194 (`e553baf`), 105 (after the revert) passed |

`results/` is local and not committed.

## Criteria to test map
Tests named `m6_acNN` exist for AC01 to AC14, AC17 to AC21, AC23, AC24 and AC26. AC15 and AC16 are records (`render_review_packs.py`, `calibration_records.py`). AC22 (production) and AC25 (Owner record) are not automated. A name is not proof of coverage; reviewers should check it.

## Known and accepted: do not report as new
Report one only if it is worse than described.
- OPEN-44: one-sided answers on conflicting documents; the replacement statement often missing when both editions are uploaded.
- OPEN-46: company questions sometimes refused as off-topic (LC-004, LC-253) and one off-topic task accepted (LC-248).
- OPEN-43: judge provisional; M6-AC16 not met.
- OPEN-41: output truncation not detected.
- OPEN-40(c): the 18,000-token hold does not cover the pessimistic Hebrew estimate of 29,781.

## Still open before M6 closes (not part of this review)
- The full integration security tests and the one-connection run on the final code.
- OPEN-40(a) and (b): final adoption of bilingual 5+2 and the language policy.
- ADR 0017 is Proposed; no mode switch is authorized (M6-AC22).
- Record the Owner's reading of the `poor` answers in `owner_review_records.py` (M6-AC25). This is a code file, so it waits for approval.
- Handoff, traceability and the milestone PR (M6-11).

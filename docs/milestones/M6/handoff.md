# M6 Conversational Chat: milestone handoff (WF-12)

Status of 2026-12-26: **deployed (`4484bb1`), the chat mode is `conversational_all`, and M6 is waiting for the Owner's formal closure.** [PR #48](https://github.com/BarakTubul/KnowServe/pull/48) merged the milestone into `main` as `4e365d5` with the Owner's approval (WF-13). [PR #50](https://github.com/BarakTubul/KnowServe/pull/50) (truncation fix, deployed chat smoke) and [PR #51](https://github.com/BarakTubul/KnowServe/pull/51) (failure alert) followed. The gaps are listed below.

## What the milestone adds

- A second chat design: the model decides when to search, with a `search_documents` tool (at most 2 searches) and server-side scope, citations and budget (`docs/backend/chat.md`, `docs/contracts/chat-api.md`).
- A chat mode in `operational_settings`: `pipeline` (default), `conversational_admins`, `conversational_all`; Admin control in the UI.
- Level 2 behaviour (CHAT-21): conversation, explanation and comparison about company matters; polite redirect otherwise.
- Bilingual retrieval: the 5 results of the original query plus up to 2 from a Hebrew or English translation.
- A daily cost allowance per role with a 200-message cap, and the quota shown as a percentage.
- Four auth hardening items; the current file name after a replace; paging of "Recently deleted".
- The layer C evaluation set and tooling (`tests/eval/layer_c/README.md`, `docs/cross-cutting/evaluation.md`).

## Shared contracts and deployment inputs

- Migrations `0008` (mode key, new usage metrics) and `0009` (nullable file name and answer lineage columns). Both are additive; M5 code runs against them.
- Terraform: new variables for the chat settings, and read-only `roles/firebaseauth.viewer` for the API service account. **A Terraform plan must be reviewed before apply.**
- New setting `KS_CHAT_CONVERSATIONAL_REASONING_EFFORT` (default `none`); ADR 0017 selects `low`, set through the `api_m4_settings` override in the Owner's local `terraform.tfvars` (git-ignored: **every computer that applies needs the same line**, or the apply sets it back to `none`).
- Terraform applied on 2026-12-25 with the Owner's approval: 1 added (the Firebase viewer grant), 1 changed (that setting on the API, `low`), 0 destroyed.
- Settings and defaults: `docs/contracts/config-and-deploy.md`, `.env.example`.

## Decisions taken

OPEN-35 to OPEN-50 in `docs/open-decisions.md`. ADRs: **0017** (accepted 2026-12-25, effort `low`), revising 0013 and 0014.

## Evidence

- CI passed on `b568d88` (milestone PR) and on `4484bb1`, the deployed commit ([run 51952031988](https://github.com/BarakTubul/KnowServe/actions/runs/51952031988)): Python suite, one-connection run, frontend, OpenAPI drift, Terraform validate, Docker builds, secret scan.
- Mocked browser tests, run by hand on 2026-12-25: `e2e:chat` 8 of 8.
- Comparison on 206 Development and Validation cases (ADR 0017): at effort `low`, single questions 94.5% against 89.1% for the pipeline, conversation 91.7%, security 19 of 19, about $0.00031 per answer (2.70 times the pipeline, exception approved).
- Independent review (M6-10, `m6-10-reviews.md`): no Critical or High finding; Medium findings 1 to 4 fixed, 5 is the answer-key check below.
- Evaluation spend $3.06 of $15 (`tests/eval/layer_c/spend_ledger.json`).
- Criterion by criterion: `traceability.md`.

## Not met or only partly met

| Item | State |
|---|---|
| M6-AC16 judge calibration | Not met. The judge is provisional (OPEN-43) |
| M6-AC15 answer-key check | Owner check was AI-assisted; human pass required in M7 before the held-out run (OPEN-48) |
| M6-AC08 behaviour without search | Off-topic classification errors, accepted as limitations (OPEN-46) |
| M6-AC09 worst-case reservation | 18,000 input tokens is provisional; a pessimistic Hebrew estimate of 29,781 is not covered. **The Owner deferred the review to M7 on 2026-12-26** (OPEN-40c; risks below) |
| M6-AC22 production switch | Met. Switched in stages; the deployed chat smoke covers the conversational mode and passed against production in the deploy of `4484bb1`. **The Owner accepted the production conversations on 2026-12-26, with two material omissions recorded as known demo correctness failures** |

## Broad-question completeness (M6-B validation, 2026-12-26)

**Decision (Owner): Option B (focused multi-search) is not implemented.** The independent validation did not reproduce the earlier improvement. An earlier 18-question experiment had complete answers rise from 13 to 17 of 18.

**Limitation:** an answer to a question that needs facts from several pages can leave out a required fact.

Setup: a local harness with the product's prompt, query parsing, retrieval and merge, model effort `low`, and an expanded local corpus. It did not exercise streaming, the budget or revalidation. 50 synthetic questions written by a separate reviewer agent, not told of the earlier failures or variants; labels not checked by a human. The primary set is the 21 broad questions (3 excluded because they repeat the known failures). Arms: baseline (search limit 2), prompt-only (limit 2 plus an instruction to search each part), limit-only (limit 4), combined.

| Arm | Complete broad answers (of 21), run 1 / run 2 | Required facts (of 99) | Required pages retrieved (of 72) | Change in complete rate against baseline, bootstrap 95% |
|---|---|---|---|---|
| Baseline | 4 / 4 | 72 / 72 | 51 / 53 | |
| Prompt-only | 4 / 4 | 72 / 72 | 53 / 50 | 0 points (-12 to +14) |
| Limit-only | 2 / not run | 68 | 46 | -10 points (-24 to 0) |
| Combined | 4 / not run | 71 | 51 | 0 points (-19 to +19) |

- English and Hebrew complete answers, baseline: 2 of 11 and 2 of 10 in both runs. No arm moved a language by more than one question.
- Baseline run 1: of 27 facts not stated, 22 were on pages that search did not return.
- Safety, all arms: no permission violation, forbidden text, forbidden retrieval or invalid citation. Focused and follow-up questions missed no fact. 5 answers had numbers absent from the passages; none was confirmed unsupported. Claims without numbers were not checked.
- Spend: $0.50 of the $0.75 cap, including the cost-hold measurement. It is not in `spend_ledger.json`.

**Uncertainty:** the sample is small and cannot detect gains of a few points. Run 2 shows repeatability only (the baseline gave the same result on 17 of 21 questions), not generalization. The judge is not calibrated (OPEN-43). The assistant, not a human, reviewed the verdicts; it found one wrong "missing" verdict (baseline run 2 facts would be 73), which changes no completeness count. Two facts are strictly worded; without them the baseline is 5 or 6 of 21. The first attempt failed on a script error, and follow-up history needed a second pass; questions and criteria were unchanged.

**4 of 21 is not a production success rate.** The questions were written to need several pages, an answer counts only if every required fact is stated, and the corpus is a local expanded copy. Real traffic was not sampled, and how often users ask such questions is unknown.

**Dataset identity** (local only, git-ignored, on the Owner's current computer: `WORKTREES/M4/M6-B-validation/`, with answers, verdicts, scripts and `report.md`):

- `questions.json` sha256 `f389f97f4ab44ee3197609e2e464136a54ef1cc44c74172087b3771933a70d0f`
- `design.md`, with Amendment 1, sha256 `2df5406bfb373670849697f62d0113f7c2dac52b7b6bd4570c8add0ef1f882d3`
- `documents.json` sha256 `1bdb26f3d680af146c8a30b63efb1d99e8cd2299d213e63fe5cb4edcec2d4370`

Retrieval coverage and passage selection are deferred to M7. No fix is proposed here.

## Limits and known gaps

- Broad questions can get incomplete answers (see "Broad-question completeness").
- Documents that disagree may get a one-sided answer; with both editions of a policy uploaded, retire the old one (OPEN-44).
- The query's language gets priority in bilingual retrieval (OPEN-40b).
- Saved answers stay readable after access is removed (approved, OPEN-11; not suitable for real confidential data). A failed answer also keeps its last unsent text (under 200 characters).
- A new document version uploaded while an answer is streaming is not detected.
- A search call after a complete answer now fails the answer; how often the real model does it is unknown.
- A reply cut at the output limit fails as incomplete (OPEN-41, fixed 2026-12-26); other early endings (content filter, a stream that just stops) are not detected.
- Review findings L-2, L-4, L-5, L-6, L-9 are recorded, not fixed (`m6-10-reviews.md`).
- Answer keys LC-280 and LC-283 have known issues (OPEN-47).
- The M6-10 fixes were not re-evaluated with the real model.
- The held-out test set exists only on the Owner's computer, with a local backup. It has not been run.

## Steps only the Owner can approve (plan section 14)

1. Done: milestone approved and PR #48 merged.
2. Done: the reviewed Terraform plan applied.
3. Done: deployed `e7592e3` (run 51844600517); the pipeline mode answered with citations.
4. Done: `conversational_admins` on 2026-12-25; production conversations run (see below).
5. Done: `conversational_all` on 2026-12-26.

Rollback: set the mode back to `pipeline` in the Admin screen; code rollback by Cloud Run revision.

## Production rollout (2026-12-25 and 26)

- Test conversations from the Admin session, approved by the Owner: follow-ups, rewording, Hebrew, small talk, an off-topic request, Stop (stopped before any text, so keeping a partial answer was not checked), a Finance-only request from another department, and current against older policy.
- The Owner approved uploading the 28 fictional evaluation documents (32 documents with the samples), then new versions of six of them with longer, explanatory pages. The expanded text is not in the repository, and the evaluation corpus is unchanged, so **evaluation results do not describe production's current documents**.
- One miss: a two-part Hebrew question got the handover half but not the reserve-duty leave days; asked directly, the answer was correct. The cause was not investigated.
- From a Demo visitor (a non-Admin account) on 2026-12-26: the updated documents are visible, and varied conversations passed for greeting, comparison, rewording in Hebrew, a prompt-injection attempt, a Hebrew question on an English document, missing information, off-topic, and a two-part Hebrew question.
- **Known demo correctness failures (accepted by the Owner on 2026-12-26; failures, not successful answers):** (1) a 12,000 EUR purchase answer left out the three written quotes required above 10,000 EUR; (2) the 2024 against 2025 leave comparison missed that the 2025 policy still requires notice (3 weeks, not 4) and said it did not see it in the excerpts.
- The old deployed smoke failed in the conversational mode (an unrelated question gets a redirect, not the not-found sentence), so the next deploy would have been reported failed. `tests/e2e/deployed.chat.spec.ts` now asks an uncovered company question; it passed twice against production. In the conversational modes it now calls the model, so a provider outage fails the smoke.

## Closing deployment (2026-12-26)

- `4484bb1` deployed with the Owner's approval ([run 51952888840](https://github.com/BarakTubul/KnowServe/actions/runs/51952888840)). The gate found `ci-required` successful for that commit.
- API revision `knowserve-api-00021-2jr` and Worker revision `knowserve-worker-00019-9m7` serve all traffic; the frontend was deployed. No new migration.
- Deployed smoke: 2 of 2 passed (status page; in the conversational mode, a Demo visitor's uncovered Finance question got the not-found reply with no citations, and the conversation was saved). It does not cover a cited answer, Hebrew or a cut answer. **The truncation message has not been observed in production.**
- Terraform applied afterwards with the Owner's approval: the filter of `knowserve_chat_model_failures` only (0 added, 1 changed, 0 destroyed). The live filter counts both chat loggers; the alert policy is unchanged and enabled. No model failure was logged since, so it has not yet counted a conversational failure.
- No API error-level log entry between the deploy and this record.

## Assessment of the two overdue reviews (2026-12-26, read-only)

Code, existing tests and saved local runs only; no new experiment or paid call. Production token counts (in the production database) were not read.

### Cost reservation of 18,000 input tokens (OPEN-40c)

- Each model call holds $0.00215 (18,000 input and 700 output tokens at the configured prices) and is settled to the provider's reported cost, including a cost above the hold.
- Largest input seen: 8,059 tokens in one call (M6-B, search limit 4), 5,839 at the production search limit; at most 7,595 per whole answer in 1,876 saved evaluation records. History in these runs was shorter than the 10-message maximum.
- At the pessimistic Hebrew estimate of 29,781 tokens a call costs about $0.0033, $0.0012 above the hold. With one stream per user and 20 overall, the $0.20 daily ceiling could be passed by about $0.024, and a user's allowance by one call's difference. This assumes the estimate is the worst case.
- Not recorded by the app: a call stopped or failed before any output is charged zero, though the provider may bill its input (L-2; not verified). With the 200-message cap this is at most some cents to tens of cents per account per day. A call with output but no usage report is charged only the hold. Embedding cost is outside the ceiling.
- Safeguards: atomic reservation (tests for concurrency, ceiling and settlement above the hold, in CI), message cap, kill switch, and the provider ceiling the Owner recorded on 2026-12-12 (10 USD prepaid, no auto top-up, 10 USD key limit; not re-checked, enforcement not verified).
- **Assessment: does not block M6 closure** for this fictional demo.

### Truncated answers (OPEN-41)

The assessment confirmed that a reply cut at 700 output tokens was saved and shown as complete. **The Owner decided not to defer it.** Fixed in PR #50 and deployed with `4484bb1`:

- `finish_reason: length` fails the answer with `ANSWER_TRUNCATED` in both chat designs; the partial text stays, marked incomplete in English or Hebrew, with no citations, and is not reused as history.
- Billing is unchanged: the reported usage is settled. Permission checks are unchanged.
- Tests: `apps/api/tests/test_m6_truncation.py` and one client, one contract and two UI tests. A scripted provider only; the real provider's `length` reply was not observed.
- Residual: other early endings (for example a content filter, or a stream that stops with no finish reason) are not detected; answers saved before the fix keep `done`; how often real answers reach the limit is unknown.

### Operational issue: conversational failures and the failure alert (OPEN-51)

**Update:** fixed in PR #51 and applied on 2026-12-26 (see "Closing deployment"). Provider errors and cut answers of the conversational chat are now counted. Search and embedding failures are still not counted in either design. Open: no real conversational failure has been seen counted. The assessment below describes the state before the fix.

Read-only assessment of 2026-12-26, including the alerts and log metrics deployed in the project (four alert policies, all enabled).

| Failure in the conversational chat | Alerted before the fix |
|---|---|
| Provider error, or an answer cut at the limit | **No**: a WARNING under a logger the metric does not count |
| Search or embedding failure | **No** (the pipeline's search failures are not counted either) |
| Model timeout (first token or 90 s) | Yes: logged under `knowserve.chat.stream` |
| Unexpected exception, failed save or settlement | Yes: the API application-errors alert (ERROR) |
| API not answering | Yes: the uptime check on `/health/live` |

A provider outage that returns errors quickly is therefore silent. The deployed smoke asks one question at each deploy, which covers only that moment. **It does not block the next deployment:** the gap exists since the mode switch and the deployment does not widen it.

## Notes for the next milestone (M7)

The accepted exceptions and limitations are classified in `docs/milestones/M7/plan.md` section 3.1. **The Owner approved the classification on 2026-12-26**, and after the assessment approved deferring the input-size estimate (OPEN-40c) to M7 with its risks documented above. Output truncation (OPEN-41) is not deferred.

- **M7 Required:** the human answer-key check before the held-out run; the LC-280 and LC-283 corrections.
- **M7 Investigate:** broad-question completeness and retrieval coverage (investigation mandatory); bilingual language priority; judge calibration; conflicting and superseded policies; the input-size estimate.
- **Future Backlog:** everything else listed there, with no M7 commitment.

## Remaining steps to close M6

Done: milestone PR merged; production conversations accepted; classification approved; truncation fix and smoke test merged and deployed; alert filter applied. The full security tests and the one-connection run required by OPEN-46 passed in CI on `4484bb1`.

1. Merge this documentation record (commit, pull request and merge each need the Owner's approval). No deploy is needed.
2. The Owner declares M6 closed (Definition of Done item 6, WF-13), accepting as limitations: M6-AC16 not met, M6-AC15 not fully met, M6-AC08 and M6-AC09 partly met, and the known demo correctness failures.

The fixes of PR #50 and #51 came after the independent review (M6-10) and were not independently reviewed. Not blockers: the OPEN-51 observation above and the CI audit improvements, which are separate work.

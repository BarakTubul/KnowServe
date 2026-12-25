# M6 Conversational Chat: milestone handoff (WF-12)

Status of 2026-12-25. [PR #48](https://github.com/BarakTubul/KnowServe/pull/48) **merged into `main` as `4e365d5` with the Owner's approval (WF-13)**, with the gaps listed below. **Not deployed; the mode switch is not authorized** (M6-AC22).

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
- Terraform plan from `4e365d5` on 2026-12-25, not applied: 1 to add (the Firebase viewer grant), 1 to change (that setting on the API, `low`), 0 to destroy; image unchanged.
- Settings and defaults: `docs/contracts/config-and-deploy.md`, `.env.example`.

## Decisions taken

OPEN-35 to OPEN-50 in `docs/open-decisions.md`. ADRs: **0017** (accepted 2026-12-25, effort `low`), revising 0013 and 0014.

## Evidence

- CI passed on `b568d88`: Python suite, one-connection run, frontend, OpenAPI drift, Terraform validate, Docker builds, secret scan.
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
| M6-AC09 worst-case reservation | 18,000 input tokens is provisional; a pessimistic Hebrew estimate of 29,781 is not covered (OPEN-40c) |
| M6-AC22 production switch | Pending |

## Limits and known gaps

- Documents that disagree may get a one-sided answer; with both editions of a policy uploaded, retire the old one (OPEN-44).
- The query's language gets priority in bilingual retrieval (OPEN-40b).
- Saved answers stay readable after access is removed (approved, OPEN-11; not suitable for real confidential data). A failed answer also keeps its last unsent text (under 200 characters).
- A new document version uploaded while an answer is streaming is not detected.
- A search call after a complete answer now fails the answer; how often the real model does it is unknown.
- Output truncation by the provider is not detected.
- Review findings L-2, L-4, L-5, L-6, L-9 are recorded, not fixed (`m6-10-reviews.md`).
- Answer keys LC-280 and LC-283 have known issues (OPEN-47).
- The M6-10 fixes were not re-evaluated with the real model.
- The held-out test set exists only on the Owner's computer, with a local backup. It has not been run.

## Steps only the Owner can approve (plan section 14)

1. Done: milestone approved and PR #48 merged.
2. Apply the reviewed Terraform plan (with the effort override).
3. Deploy: migrations first, then API and Worker. The mode stays `pipeline`. A small paid smoke run at effort `low` is recommended before switching.
4. Switch to `conversational_admins`; run production conversations (follow-ups, Hebrew, small talk, off-topic, Stop).
5. Switch to `conversational_all`; run the chat smoke in that mode from then on.

Rollback: set the mode back to `pipeline` in the Admin screen; code rollback by Cloud Run revision.

## Notes for the next milestone (M7)

See `docs/milestones/M7/plan.md`. In particular: the human answer-key check and the key corrections before the held-out run; judge calibration or an explicit decision to keep it provisional; the bilingual language policy; conflict and supersession handling; the input-size estimate.

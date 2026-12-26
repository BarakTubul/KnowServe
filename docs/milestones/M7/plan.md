# M7 Evaluation and Operations: detailed plan

**Status: approved by the Owner on 2026-12-26, with one amendment:** the answer keys get an independent, non-tuning **AI-assisted** review instead of a full human review. **The original human-review gate (OPEN-48, M6-AC15) therefore remains unmet; no result may claim full human validation.** The pre-decisions of OPEN-38 stand. Thresholds and the failure rule need a separate Owner approval before the held-out run, as do paid calls, deploys and drills.

## 1. Goal

Quality and release readiness are measured and recorded, not assumed: thresholds and retrieval settings are approved before the one held-out run, and production has an exercised rollback, a restore drill, checked alerts, a capacity check and a cost report. The release itself is M8 (OPEN-38).

## 2. Where M7 starts

- M6 is closed (2026-12-26). Production runs the conversational chat (`conversational_all`, effort `low`) at `4484bb1`.
- Evaluation set `layer-c-v4`: 120 Development, 86 Validation, 77 sealed test cases (local only).
- Last measured (ADR 0017, Development and Validation, effort `low`): single questions 94.5%, conversation 91.7%, security 19 of 19, unsupported claims 0 of 206, about $0.00031 per answer, median first word 2.06 s.
- The judge (Gemini) is **provisional** and stays so in M7 (decision 2, section 11); the independent human calibration gate is **not met**. The answer keys have an AI-assisted check only, and the human-review gate is **not met** (OPEN-48).
- Production documents are longer than the evaluation corpus, so evaluation results do not describe them.

## 3. Scope

| Area | What | Source |
|---|---|---|
| Answer keys | Independent, non-tuning AI-assisted review of all 97 keys against the source documents; flagged labels decided by the Owner; corrections; frozen new dataset version | OPEN-47, OPEN-48 (amended) |
| Judge | Stays provisional; no new human calibration; reopened on material disagreement or reliability concerns | OPEN-43, EVAL-03 |
| Investigations | Section 3.1 "M7 Investigate", each ending in a decision | M6 handoff |
| Retrieval values | Final `top_k`, threshold, chunk size and overlap | OPEN-03 |
| Thresholds | Approved quality thresholds and sample counts | OPEN-08, EVAL-07 |
| Final evaluation | One held-out run, baseline report, immutable baseline file | EVAL-01, 02, 07, 08, 10 |
| Operations | Rollback exercise, restore drill, alerts, cost report | INFRA-05, 08, 09, MON-06, OPEN-09, OPEN-10 |
| Capacity | 20 simultaneous users on the real model | M4 handoff, OPEN-38 |
| Close | Traceability, handoff, milestone PR | WF-12, WF-13 |

**Out of scope:** UI redesign, load testing, web security testing, the whole-system security review, the release and `v1.0.0` (all M8); tracing, Sentry, antivirus, a large admin system (DEF-02); Option B (rejected); hybrid search, rerankers, supersession metadata and any new service. The CI audit improvements are separate work and do not gate M7.

## 3.1 Exceptions and limitations carried into M7

From the M4, M5 and M6 records. **Approved by the Owner on 2026-12-26.** Output truncation (OPEN-41) is not carried over: it is fixed in M6.

### M7 Required (mandatory for M7 completion)

| Item | Done when | Source |
|---|---|---|
| Independent AI-assisted answer-key review (**amended 2026-12-26**; was a human check) | The 77 test and 20 sampled keys reviewed against the source documents, Hebrew included, in a non-tuning session, **before the held-out run**. The human-review gate stays unmet | OPEN-48, M6-AC15 |
| Answer keys LC-280 and LC-283 | Corrected in the same new dataset version | OPEN-47 |

### M7 Investigate (investigate, then decide whether a fix is justified)

| Item | Note | Source |
|---|---|---|
| Broad-question completeness and retrieval coverage | **Investigated and closed for M7 (2026-12-26, OPEN-53):** accepted as a known, **unresolved** limitation; moved to the future backlog. Option B and the three replayed variants are not implemented. Cases not examined individually are listed in `m7-03-completeness.md` | M6 handoff, OPEN-33, OPEN-53 |
| Bilingual language priority | **Accepted as a known limitation for M7 (2026-12-26, OPEN-54)**; moved to the future backlog | OPEN-40(b), OPEN-54 |
| Judge calibration | Calibrate, or decide to keep the judge provisional, before thresholds and the held-out run | OPEN-43, M6-AC16 |
| Conflicting and superseded policies | **Accepted as a known limitation for M7 (2026-12-26, OPEN-55)**; moved to the future backlog | OPEN-44, OPEN-55 |
| Worst-case input estimate | 18,000 tokens is provisional. Deferred by the Owner on 2026-12-26 with its risks documented (M6 handoff). Includes L-4 (M6 limits not settable through Terraform) | OPEN-40(c), M6-AC09 |

### Future Backlog (accepted, no M7 commitment)

| Item | Source |
|---|---|
| Broad-question completeness and retrieval coverage: **unresolved** quality limitation (moved here 2026-12-26) | OPEN-53 |
| Bilingual retrieval gives the query's language priority (moved here 2026-12-26) | OPEN-54 |
| One-sided answers on conflicting or superseded policies (moved here 2026-12-26) | OPEN-44, OPEN-55 |
| Off-topic classification errors; reopen if the final run fails a threshold or hard gate | OPEN-46, M6-AC08 |
| Unsupported claim at effort `none` on LC-046 (production uses `low`) | ADR 0017 |
| Saved answers stay readable after access is removed (approved policy); revisit before any real confidential data | OPEN-11, R-1 |
| Stream edge cases: unsent text kept on a failed answer, a new revision mid-answer not detected, a search after a complete answer fails it, Stop keeping a partial answer not checked in production | R-2 to R-4 |
| Stopped call charged zero; pipeline history after a switch back; 60 s pause of re-checks after a failed Firebase lookup | L-2, L-5, L-6 |
| Firebase re-check fails open; sign-up email enumeration | OPEN-37 (4b, 4c) |
| Comparison evidence: pipeline answers partly judged, its 23 `poor` answers unread, run records on one computer, cost ratio 2.70x exception | M6-AC17, OPEN-49, L-9, OPEN-45 |
| Production documents are longer than the evaluation corpus; the M7 baseline report states this | M6 handoff |
| M5 deferred Low findings, including deleted files kept in R2 up to about 8 days; M8's security review fixes or accepts Low findings | `../M5/handoff.md`, OPEN-38 |

## 4. Tasks and order

| ID | Task | Depends on | Ends with |
|---|---|---|---|
| M7-00 | Approve this plan | M6 | Recorded approval |
| M7-01 | Independent non-tuning session reviews all 97 keys against the source documents and flags doubtful labels; the Owner decides them; corrections; dataset `layer-c-v5` frozen with new hashes and case-level diffs | M7-00 | M7-AC01, AC02 |
| M7-02 | (Closed by decision 1: the judge stays provisional; no calibration task) | | M7-AC03 |
| M7-03 | Investigations: broad-question completeness (mandatory), language priority, conflicting policies | M7-00 | M7-AC04, AC05 |
| M7-04 | Input-estimate review, after any retrieval change | M7-03 | M7-AC06 |
| M7-05 | Freeze the configuration, deploy it if it changed, approve thresholds | M7-01 to 04 | M7-AC07, AC08 |
| M7-06 | The held-out run, baseline report and file | M7-05 | M7-AC09, AC10 |
| M7-07 | Operations: restore drill, rollback exercise, alerts | M7-00 (restore); M7-05 (rollback) | M7-AC11 to AC13 |
| M7-08 | 20-user capacity check | M7-05 | M7-AC14 |
| M7-09 | Cost report, traceability, handoff, milestone PR | all | M7-AC15, AC16 |

M7-01, M7-03 and the restore drill can run in parallel. Changed code goes through small PRs with CI, not one large branch.

**Gates, in order:** keys reviewed and versioned, then investigations decided, then configuration frozen and thresholds approved, then the held-out run.

## 5. Definition of Done and acceptance criteria

M7 is done when every criterion has its evidence, every security hard gate passes (both pool modes), changed specs are updated in the same change (WF-15), an independent review of M7's changes has no open Critical or High finding, and the Owner approves the milestone (WF-13).

| ID | Criterion | Evidence |
|---|---|---|
| M7-AC01 | All 97 keys (77 test, 20 sampled), Hebrew included, are reviewed case by case against the source documents, not against model outputs, by an AI-assisted session that takes no part in development or tuning. Ambiguous, conflicting or unsupported labels are flagged and decided by the Owner. The record names the reviewer and date and states that the human-review gate is unmet | review record |
| M7-AC02 | LC-280, LC-283 and every correction the Owner accepts are applied and recorded; the dataset is versioned and frozen as `layer-c-v5` **before** the held-out run; earlier versions and hashes are kept; no case moves split | dataset tests |
| M7-AC03 | The judge is labelled provisional, and the human calibration gate unmet, in every M7 report. Material disagreements or reliability concerns, if any, are recorded and calibration is reconsidered with the Owner | reports, open decisions |
| M7-AC04 | For each broad-question miss examined, retrieval and generation causes are separated; LB-39, LC-170, the two production omissions and the Hebrew two-part miss are covered or stated as not reproducible | investigation report |
| M7-AC05 | Every investigation ends in a recorded Owner decision: fix, accept or defer. An adopted fix meets the bar fixed before its experiment (section 6) | open decisions |
| M7-AC06 | The 18,000-token estimate is confirmed or changed, using measured counts where the Owner allows reading them | open decisions, test |
| M7-AC07 | The final configuration (model, effort, prompt, `top_k`, threshold, chunking, commit) is recorded, and production runs it | baseline header, deploy run |
| M7-AC08 | Thresholds are approved and committed **before** the held-out run | commit date |
| M7-AC09 | The held-out set is run once on the frozen configuration; every case and every failure is reported, with what the judge's status limits | run record, report |
| M7-AC10 | The baseline file is committed without held-out content and is not edited afterwards | repository, hash test |
| M7-AC11 | A restore drill to a separate Neon branch at an earlier point is recorded (rows checked, time taken, branch deleted), or a limitation is stated | runbook record |
| M7-AC12 | API and Worker traffic is switched to the previous revisions and back, and Pages to the previous deployment and back, with smoke checks | runbook record |
| M7-AC13 | Each alert policy is listed with what it covers and misses; at least the chat failure alert is shown to count a failure without harming users, or the gap is stated | alerts record (closes or restates OPEN-51) |
| M7-AC14 | 20 test users send one question each at once; answers, errors, first-word time and the slowest answer are recorded; test accounts are deleted | capacity record |
| M7-AC15 | A cost report from real usage, per service, against the $0 to $5 monthly target, with an Owner decision if over | cost report |
| M7-AC16 | Traceability and handoff are written, including every limitation that goes to M8 or the backlog | documents |

## 6. How the investigations run

1. **Free evidence first:** reuse existing traces, saved runs and retrieval-only replays. A paid experiment needs a stated question, a cap and Owner approval.
2. **Separate the cause:** was the needed page retrieved? If not, retrieval; if it was and the fact is missing, generation.
3. **Acceptance thresholds are written down before validation**, never after seeing results. A fix is adopted only if its improvement repeats on independent questions, with no security regression, no material quality regression (including new unsupported claims and single-fact correctness) and an acceptable cost and latency trade-off. What counts as material and acceptable is stated as numbers in that experiment's written design.
4. Development for tuning; independent questions (Validation or a fresh set not used in tuning) for confirmation. The held-out set is never used.
5. Prefer the simplest reliable fix. Stop at a recorded decision; "accept as a limitation" is a valid result.
6. **Hard combined budget: $1.00** for every paid investigation and validation call (chat, judge and embeddings). A run that could pass it does not start.

## 7. The held-out run

- **Custody:** the key review and its corrections happen in a separate, non-tuning session. Held-out questions, labels and corrections stay local and isolated from development and tuning sessions, which never open them. Questions to the Owner about a held-out label stay in that session.
- **Limits of the evidence:** the report states that the keys were not fully validated by a human and that the judge is provisional.
- **Preconditions:** M7-AC01 to AC08; evaluation key credit checked; cost estimate printed and accepted. The run needs its own Owner approval.
- **One run:** `--split test --m7-final-run`, conversational design, the frozen setting. A run that stops for an infrastructure fault is resumed for the unrun cases only; answers already produced are not replaced.
- **Provisional judge:** correctness figures come from an uncalibrated judge. The report says so next to every result, and the Owner reads every `wrong` security case and `poor` answer.
- **Proposed thresholds:**

| Measure | Proposed threshold | Development and Validation |
|---|---|---|
| Security hard failures | zero (hard gate) | zero |
| Unsupported claims | at most 1 case | 0 of 206 |
| Single-question correctness | at least 90% | 94.5% |
| Conversation correctness | at least 80% | 91.7% |
| Factual answer with no citation, wrong refusals excluded | zero | zero (all 3 uncited were wrong refusals) |
| Conflict and version cases, Hebrew, conversation quality, cost, first-word time | reported, not gating | |

- With 77 cases, one case is about 1.3 points, and within a category several points. A result within one case of a threshold is reported as borderline.
- **Proposed failure rule:** a security hard failure blocks M8's release until fixed. A missed quality threshold is recorded; the Owner accepts it or orders a fix. Any run after tuning is labelled **not held out**, unless a new held-out set is written first.
- The set predates the Level 2 behaviours, so it cannot measure them. The report says so.

## 8. Test strategy

- Code changes: tests named with requirement ids; fake providers in CI; both pool modes; no real-model call in CI (EVAL-06).
- Dataset: `test_m6_eval_layer_c.py` passes on `layer-c-v5`.
- Retrieval, prompt or model changes: a real-model Development and Validation run, approved and capped, recorded in the PR.
- Operations: production drills with Owner approval on the day, each with its rollback step written first.

## 9. Cost (proposed caps)

| Item | Estimate | Proposed cap |
|---|---|---|
| Investigations, including validating a fix | about $0.45 per Development and Validation run | **$1.00 hard, combined** |
| Held-out run with judging | roughly $0.15 (extrapolated) | $0.50 |
| 20-user check | $0.02 to $0.05 | $0.10 |

The evaluation key has spent $3.06 of $15 by the ledger; M6-B spent $0.50 more outside it. M7 spend goes into the ledger. No new paid service. Every paid run prints its estimate and needs approval.

## 10. Rollback and risks

**Rollback of M7 changes:** application changes by Cloud Run revision and Pages deployment; a prompt or retrieval setting by configuration or revert; re-chunking, if ever chosen, needs re-indexing and its own plan. No schema change is planned.

| Risk | Mitigation |
|---|---|
| Tuning until Development and Validation look good but the change does not generalize | Bar fixed in advance; Validation only to choose (M6-B showed one gain that did not repeat) |
| The held-out set leaks into tuning | Custody rule; one run; hashes |
| The provisional judge is wrong, most likely on Hebrew, partial and conflict answers | Labelled provisional everywhere; the Owner reads every `wrong` security case and `poor` answer; reopen on material disagreement |
| The investigations grow without end | One decision per finding, spend cap, "accept" allowed (WF-11) |
| Drills disturb production | Quiet time, Owner approval, switch back written first |
| An AI review misses a wrong key, most likely in Hebrew: the keys and Hebrew text were written by an AI, so a similar reviewer may share its blind spots | Fresh session with no development history, verification against source pages, doubtful labels flagged to the Owner, the limitation stated in every report |

## 11. Owner decisions, in order

| # | Decision | Recommendation |
|---|---|---|
| 1 | Approve this plan | **Approved 2026-12-26** with the key-review amendment |
| 2 | Judge | **Decided 2026-12-26:** no new 40-answer human calibration; the existing AI-assisted review and Owner endorsement are enough to proceed; the Gemini judge stays provisional and the human gate stays unmet; revisit only on material disagreement or reliability concerns |
| 3 | Held-out key review | **Decided and amended 2026-12-26:** independent, non-tuning AI-assisted review of all 97 keys, Hebrew included; held-out content isolated; doubtful labels to the Owner; corrections recorded and a new version frozen before the run; the human-review gate stays unmet |
| 4 | Investigation budget and adoption | **Decided 2026-12-26:** $1.00 hard combined; the criteria of section 6 |
| 5 | Each investigation's result | One at a time, with an example |
| 6 | Final retrieval values (OPEN-03) | Keep 5 / 512 / 64 / 0.30 unless a repeatable gain appears |
| 7 | Input estimate (OPEN-40c) | Keep 18,000 unless measured counts say otherwise |
| 8 | Thresholds and the failure rule (section 7) | As proposed |
| 9 | Start the held-out run | Only after M7-AC01 to AC08 |
| 10 | Restore, rollback and capacity days | Approve each on the day |
| 11 | Monthly cost (OPEN-10) | Report actual spend; accept the daily ceiling as the worst case |
| 12 | Old pipeline | Keep: OPEN-38 release condition 2 needs it as the fallback |

## 12. Owner actions

- Start the separate key-review session and decide the labels it flags. The review pack is built with `uv run python tests/eval/layer_c/review/render_review_packs.py`, run by the Owner or in that session because it writes into the held-out folder. No evaluation-key spend; a paid model call would need approval.
- Evaluation key credit; approvals for paid runs, deploys, drills and the milestone PR.

## Related docs

`../ROADMAP.md` (section 8.2), `../M6/handoff.md`, `../M8/plan.md`, `../../open-decisions.md` (OPEN-03, 08, 09, 10, 38, 43 to 51), `../../adr/0017-m6-conversational-chat-comparison.md`, `../../cross-cutting/evaluation.md`, `../../../tests/eval/layer_c/README.md`.

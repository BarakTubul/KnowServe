# M7 Evaluation and Operations: draft outline

**Status: draft outline, not approved.** The Owner split the old M6 into M6 Conversational Chat and M7 Evaluation and Release on 2026-12-16 (OPEN-35, decision 1). This outline collects what M7 owns so it is not lost. The detailed plan (acceptance criteria, allocation, test strategy, cost, rollback) is written and approved at the start of M7 under WF-16, after M6 merges. The source text is `../ROADMAP.md` section 8.2.

## 1. Goal

Quality and release readiness are measured and recorded, not assumed. Thresholds and the final retrieval settings are approved, and production has a tested rollback, a recorded restore attempt or stated limitation, alerts and a cost report.

## 1.1 Pre-decisions (OPEN-38, 2026-12-22)

- **Renamed Evaluation and Operations.** The release, the whole-system security review, load testing and web security testing move to M8 (UI and Release), so they run on the final UI.
- **Restore:** a drill to a separate Neon branch at an earlier point in time; production untouched.
- **Rollback:** a traffic switch to the previous Cloud Run revisions and Pages deployment and back, with Owner approval on the day.
- **Capacity:** 20 test users each send one question at once on production; about $0.02-0.05; Owner approval on the day.
- Still decided after M6: thresholds and sample counts (OPEN-08), final retrieval values (OPEN-03), the cost decision (OPEN-10).

## 2. Where M7 starts

- M6 is merged: conversational chat is live behind the chat mode, the evaluation set exists with its sealed test set. The AI judge is **provisional**: the 85% human calibration was not met (OPEN-43).
- The model is chosen in M6-07 (ADR 0017). M7 does not reopen it unless the final run fails a hard gate.

## 3. Scope (from ROADMAP 8.2 and OPEN-35 decision 7)

| Area | What | Source |
|---|---|---|
| Final evaluation | One run on the held-out test set, never used for tuning; the baseline report; the immutable baseline file | EVAL-01, EVAL-02, EVAL-07, EVAL-08 |
| Thresholds | Approved quality thresholds and sample counts, using the M6 judge | OPEN-08 |
| Retrieval values | Final `top_k`, threshold, chunk size and overlap, chosen on the validation set before the test run | OPEN-03 |
| Retrieval miss | LB-39 (a definition not retrieved) | OPEN-33 |
| Bilingual language policy | Retrieval priority should follow the authorized documents' languages and relevance, not the query's language (M6 adopted 5 plus 2 and deferred this) | OPEN-40(b) |
| Answer-key corrections | LC-280 and LC-283, in the next dataset version | OPEN-47 |
| Human answer-key check | Required **before the held-out run**: a case by case human pass over the 77 test and 20 sampled keys, Hebrew by a fluent reader (M6 check was AI-assisted) | OPEN-48, M6-AC15 |
| Conflicting sources | Conflicting policies, versions of the same document, contradictions from extra details (old M6-06) | M4 handoff |
| Operations | Rollback exercised once; backup and restore attempt or stated limitation; alerts reviewed; final cost report | INFRA-08, INFRA-09, MON-06, OPEN-09, OPEN-10 |
| Capacity | 20 simultaneous users on the real model | M4 handoff |
| Security | Remaining M5 Low findings; a final independent review of the whole system; every hard gate re-run on the release candidate | M5 handoff, EVAL-05 |
| Release | Release smoke on production, final traceability for the whole project, handoff and the milestone PR | WF-12, WF-13 |

Out of scope: tracing, Sentry, antivirus, a large admin system (DEF-02).

## 4. Draft tasks (renumbered from the old M6 table; final ids come with the detailed plan)

| ID | Objective | Depends on |
|---|---|---|
| M7-00 | Decisions: threshold proposal, sample counts, final retrieval values, LB-39 handling | M6 |
| M7-01 | Conflicting-source answer quality | M6 |
| M7-02 | Final evaluation run on the sealed test set, baseline report, baseline file | M7-00, M7-01 |
| M7-03 | Operations: rollback exercise, restore attempt, alerts, cost report | M6 |
| M7-04 | 20-user real-model capacity check | M6 |
| M7-05 | Security pass: remaining Low findings and the final independent review | M6 |
| M7-06 | Release smoke, final traceability, handoff, milestone PR | all |

## 5. Decisions M7 will need from the Owner

- Quality thresholds and sample counts (OPEN-08).
- Final retrieval values (OPEN-03).
- The measured monthly cost, with a decision if it is over budget (OPEN-10).
- Approval of the restore test and any production change it needs (OPEN-09).
- Approval of the baseline report and the release.

## 6. Owner actions known now

- Credit on the evaluation key for the final run (the M6 key and its $15 limit are reused unless decided otherwise).
- Approve the restore attempt and the rollback exercise in production.

## Related docs

`../ROADMAP.md` (section 8.2), `../M6/plan.md`, `../M4/handoff.md` (Deferred to M6), `../M5/handoff.md`, `../../open-decisions.md` (OPEN-03, OPEN-08, OPEN-09, OPEN-10, OPEN-35), `../../cross-cutting/evaluation.md`.

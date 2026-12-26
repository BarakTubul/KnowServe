# M7 traceability

| Criterion | State | Evidence |
|---|---|---|
| M7-AC01 keys reviewed | Met as amended; **human-review gate unmet** | OPEN-52, `ec1a120`, review records |
| M7-AC02 `layer-c-v5` frozen before the run | Met | `ec1a120`, dataset tests |
| M7-AC03 judge labelled provisional | Met; **human calibration gate unmet** | `freeze.md`, `baseline-report.md` |
| M7-AC04 broad-question misses | **Partly met**: the named past cases were not examined one by one | `m7-03-completeness.md` |
| M7-AC05 investigations decided | Met | OPEN-53, 54, 55 |
| M7-AC06 input estimate | Met: 18,000 kept; production counts not read | OPEN-56, `freeze.md` |
| M7-AC07 configuration recorded and running | Met | `freeze.md`, commit `4484bb1` |
| M7-AC08 thresholds committed first | Met: `14515ba` at 15:27:34 UTC, run started 15:28:26 | git history |
| M7-AC09 one held-out run | Met; aggregate report, cases in the local run record. Conversation gate missed, accepted | `baseline-report.md`, OPEN-57, `test_m7_ac09_*` |
| M7-AC10 baseline committed and unedited | Met | `baseline.json`, `test_m7_ac10_the_committed_baseline_is_not_edited` |
| M7-AC11 restore drill | Met for the database; see limits | `operations.md` |
| M7-AC12 rollback exercise | Met | `operations.md` |
| M7-AC13 alerts | Met with a stated gap | `operations.md` |
| M7-AC14 20-user check | Met, run once | `operations.md` |
| M7-AC15 cost report | Met on estimates | `cost-report.md` |
| M7-AC16 traceability and handoff | Met | this file, `handoff.md` |

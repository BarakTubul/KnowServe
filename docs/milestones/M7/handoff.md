# M7 handoff

**CLOSED by the Owner on 2026-12-27** (OPEN-58), with the exceptions and limitations below. Closing M7 is **not** M8 release approval, and no unresolved check counts as passed. The work merged in PR #56.

## What M7 produced

- Held-out run on the frozen configuration (`4484bb1`): security failures 0, unsupported claims 0, uncited factual answers 0, single questions 95.7% (bar 90%), **conversations 75% (bar 80%, missed, accepted: OPEN-57)**.
- Restore drill, rollback of API, Worker and frontend, alert review, 20-user check, cost report (about 0.75 USD a month).
- Tooling: the judge accepts the final run only with an explicit flag; aggregate baseline report.

## Goes to M8

- The conversation threshold: M8's release conditions require the final run to meet it (OPEN-38). Any rerun after tuning is not held out; a new held-out set would be needed for a held-out claim.
- First word under load: median 10.9 s as timed by the test script, with 20 streams open at once. It needs interpretation before it is read as model or API time (`operations.md`); cause not investigated.
- Chat failure alert never seen counting a real failure (OPEN-51).
- Restore drill did not point the application at a restored database and covers no stored files.
- Demo creation limit stays at 5 an hour per address (Owner, 2026-12-26).

## Accepted limitations and backlog

- Broad-question completeness (OPEN-53), language priority (OPEN-54), conflicting policies (OPEN-55).
- Answer keys reviewed by AI only; the human-review gate is unmet (OPEN-52).
- Judge provisional; human calibration gate unmet.
- The answer graded `poor` in the held-out run has **not** been read by the Owner.
- Past named misses not examined case by case (M7-AC04).
- Production token counts not read (M7-AC06). Google Cloud billing report not read (M7-AC15).

## Operating notes

- Held-out cases, run record and judgment are local only and git-ignored; they are on the Owner's computer.
- After a manual traffic rollback, return with `--to-latest`, or the next deploy gets no traffic.

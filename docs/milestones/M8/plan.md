# M8 UI and Release: draft outline

**Status: draft outline, not approved.** Added by the Owner on 2026-12-22 (OPEN-38). The detailed plan is written and approved at the start of M8 under WF-16, after M7 merges.

## 1. Goal

KnowServe gets a UI designed in Figma, is load-tested and web-security-tested on that final UI, passes a whole-system security review, and is released as `v1.0.0`.

## 2. Where M8 starts

- M7 is closed (2026-12-27, OPEN-58): thresholds approved, the final sealed-test run done **but not passed**, restore and rollback drills recorded, cost reported. Closing M7 is not release approval.

### 2.1 Carried from M7

**Release blocker** (OPEN-38 point 5, condition 1): conversation correctness was **75% (12 of 16) against 80%** (OPEN-57). The 80% bar and the other thresholds are unchanged. That set has been used: a rerun after any tuning is not held out, so a held-out claim needs a new held-out set.

**Known limitations**, not among the eight release conditions. None counts as resolved or passed, and the release notes name those still open:

- Answer keys have no full independent human validation (OPEN-52).
- The Gemini judge is provisional; the human calibration gate is unmet (OPEN-43).
- One answer graded `poor` in the held-out run has not been reviewed.
- Completeness failures remain unresolved (OPEN-53), including earlier named misses never examined case by case.
- The chat failure alert has not been shown to trigger (OPEN-51).
- First word under 20 simultaneous questions needs interpretation (`../M7/operations.md`). The load test below uses a fake model and relies on the M7 check for the real model, so this question stays open for M8.

## 3. Scope, in order

| # | Area | What |
|---|---|---|
| 1 | UI enhancement | Screens designed in Figma (chat, documents, Admin, sign-in), then built in the frontend with tests updated. How designs are made and shared is decided in M8-00 |
| 2 | Load testing | A load tool (for example k6) ramps traffic to find where KnowServe slows down or fails; the limits are recorded. Cost and target environment decided in M8-00 |
| 3 | Web security testing | An automated scanner (for example OWASP ZAP) plus manual checks: security headers, CSRF, cookies, content security policy, upload abuse |
| 4 | Whole-system security review | 2-3 independent read-only reviewers by area plus every hard gate re-run on the release candidate; Critical and High fixed (OPEN-38 point 4) |
| 5 | Release | The 8 release conditions of OPEN-38 point 5, the release smoke on production, `v1.0.0` and release notes |

## 4. Decisions M8 will need from the Owner

- **Decided 2026-12-22 (M8 decision 1):** Claude writes a context prompt that sets no visual direction (`figma-make-prompt.md`); the Owner runs it in Figma Make, which produces the design and frontend code; Claude reads the result only through the Figma MCP and ports it into `apps/frontend`, keeping the existing API layer, auth, tests and accessibility rules. Features Figma Make marks as new ideas go to the Owner before any backend work.
- **Decided 2026-12-22 (M8 decision 2), load testing:** k6 ramps traffic on production for everything except chat (sign-in, status, conversations, library and viewer, Admin lists); chat is load-tested on a temporary deployment with a fake model, so no paid answers; the real model under load is covered by the M7 20-user check. Records the users at which each part slows past target or fails, what failed first, and a recommendation if any limit is below 3x expected load. About $0; quiet time, Owner approval on the day.
- **Decided 2026-12-22 (M8 decision 3), web security testing:** OWASP ZAP passive scan on production (headers, cookies, CSP, TLS, error pages); active scan on a temporary deployment with test data and test accounts (the same temporary setup as the load test), deleted afterwards; manual checks of CSRF, session cookies, upload abuse, department isolation through the API and chat-tool prompt injection. Critical and High fixed before release; Low fixed or accepted by the Owner.
- **Decided 2026-12-22 (M8 decision 4), temporary test environment:** a short-lived copy in the same GCP project, created by Terraform for the testing day: a second API and Worker service (for example `knowserve-api-test`), a Neon branch with test data only, a separate test R2 prefix, the fake chat model switched on by a setting; never real users, real data or the production key. About $0; Owner approves the create plan and the destroy plan.
- **Decided 2026-12-22, Figma account:** the Owner's personal Figma account (Starter plan, Full seat) is connected through the Figma MCP. M8 starts on the free Starter allowance (MCP calls and Figma Make credits); if it runs out, the Owner decides then whether to upgrade for the UI month. Claude keeps Figma calls few and batched (screenshots and design context per screen, not per element).
- Acceptance of any remaining Low findings, and release approval.

## Related docs

`../ROADMAP.md` (section 8.3), `../M7/plan.md`, `../../open-decisions.md` (OPEN-38).

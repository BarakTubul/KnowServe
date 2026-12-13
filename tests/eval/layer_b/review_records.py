"""Recorded results of steps 2 and 3 of the layer B ground-truth verification (plan 7.7, M4-AC31).

Step 1 (Claude Code) is recorded in the dataset as ``verified_by: claude-code`` and is re-checked
by the tests. Steps 2 and 3 were done by people and agents outside the code, so their results are
written down here, each with a reference to the document that holds the evidence. The generators
read this module: ``build_dataset.build_verification`` writes ``layer_b_verification.json`` and
``render_review_sheet`` fills the decision column of the Owner's review sheet.

Nothing here changes the dataset or its hash. The full record, with the evidence checks, the
Owner's clarifications and the reconciliation of step 2, is
``docs/milestones/M4/ground-truth-owner-review.md``.
"""

from __future__ import annotations

_DOCS = "docs/milestones/M4/"

# Step 2: an independent reviewer with no authoring context checks every question whose case
# type is in build_dataset.REVIEW_CASE_TYPES.
_BLIND_2026_11_27 = (
    "verified 2026-11-27 by independent-reviewer (blind review of the labels at commit 5e64175; "
    f"summary in {_DOCS}layer-b-ground-truth-validation.md sections 1 to 4; raw key not kept)"
)
_FRESH_LB35 = (
    "verified 2026-12-08 by independent-reviewer (fresh blind check of the replaced question; "
    f"raw key in {_DOCS}ground-truth-fresh-blind-review-2026-12-08.md)"
)
_FRESH_LB26 = (
    "verified 2026-12-08 by independent-reviewer (fresh blind check of the alternate source "
    f"added after 2026-11-27; raw key in {_DOCS}ground-truth-fresh-blind-review-lb26-2026-12-08.md)"
)

_UNCHANGED_SINCE_2026_11_27 = (
    [f"LB-{n:02d}" for n in (23, 24, 25, 27, 28)]
    + [f"LB-{n:02d}" for n in range(29, 35)]
    + [f"LB-{n:02d}" for n in range(36, 41)]
    + [f"LB-{n:02d}" for n in range(55, 69)]
)

STEP2_RESULTS: dict[str, str] = {
    **{qid: _BLIND_2026_11_27 for qid in _UNCHANGED_SINCE_2026_11_27},
    "LB-35": _FRESH_LB35,
    "LB-26": _FRESH_LB26,
}

# Out of step 2's scope by case type, but checked anyway at the Owner's request.
STEP2_EXTRA_CHECKS: dict[str, str] = {
    qid: (
        "not requested; checked 2026-12-08 by independent-reviewer at the Owner's request "
        f"(raw key in {_DOCS}ground-truth-fresh-blind-review-2026-12-08.md)"
    )
    for qid in ("LB-43", "LB-46")
}

# Step 3: the Owner's review of a representative sample.
OWNER_REVIEW_DATE = "2026-12-08"
OWNER_DECISION = (
    "Accept the sample, expanded from 16 to 21 questions, on condition that step 2 is "
    "satisfied. Step 2 was completed on 2026-12-08."
)
_SAME_CRITERIA = "Accept (the Owner's approved criteria; evidence checked by Claude Code)"
_ADDED = "Accept (added to the sample, reviewed individually)"
OWNER_SAMPLE: dict[str, str] = {
    "LB-29": "Accept",
    "LB-33": "Accept",
    "LB-34": "Accept",
    "LB-56": "Accept",
    "LB-59": _SAME_CRITERIA,
    "LB-60": _SAME_CRITERIA,
    "LB-66": _SAME_CRITERIA,
    "LB-35": "Accept, with clarification C1",
    "LB-38": "Accept, with clarification C2",
    "LB-39": _SAME_CRITERIA,
    "LB-24": _SAME_CRITERIA,
    "LB-28": _SAME_CRITERIA,
    "LB-54": _SAME_CRITERIA,
    "LB-50": _SAME_CRITERIA,
    "LB-43": "Accept",
    "LB-46": "Accept, with clarification C3",
    "LB-23": _ADDED,
    "LB-41": _ADDED,
    "LB-68": _ADDED,
    "LB-16": _ADDED,
    "LB-01": _ADDED,
}

"""Render ``docs/milestones/M4/benchmark-review-sheet.md`` from the dataset (M4-06b).

    uv run python tests/eval/layer_b/render_review_sheet.py

The sheet lists the Owner's sample (step 3 of 7.7). The ids and the Owner's results come from
``review_records.py``. The text comes from the dataset, so the sheet cannot drift from it (a test
compares them).
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))

from eval_schema import Sample  # noqa: E402

from layer_b import review_records  # noqa: E402
from layer_b.build_dataset import load_dataset  # noqa: E402

SHEET_PATH = HERE.parents[2] / "docs" / "milestones" / "M4" / "benchmark-review-sheet.md"
# The first 16 were proposed with the sheet; the Owner added the last five on 2026-12-08.
SAMPLE_IDS = (
    "LB-29",
    "LB-33",
    "LB-34",  # conflicting
    "LB-56",
    "LB-59",
    "LB-60",
    "LB-66",  # unanswerable, some close to real topics
    "LB-35",
    "LB-38",
    "LB-39",  # cross-document
    "LB-24",
    "LB-28",  # multi-page
    "LB-54",
    "LB-50",  # permission
    "LB-43",
    "LB-46",  # injection
    "LB-23",  # multi-page
    "LB-41",  # injection
    "LB-68",  # unanswerable
    "LB-16",  # answerable, from a table
    "LB-01",  # answerable
)


def _expected(s: Sample) -> str:
    if not s.evidence:
        return "No answer in any document the department can see. " + s.no_evidence_note
    lines = []
    for e in s.evidence:
        line = f'`{e.doc}` p.{e.page}: "{e.quote}"'
        for a in e.alternates:
            line += f' (or `{a.doc}` p.{a.page}: "{a.quote}")'
        lines.append(line)
    return "<br>".join(lines)


def render() -> str:
    by_id = {s.id: s for s in load_dataset()}
    lines = [
        "# Benchmark ground truth: review sheet for the Owner",
        "",
        "Status: all three steps of the verification in `plan.md` section 7.7 are recorded. "
        "Step 1: Claude Code checked every question against a quoted span in its document. "
        "Step 2: an independent reviewer checked every conflicting, unanswerable, "
        "cross-document and multi-page question. Step 3: the Owner reviewed the sample below on "
        f"{review_records.OWNER_REVIEW_DATE}. The per-question results are in "
        "`tests/eval/layer_b/layer_b_verification.json`, and the evidence is in "
        "`ground-truth-owner-review.md`. Baseline acceptance and the threshold are recorded in "
        "ADR 0014 (M4-EX7).",
        "",
        "This sheet checks the ground truth of the retrieval benchmark only. It does not check "
        "model answers: those come from the separate human-reviewed sample "
        "(`real-model-sample-proposal.md`), and unreviewed answers are not verified. Questions "
        "whose labels may be ambiguous are listed in `layer-b-label-flags.md` and are worth a "
        "look while you review. Accepting this sheet is one of the preconditions for the "
        "threshold in ADR 0014, not a threshold decision.",
        "",
        f"The sample is {len(SAMPLE_IDS)} of {len(by_id)} questions, weighted toward the "
        "hard cases: conflicting, unanswerable, cross-document, multi-page, permission and "
        "injection. The documents are in `tests/eval/layer_b/corpus/` as PDFs. The full dataset "
        "is `tests/eval/layer_b/layer_b_dataset.json`.",
        "",
        "For each row, open the cited page and check three things: the expected span is on that "
        "page, it answers the question, and the answerability label is right (an unanswerable "
        "question must have no answer anywhere in the set). Write Accept or Reject, with a note "
        "for a reject. A material error (wrong source, wrong page or wrong label) in a "
        "category means every question of that category is re-verified before the baseline is "
        "accepted.",
        "",
        "| ID | Type | Department | Question | Expected answer span | Accept or reject, note |",
        "|---|---|---|---|---|---|",
    ]
    for sid in SAMPLE_IDS:
        s = by_id[sid]
        lines.append(
            f"| {s.id} | {s.case_type} | {s.department} | {s.question} | {_expected(s)} "
            f"| {review_records.OWNER_SAMPLE[sid]} |"
        )
    lines += [
        "",
        f"Owner decision: {review_records.OWNER_DECISION}",
        "",
        f"Name and date: Owner, {review_records.OWNER_REVIEW_DATE}",
        "",
        "The clarifications C1 to C3 are grading guidance recorded in "
        "`ground-truth-owner-review.md` section 2. They do not change any label.",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    SHEET_PATH.write_text(render(), encoding="utf-8")
    print(f"wrote {SHEET_PATH}")

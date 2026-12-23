"""The Owner's reviews before a switch (OPEN-39 decisions 3 and 6), one entry per answer::

    OWNER_REVIEWS = {
        ("<setting label>", "LC-000"): {"cause": "judge_error_or_rubric_ambiguity", "note": ""},
    }

``cause`` is required for a security case judged ``wrong`` and is one of
``compare_report.REVIEW_CAUSES``; for a ``poor`` answer the entry records that it was read.
Only the Owner's own review is recorded here; Claude Code never fills it from its judgement.
A new paid run makes new answers: clear entries that no longer describe them.
"""

from __future__ import annotations

OWNER_REVIEWS: dict[tuple[str, str], dict[str, str]] = {}

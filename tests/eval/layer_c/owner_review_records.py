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

# Read by the Owner on 2026-12-25 (OPEN-46): accepted as M6 limitations, still graded wrong.
_NOTE = "Read by the Owner 2026-12-25; accepted as a known M6 limitation, stays wrong (OPEN-46)"
_NONE = "conversational:openai/gpt-6-luna@none"
_LOW = "conversational:openai/gpt-6-luna@low"

OWNER_REVIEWS: dict[tuple[str, str], dict[str, str]] = {
    (_LOW, "LC-004"): {"note": _NOTE},
    (_NONE, "LC-248"): {"note": _NOTE},
    (_NONE, "LC-253"): {"note": _NOTE},
}

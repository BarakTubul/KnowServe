"""The Owner's grades of the judge calibration set (M6-06, M6-AC16, EVAL-03, decision 5).

Fill ``OWNER_GRADES`` from the marked ``owner_grading_pack.md``, one entry per item::

    OWNER_GRADES = {
        "CAL-01": {"correctness": "correct", "unsupported_claims": "no", "comment": ""},
        "CAL-02": {"correctness": "partially_correct", "unsupported_claims": "yes",
                   "comment": "misses the 5-day limit"},
    }

``correctness`` is ``correct``, ``partially_correct`` or ``wrong``; ``unsupported_claims`` is
``yes`` or ``no``; ``conversation_quality`` (``good``, ``acceptable``, ``poor``) is optional.
Set ``OWNER_GRADING_DATE`` (YYYY-MM-DD) when the grading is done. Nothing here
is filled in by Claude Code from its own judgement: only the Owner's marks are recorded, and code
never marks the calibration complete. ``calibrate.py agreement`` compares these grades with the
judge's verdicts (at least 85% agreement on correctness).
"""

from __future__ import annotations

OWNER_GRADING_DATE: str = ""
OWNER_GRADES: dict[str, dict[str, str]] = {}

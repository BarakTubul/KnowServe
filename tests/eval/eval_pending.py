"""The registry of layer A cases that cannot run yet (M4-06a).

It is empty. The eight cases that waited for the prompt builder, citation validator and history
filter (M4-03a) and the stream endpoint (M4-03c) now run in ``eval_chat.py`` against the real
code.

If a future sample cannot run for a real reason, set ``depends_on`` on it in the dataset, register
it here and add a row to ``PENDING.md``. ``test_m4_eval_schema.py`` checks that the dataset, this
registry and ``PENDING.md`` agree, and every report prints what is registered. Nothing is skipped
or marked xfail.
"""

from __future__ import annotations

from eval_report import PendingEntry

PENDING_REGISTRY: dict[str, PendingEntry] = {}

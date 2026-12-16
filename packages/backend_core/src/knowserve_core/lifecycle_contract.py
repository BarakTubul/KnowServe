"""M5 lifecycle contract (M5-01): replace of a ready document, rollback, delete grace, restore and
the nightly lifecycle sweep. Names and limits here are shared by the API, the Worker and the tests;
the behaviour lands in M5-02 (replace, rollback) and M5-03 (restore, sweep).

Owner decisions of 2026-12-16 (docs/milestones/M5/plan.md, section 12.1):

1. A deleted document is hidden at once and can be restored for ``grace_days``; the sweep then
   removes its objects, chunks, revisions and the document row.
2. Cleanup runs as a nightly, bounded, idempotent sweep that also removes leftovers.
3. A replaced revision is kept ``grace_days`` for rollback; citations to it are marked as from an
   earlier version.
4. ``users.display_name`` is capped at ``DISPLAY_NAME_MAX_CHARS``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

# Worker route for the signed nightly sweep (same verification as the Demo cleanup, SEC-14).
LIFECYCLE_SWEEP_PATH = "/internal/maintenance/lifecycle-sweep"

# Audit events (ADM-17, MON-04): ids and counts only, never titles, file names or storage keys.
AUDIT_ROLLED_BACK = "admin.document.rolled_back"
AUDIT_RESTORED = "admin.document.restored"
AUDIT_SWEEP_RUN = "lifecycle.sweep.run"

# M5 decision 4. The name comes from the identity provider; longer values are shortened on write.
DISPLAY_NAME_MAX_CHARS = 80


def cap_display_name(name: str | None) -> str | None:
    """The stored form of a provider display name: stripped, at most 80 characters, or None."""
    if name is None:
        return None
    cleaned = name.strip()
    return cleaned[:DISPLAY_NAME_MAX_CHARS] or None


def purge_after(moment: datetime, grace_days: int) -> datetime:
    """When a document deleted (or a revision superseded) at ``moment`` becomes sweepable."""
    return moment + timedelta(days=grace_days)


@dataclass(frozen=True)
class SweepResult:
    """Counts of one sweep run, returned by the Worker route and written to the audit row."""

    documents_removed: int = 0
    revisions_removed: int = 0
    objects_removed: int = 0
    chunks_removed: int = 0
    items_failed: int = 0
    more_pending: bool = False

    def as_dict(self) -> dict[str, int | bool]:
        return asdict(self)

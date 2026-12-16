"""Nightly lifecycle sweep (ING-20, ADM-08, LIFE-06; M5 decisions 1 to 3).

``run`` removes, at most ``KS_LIFECYCLE_SWEEP_BATCH`` items per run (an item is one document or
one revision):

a. documents deleted more than ``KS_LIFECYCLE_GRACE_DAYS`` ago: the object, chunks and row of every
   revision, then the access rows and the document row;
b. revisions superseded more than the grace period ago that are still not current (kept that long
   for rollback): object, chunks, revision row;
c. leftovers of failed uploads: a ``failed``, non-current revision of a live document that has a
   newer revision, created more than the grace period ago, whose job is not active.

Safety rules, each one a hard-gate test (plan section 10):

* Every step (object, chunks, revision row, document row) is its own transaction. It first locks
  the document row, then checks again that the item is still eligible, so a restore or a rollback
  that committed in between wins and the step does nothing. Restore and rollback refuse after the
  grace period, so once a step has run nothing can make the item live again.
* A current revision of a live document, and any revision or document still inside the grace
  period, is never eligible.
* An object is deleted only when its storage key lies under ``documents/{document_id}/`` of the
  revision's own document and no other revision row uses the same key. Anything else is left in
  place (logged without the key): a leaked object is safer than someone else's object deleted.
* Every step is idempotent: a missing object, chunk or row is not an error, and a run that stopped
  at any point is completed by the next one. Deleting the revision row comes before its job, as
  the foreign key ``document_revisions.job_id`` requires; a job still running under a live lease
  is left alone.
* An item whose step fails is counted in ``items_failed`` and the run continues with the next
  item; the Worker then answers 500 so QStash retries.

The only database work done while waiting on the object store is the held lock of one document row
on one connection; the sweep never holds one pool connection while asking for another.

Logs and the audit row carry ids and counts only, never a title, file name or storage key, and
never a client address (SEC-18). This module takes no caller input (SEC-14 exception): every limit
comes from ``Settings``.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from . import audit
from .clock import Clock
from .lifecycle_contract import AUDIT_SWEEP_RUN, SweepResult
from .object_store import ObjectStore
from .settings import Settings

logger = logging.getLogger("knowserve.lifecycle_sweep")

Factory = async_sessionmaker[AsyncSession]
Kind = Literal["document", "superseded", "leftover"]
Step = Literal["object", "chunks", "revision", "document"]
# Test seam: awaited before every step with the step name and the item. Raising from it stops the
# run there, the way a crash would.
StepHook = Callable[[Step, "Item"], Awaitable[None]]

# A job in one of these states may still be worked on; its revision is not a leftover.
_ACTIVE_JOB_STATES = ("queued", "processing")

_SELECT_DELETED_DOCUMENTS = text(
    """
    SELECT id FROM documents
    WHERE deleted_at IS NOT NULL AND deleted_at <= :cutoff
    ORDER BY deleted_at, id
    LIMIT :limit
    """
)
# Documents handled as a whole by (a) are excluded from (b) and (c).
_SELECT_SUPERSEDED = text(
    """
    SELECT r.id, r.document_id FROM document_revisions r
    JOIN documents d ON d.id = r.document_id
    WHERE r.superseded_at IS NOT NULL AND r.superseded_at <= :cutoff
      AND d.current_revision_id IS DISTINCT FROM r.id
      AND NOT (d.deleted_at IS NOT NULL AND d.deleted_at <= :cutoff)
    ORDER BY r.superseded_at, r.id
    LIMIT :limit
    """
)
_SELECT_LEFTOVERS = text(
    """
    SELECT r.id, r.document_id FROM document_revisions r
    JOIN documents d ON d.id = r.document_id
    LEFT JOIN jobs j ON j.id = r.job_id
    WHERE r.status = 'failed' AND r.created_at <= :cutoff
      AND d.current_revision_id IS DISTINCT FROM r.id
      AND NOT (d.deleted_at IS NOT NULL AND d.deleted_at <= :cutoff)
      AND (j.id IS NULL OR j.status NOT IN ('queued', 'processing'))
      AND EXISTS (
        SELECT 1 FROM document_revisions n
        WHERE n.document_id = r.document_id AND (n.created_at, n.id) > (r.created_at, r.id)
      )
    ORDER BY r.created_at, r.id
    LIMIT :limit
    """
)
_LOCK_DOCUMENT = text(
    "SELECT id, deleted_at, current_revision_id FROM documents WHERE id = :id FOR UPDATE"
)
_LOAD_REVISION = text(
    """
    SELECT r.id, r.document_id, r.storage_key, r.status, r.created_at, r.superseded_at, r.job_id,
           j.status AS job_status,
           EXISTS (
             SELECT 1 FROM document_revisions n
             WHERE n.document_id = r.document_id AND (n.created_at, n.id) > (r.created_at, r.id)
           ) AS has_newer
    FROM document_revisions r LEFT JOIN jobs j ON j.id = r.job_id
    WHERE r.id = :id AND r.document_id = :document_id
    """
)
_REVISIONS_OF = text(
    "SELECT id FROM document_revisions WHERE document_id = :id ORDER BY created_at, id"
)
_KEY_SHARED = text(
    "SELECT EXISTS (SELECT 1 FROM document_revisions WHERE storage_key = :key AND id <> :id)"
)
_DELETE_CHUNKS = text(
    "DELETE FROM document_chunks WHERE revision_id = :id AND document_id = :document_id"
)
_CLEAR_CURRENT = text(
    "UPDATE documents SET current_revision_id = NULL "
    "WHERE id = :id AND current_revision_id = :revision_id"
)
_DELETE_REVISION = text(
    "DELETE FROM document_revisions WHERE id = :id AND document_id = :document_id"
)
# After the revision row: the foreign key points from the revision to the job. A job some worker
# still holds under a live lease is left; its fenced writes fail on their own.
_DELETE_JOB = text(
    """
    DELETE FROM jobs
    WHERE id = :id
      AND NOT (status = 'processing' AND lease_expires_at IS NOT NULL AND lease_expires_at > now())
      AND NOT EXISTS (SELECT 1 FROM document_revisions WHERE job_id = :id)
    """
)
_COUNT_REVISIONS = text("SELECT count(*) FROM document_revisions WHERE document_id = :id")
# ``import_batch_entries.document_id`` references documents without ON DELETE (migration 0004).
# The finished import keeps its stored 200 body in ``admin_idempotency_keys``, which is what a
# replay returns, so the entry row is no longer needed once its document is gone.
_DELETE_IMPORT_ENTRIES = text("DELETE FROM import_batch_entries WHERE document_id = :id")
_DELETE_ACCESS = text("DELETE FROM document_department_access WHERE document_id = :id")
_DELETE_DOCUMENT = text(
    "DELETE FROM documents WHERE id = :id AND deleted_at IS NOT NULL AND deleted_at <= :cutoff"
)


@dataclass(frozen=True)
class Item:
    kind: Kind
    document_id: uuid.UUID
    revision_id: uuid.UUID | None = None


@dataclass
class _Counts:
    documents: int = 0
    revisions: int = 0
    objects: int = 0
    chunks: int = 0
    failed: int = 0
    # Which ids were removed for good, for the run's audit row (M5-AC15: every removal is audited).
    document_ids: list[str] = field(default_factory=list)
    revision_ids: list[str] = field(default_factory=list)


class _ItemGone(Exception):
    """The item is no longer eligible (restored, rolled back, removed): skip it quietly."""


@dataclass
class _Sweep:
    factory: Factory
    store: Callable[[], ObjectStore]
    cutoff: datetime
    hook: StepHook | None
    counts: _Counts = field(default_factory=_Counts)

    async def _before(self, step: Step, item: Item) -> None:
        if self.hook is not None:
            await self.hook(step, item)

    # ------------------------------------------------------------------ eligibility

    async def _lock(self, session: AsyncSession, item: Item, revision_id: uuid.UUID) -> Any:
        """Lock the document row and return the revision row if it may still be removed."""
        document = (await session.execute(_LOCK_DOCUMENT, {"id": item.document_id})).first()
        if document is None:
            return None
        revision = (
            await session.execute(
                _LOAD_REVISION, {"id": revision_id, "document_id": item.document_id}
            )
        ).first()
        if revision is None:
            return None
        if self._eligible(item.kind, document, revision):
            return revision
        return None

    def _eligible(self, kind: Kind, document: Any, revision: Any) -> bool:
        deleted_past_grace = document.deleted_at is not None and document.deleted_at <= self.cutoff
        if kind == "document":
            return deleted_past_grace
        if deleted_past_grace or document.current_revision_id == revision.id:
            # A swept document is handled whole; a current revision is never removed on its own.
            return False
        if kind == "superseded":
            return revision.superseded_at is not None and revision.superseded_at <= self.cutoff
        return (
            revision.status == "failed"
            and revision.created_at <= self.cutoff
            and bool(revision.has_newer)
            and (revision.job_status is None or revision.job_status not in _ACTIVE_JOB_STATES)
        )

    # ------------------------------------------------------------------ steps

    async def remove_revision(self, item: Item, revision_id: uuid.UUID) -> bool:
        """Object, chunks, revision row (and its job), each committed on its own. False when the
        revision was no longer eligible at some step (nothing more is done to it)."""
        await self._before("object", item)
        async with self.factory() as session, session.begin():
            revision = await self._lock(session, item, revision_id)
            if revision is None:
                return False
            if await self._owns_object(session, item, revision):
                # The row lock stays held during the delete, so a concurrent restore or rollback
                # waits for this step and then finds its own condition false (past the grace).
                await self.store().delete(revision.storage_key)
                self.counts.objects += 1

        await self._before("chunks", item)
        async with self.factory() as session, session.begin():
            if await self._lock(session, item, revision_id) is None:
                return False
            result = await session.execute(
                _DELETE_CHUNKS, {"id": revision_id, "document_id": item.document_id}
            )
            self.counts.chunks += result.rowcount  # type: ignore[attr-defined]

        await self._before("revision", item)
        async with self.factory() as session, session.begin():
            revision = await self._lock(session, item, revision_id)
            if revision is None:
                return False
            if item.kind == "document":
                # ``fk_documents_current_revision`` points at the revision being removed; only a
                # document past its grace gets here, and its own row goes in the last step.
                await session.execute(
                    _CLEAR_CURRENT, {"id": item.document_id, "revision_id": revision_id}
                )
            # Chunks written after the step above (none should be) go with the row (CASCADE).
            await session.execute(
                _DELETE_REVISION, {"id": revision_id, "document_id": item.document_id}
            )
            if revision.job_id is not None:
                await session.execute(_DELETE_JOB, {"id": revision.job_id})
            self.counts.revisions += 1
            self.counts.revision_ids.append(str(revision_id))
        return True

    async def _owns_object(self, session: AsyncSession, item: Item, revision: Any) -> bool:
        key: str = revision.storage_key
        prefix = f"documents/{item.document_id}/"
        if not key.startswith(prefix) or ".." in key[len(prefix) :]:
            logger.warning(
                "lifecycle sweep left an object outside the document's prefix",
                extra={"document_id": str(item.document_id), "revision_id": str(revision.id)},
            )
            return False
        shared = (await session.execute(_KEY_SHARED, {"key": key, "id": revision.id})).scalar_one()
        # Another revision still names this object: it goes with the last revision that does.
        return not shared

    async def remove_document(self, item: Item) -> None:
        async with self.factory() as session:
            revision_ids = list(
                (await session.execute(_REVISIONS_OF, {"id": item.document_id})).scalars()
            )
        for revision_id in revision_ids:
            await self.remove_revision(item, revision_id)

        await self._before("document", item)
        async with self.factory() as session, session.begin():
            document = (await session.execute(_LOCK_DOCUMENT, {"id": item.document_id})).first()
            if document is None:
                return  # removed by an earlier run
            if document.deleted_at is None or document.deleted_at > self.cutoff:
                raise _ItemGone
            remaining = (
                await session.execute(_COUNT_REVISIONS, {"id": item.document_id})
            ).scalar_one()
            if remaining:
                # A revision appeared or could not be removed; never drop the row before them.
                raise RuntimeError("document still has revisions")
            await session.execute(_DELETE_IMPORT_ENTRIES, {"id": item.document_id})
            await session.execute(_DELETE_ACCESS, {"id": item.document_id})
            result = await session.execute(
                _DELETE_DOCUMENT, {"id": item.document_id, "cutoff": self.cutoff}
            )
            self.counts.documents += result.rowcount  # type: ignore[attr-defined]
            if result.rowcount:  # type: ignore[attr-defined]
                self.counts.document_ids.append(str(item.document_id))

    async def process(self, item: Item) -> None:
        try:
            if item.kind == "document":
                await self.remove_document(item)
            else:
                assert item.revision_id is not None
                await self.remove_revision(item, item.revision_id)
        except _ItemGone:
            return
        except Exception as exc:
            self.counts.failed += 1
            # No exc_info: driver errors embed statement parameters (storage keys). Type only.
            logger.error(
                "lifecycle sweep item failed",
                extra={
                    "kind": item.kind,
                    "document_id": str(item.document_id),
                    "revision_id": str(item.revision_id) if item.revision_id else None,
                    "error_type": type(exc).__name__,
                },
            )


async def _candidates(factory: Factory, cutoff: datetime, batch: int) -> tuple[list[Item], bool]:
    """Up to ``batch`` items, oldest first: deleted documents, then superseded revisions, then
    leftovers. The flag says whether more were waiting."""
    params = {"cutoff": cutoff, "limit": batch + 1}
    async with factory() as session:
        documents = (await session.execute(_SELECT_DELETED_DOCUMENTS, params)).scalars().all()
        superseded = (await session.execute(_SELECT_SUPERSEDED, params)).all()
        leftovers = (await session.execute(_SELECT_LEFTOVERS, params)).all()
    items: list[Item] = [Item("document", d) for d in documents]
    seen: set[uuid.UUID] = set()
    for kind, rows in (("superseded", superseded), ("leftover", leftovers)):
        for row in rows:
            if row.id not in seen:
                seen.add(row.id)
                items.append(Item(kind, row.document_id, row.id))  # type: ignore[arg-type]
    return items[:batch], len(items) > batch


# Restore and rollback refuse from ``grace`` on, measured on the API's clock (restore) or the
# database clock (rollback); the sweep runs on the Worker's clock. The sweep therefore only takes
# items older than ``grace`` plus this margin, so a clock difference of less than an hour can never
# let a restore or rollback land after a removal step has started (M5-07 review, finding L1).
SWEEP_SAFETY_MARGIN = timedelta(hours=1)


async def run(
    session_factory: Factory,
    store: Callable[[], ObjectStore],
    settings: Settings,
    clock: Clock,
    *,
    hook: StepHook | None = None,
) -> SweepResult:
    """One bounded sweep run. Safe to repeat; writes one ``lifecycle.sweep.run`` audit row with the
    counts and the ids of every document and revision removed for good."""
    cutoff = clock.now() - timedelta(days=settings.lifecycle_grace_days) - SWEEP_SAFETY_MARGIN
    sweep = _Sweep(session_factory, store, cutoff, hook)
    more_pending = False
    try:
        items, more_pending = await _candidates(
            session_factory, cutoff, settings.lifecycle_sweep_batch
        )
    except Exception as exc:
        logger.error("lifecycle sweep selection failed", extra={"error_type": type(exc).__name__})
        items = []
        sweep.counts.failed += 1
    for item in items:
        await sweep.process(item)

    counts = sweep.counts
    result = SweepResult(
        documents_removed=counts.documents,
        revisions_removed=counts.revisions,
        objects_removed=counts.objects,
        chunks_removed=counts.chunks,
        items_failed=counts.failed,
        more_pending=more_pending,
    )
    try:
        async with session_factory() as session, session.begin():
            # Counts plus the ids removed for good (ids only: no titles, file names or storage
            # keys; bounded by the batch size). M5-AC15, M5-07 review.
            details: dict[str, Any] = {
                **result.as_dict(),
                "removed_document_ids": counts.document_ids,
                "removed_revision_ids": counts.revision_ids,
            }
            await audit.record(session, AUDIT_SWEEP_RUN, **details)
    except Exception as exc:
        # The run must not look clean when its audit row is missing: report it as failed.
        logger.error("lifecycle sweep audit failed", extra={"error_type": type(exc).__name__})
        result = replace(result, items_failed=result.items_failed + 1)
    logger.info("lifecycle sweep run", extra=result.as_dict())
    return result

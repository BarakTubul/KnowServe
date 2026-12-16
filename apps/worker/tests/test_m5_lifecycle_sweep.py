"""M5-03: the nightly lifecycle sweep (ING-20, ADM-08, LIFE-06; M5-AC08 to M5-AC11, M5-AC15).

Real PostgreSQL, a fake object store and a fake clock. The hard gates of plan section 10 for the
sweep are tests here: it never removes a current revision, a revision or document in the grace
period, or another document's object; it is bounded, idempotent and resumes after a crash at any
step; a restore or rollback that lands between steps wins; the audit row has counts only and no
client address. The signature checks of the route are in ``test_demo_cleanup_endpoint.py``.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from test_worker_service import PUBLIC_URL, make_settings, sign

from knowserve_core import lifecycle_sweep
from knowserve_core.clock import FakeClock
from knowserve_core.lifecycle_contract import AUDIT_SWEEP_RUN, LIFECYCLE_SWEEP_PATH, SweepResult
from knowserve_core.models import EMBEDDING_DIMENSIONS
from knowserve_core.object_store import FakeObjectStore
from knowserve_core.qstash import FakePublisher
from knowserve_core.testing import DEPARTMENT_IDS
from knowserve_worker.app import create_app

pytestmark = [pytest.mark.m5, pytest.mark.worker, pytest.mark.integration]

Factory = async_sessionmaker[AsyncSession]
GRACE = timedelta(days=7)
# What the sweep waits for: the grace period plus its safety margin (M5-07 finding L1).
SWEEPABLE = GRACE + lifecycle_sweep.SWEEP_SAFETY_MARGIN
VECTOR = "[" + ",".join(["0"] * EMBEDDING_DIMENSIONS) + "]"
FIN = uuid.UUID(DEPARTMENT_IDS["finance"])
HR = uuid.UUID(DEPARTMENT_IDS["human-resources"])
SWEEP_URL = PUBLIC_URL + LIFECYCLE_SWEEP_PATH


class Crash(BaseException):
    """Stands for the process dying: not an ``Exception``, so nothing in the sweep catches it."""


class World:
    """Rows and objects for one test, with timestamps relative to the fake clock."""

    def __init__(self, factory: Factory, clock: FakeClock, database_url: str) -> None:
        self.factory = factory
        self.clock = clock
        self.store = FakeObjectStore()
        self.database_url = database_url

    def ago(self, **kw: float) -> datetime:
        return self.clock.now() - timedelta(**kw)

    async def sql(self, statement: str, **params: Any) -> Any:
        async with self.factory() as s, s.begin():
            result = await s.execute(text(statement), params)
            return result.all() if result.returns_rows else []  # pyright: ignore[reportAttributeAccessIssue]

    async def scalar(self, statement: str, **params: Any) -> Any:
        async with self.factory() as s:
            return (await s.execute(text(statement), params)).scalar_one()

    async def document(
        self, *, deleted_at: datetime | None = None, allowed: tuple[uuid.UUID, ...] = (FIN, HR)
    ) -> uuid.UUID:
        doc = uuid.uuid4()
        await self.sql(
            "INSERT INTO documents (id, title, filename, owner_department_id, deleted_at, "
            "created_at) VALUES (:id, 'Leave policy', 'leave.pdf', :owner, :deleted, :created)",
            id=doc,
            owner=FIN,
            deleted=deleted_at,
            created=self.ago(days=30),
        )
        for department in allowed:
            await self.sql(
                "INSERT INTO document_department_access (document_id, department_id) "
                "VALUES (:d, :dep)",
                d=doc,
                dep=department,
            )
        return doc

    async def revision(
        self,
        doc: uuid.UUID,
        *,
        status: str = "ready",
        created_at: datetime | None = None,
        superseded_at: datetime | None = None,
        current: bool = False,
        job: str | None = "done",
        chunks: int = 2,
        key: str | None = None,
        put_object: bool = True,
    ) -> uuid.UUID:
        rev = uuid.uuid4()
        key = key or f"documents/{doc}/{rev}.pdf"
        job_id = None
        if job is not None:
            job_id = (
                await self.sql(
                    "INSERT INTO jobs (job_type, status, correlation_id) "
                    "VALUES ('ingest_revision', :status, 'req_m5_03') RETURNING id",
                    status=job,
                )
            )[0][0]
            await self.sql(
                "INSERT INTO outbox (job_id, status, correlation_id) "
                "VALUES (:j, 'published', 'req_m5_03')",
                j=job_id,
            )
        ready = status == "ready"
        await self.sql(
            "INSERT INTO document_revisions (id, document_id, storage_key, status, failure_reason, "
            "page_count, size_bytes, content_type, job_id, created_at, ready_at, superseded_at) "
            "VALUES (:id, :doc, :key, :status, :reason, :pages, 1024, 'application/pdf', :job, "
            ":created, :ready_at, :superseded)",
            id=rev,
            doc=doc,
            key=key,
            status=status,
            reason="INVALID_PDF" if status == "failed" else None,
            pages=2 if ready else None,
            job=job_id,
            created=created_at or self.ago(days=20),
            ready_at=(created_at or self.ago(days=20)) if ready else None,
            superseded=superseded_at,
        )
        for ordinal in range(chunks):
            await self.sql(
                "INSERT INTO document_chunks (document_id, revision_id, page, ordinal, text, "
                "token_count, embedding) VALUES (:d, :r, 1, :o, 'text', 1, CAST(:e AS vector))",
                d=doc,
                r=rev,
                o=ordinal,
                e=VECTOR,
            )
        if put_object:
            await self.store.put(key, b"%PDF-1.4 " + rev.bytes, "application/pdf")
        if current:
            await self.sql(
                "UPDATE documents SET current_revision_id = :r WHERE id = :d", r=rev, d=doc
            )
        return rev

    async def run(self, *, batch: int = 50, hook: Any = None) -> SweepResult:
        settings = make_settings(self.database_url, lifecycle_sweep_batch=batch)
        return await lifecycle_sweep.run(
            self.factory, lambda: self.store, settings, self.clock, hook=hook
        )

    # --- state --------------------------------------------------------------------------------

    async def documents(self) -> set[uuid.UUID]:
        return {r[0] for r in await self.sql("SELECT id FROM documents")}

    async def revisions(self) -> set[uuid.UUID]:
        return {r[0] for r in await self.sql("SELECT id FROM document_revisions")}

    async def chunks_of(self, rev: uuid.UUID) -> int:
        return await self.scalar(
            "SELECT count(*) FROM document_chunks WHERE revision_id = :r", r=rev
        )

    async def access_of(self, doc: uuid.UUID) -> int:
        return await self.scalar(
            "SELECT count(*) FROM document_department_access WHERE document_id = :d", d=doc
        )

    def has_object(self, doc: uuid.UUID, rev: uuid.UUID) -> bool:
        return f"documents/{doc}/{rev}.pdf" in self.store._objects  # pyright: ignore[reportPrivateUsage]

    async def sweep_audits(self) -> list[Any]:
        return await self.sql(
            "SELECT user_id, ip, details FROM audit_events WHERE event = :e ORDER BY occurred_at",
            e=AUDIT_SWEEP_RUN,
        )


@pytest.fixture
def world(session_factory: Factory, clock: FakeClock, database_url: str) -> World:
    return World(session_factory, clock, database_url)


# --- M5-AC08: deleted documents past the grace period -------------------------------------------


async def test_m5_ing20_ac08_a_document_deleted_past_grace_is_removed_completely(
    world: World,
) -> None:
    doc = await world.document(deleted_at=world.ago(days=7, hours=1, seconds=1))
    old = await world.revision(doc, superseded_at=world.ago(days=9), created_at=world.ago(days=20))
    cur = await world.revision(doc, current=True, created_at=world.ago(days=9))
    # Kept: a live document and one deleted inside the grace period.
    live = await world.document()
    live_rev = await world.revision(live, current=True)
    recent = await world.document(deleted_at=world.ago(days=6, hours=23))
    recent_rev = await world.revision(recent, current=True)

    result = await world.run()

    assert result == SweepResult(
        documents_removed=1,
        revisions_removed=2,
        objects_removed=2,
        chunks_removed=4,
        items_failed=0,
        more_pending=False,
    )
    assert await world.documents() == {live, recent}
    assert await world.revisions() == {live_rev, recent_rev}
    assert not world.has_object(doc, old) and not world.has_object(doc, cur)
    assert world.has_object(live, live_rev) and world.has_object(recent, recent_rev)
    assert await world.chunks_of(old) == 0 and await world.chunks_of(cur) == 0
    assert await world.chunks_of(live_rev) == 2 and await world.chunks_of(recent_rev) == 2
    assert await world.access_of(doc) == 0 and await world.access_of(recent) == 2
    # The removed revisions' jobs and outbox rows went with them; the others stayed.
    assert await world.scalar("SELECT count(*) FROM jobs") == 2
    assert await world.scalar("SELECT count(*) FROM outbox") == 2

    # Idempotent: a second run finds nothing.
    again = await world.run()
    assert again == SweepResult()


async def test_m5_ing20_the_grace_boundary_is_exact(world: World) -> None:
    """Restorable while ``now < deleted_at + grace``; sweepable from grace plus the safety margin
    on, so a restore at the end of the grace period never meets a half-removed document."""
    at_boundary = await world.document(deleted_at=world.clock.now() - SWEEPABLE)
    inside = await world.document(deleted_at=world.clock.now() - SWEEPABLE + timedelta(seconds=1))
    just_past_grace = await world.document(deleted_at=world.clock.now() - GRACE)
    await world.run()
    assert await world.documents() == {inside, just_past_grace}
    assert at_boundary not in await world.documents()


async def test_m5_ing20_an_import_entry_does_not_block_removal(world: World) -> None:
    """``import_batch_entries.document_id`` has no ON DELETE; the sweep removes the entry first."""
    admin = (
        await world.sql(
            "INSERT INTO users (firebase_uid, kind, email) VALUES ('uid-m503', 'admin', "
            "'m503@example.test') RETURNING id"
        )
    )[0][0]
    key = (
        await world.sql(
            "INSERT INTO admin_idempotency_keys (admin_user_id, idempotency_key, operation, "
            "request_hash, result_status, result) VALUES (:a, 'key-m503-0001', 'confirm_import', "
            ":h, 200, '{}') RETURNING id",
            a=admin,
            h="0" * 64,
        )
    )[0][0]
    doc = await world.document(deleted_at=world.ago(days=8))
    await world.revision(doc, current=True)
    await world.sql(
        "INSERT INTO import_batch_entries (idempotency_key_id, entry_key, outcome, document_id) "
        "VALUES (:k, '0', 'created', :d)",
        k=key,
        d=doc,
    )
    result = await world.run()
    assert result.documents_removed == 1 and result.items_failed == 0
    assert await world.documents() == set()
    # The finished import keeps its stored answer.
    assert await world.scalar("SELECT count(*) FROM admin_idempotency_keys") == 1


# --- M5-AC09: superseded revisions and leftovers; hard gates -------------------------------------


async def test_m5_ing20_ac09_superseded_revisions_past_grace_are_removed(world: World) -> None:
    doc = await world.document()
    old = await world.revision(doc, superseded_at=world.ago(days=8), created_at=world.ago(days=20))
    rollbackable = await world.revision(
        doc, superseded_at=world.ago(days=3), created_at=world.ago(days=10)
    )
    cur = await world.revision(doc, current=True, created_at=world.ago(days=3))

    result = await world.run()

    assert (result.revisions_removed, result.objects_removed, result.chunks_removed) == (1, 1, 2)
    assert result.documents_removed == 0
    assert await world.revisions() == {rollbackable, cur}
    assert not world.has_object(doc, old)
    assert world.has_object(doc, rollbackable) and world.has_object(doc, cur)
    assert await world.chunks_of(rollbackable) == 2 and await world.chunks_of(cur) == 2
    assert await world.access_of(doc) == 2


async def test_m5_ing20_ac09_failed_leftovers_are_removed_and_nothing_else(world: World) -> None:
    doc = await world.document()
    leftover = await world.revision(
        doc, status="failed", job="failed", chunks=0, created_at=world.ago(days=12)
    )
    no_job = await world.revision(
        doc, status="failed", job=None, chunks=0, created_at=world.ago(days=11)
    )
    active = await world.revision(
        doc, status="failed", job="queued", chunks=0, created_at=world.ago(days=11)
    )
    young = await world.revision(
        doc, status="failed", job="failed", chunks=0, created_at=world.ago(days=6)
    )
    cur = await world.revision(doc, current=True, created_at=world.ago(days=5))
    # A document whose only revision failed (no current, nothing newer): the Admin still sees it.
    lonely = await world.document()
    lonely_rev = await world.revision(
        lonely, status="failed", job="failed", chunks=0, created_at=world.ago(days=30)
    )
    # A newest revision that failed after a ready one: still the one the Admin sees.
    latest = await world.document()
    latest_ready = await world.revision(latest, current=True, created_at=world.ago(days=40))
    latest_failed = await world.revision(
        latest, status="failed", job="failed", chunks=0, created_at=world.ago(days=30)
    )

    result = await world.run()

    assert result.revisions_removed == 2 and result.items_failed == 0
    assert await world.revisions() == {active, young, cur, lonely_rev, latest_ready, latest_failed}
    assert not world.has_object(doc, leftover) and not world.has_object(doc, no_job)
    assert world.has_object(doc, active) and world.has_object(lonely, lonely_rev)


async def test_m5_ing20_sec09_hard_gate_never_a_current_revision_or_another_documents_object(
    world: World,
) -> None:
    """Hard gate (plan section 10): the sweep never deletes a current revision, a revision in the
    grace period, or another document's object."""
    other = await world.document()
    other_rev = await world.revision(other, current=True)
    doc = await world.document()
    # A current revision that also carries an old superseded_at (a rollback that left it set).
    cur = await world.revision(doc, current=True, superseded_at=world.ago(days=30))
    # A superseded revision whose key points at the other document's object.
    foreign = await world.revision(
        doc,
        superseded_at=world.ago(days=9),
        key=f"documents/{other}/{other_rev}.pdf",
        put_object=False,
    )
    # A superseded revision sharing its key with the current revision of the same document.
    shared = await world.revision(
        doc,
        superseded_at=world.ago(days=9),
        key=f"documents/{doc}/{cur}.pdf",
        put_object=False,
    )
    # Outside any document prefix.
    stray_key = "elsewhere/keep-me.pdf"
    await world.store.put(stray_key, b"x", "application/pdf")
    stray = await world.revision(
        doc, superseded_at=world.ago(days=9), key=stray_key, put_object=False
    )
    in_grace = await world.revision(doc, superseded_at=world.ago(days=6))

    result = await world.run()

    assert result.items_failed == 0
    assert result.revisions_removed == 3 and result.objects_removed == 0
    assert await world.revisions() == {other_rev, cur, in_grace}
    assert world.has_object(other, other_rev) and world.has_object(doc, cur)
    assert world.has_object(doc, in_grace)
    assert stray_key in world.store._objects  # pyright: ignore[reportPrivateUsage]
    assert await world.chunks_of(cur) == 2 and await world.chunks_of(other_rev) == 2
    assert {foreign, shared, stray}.isdisjoint(await world.revisions())


# --- M5-AC10: bounded, idempotent, resumable ---------------------------------------------------


async def test_m5_ing20_ac10_a_run_is_bounded_by_the_batch_setting(world: World) -> None:
    docs = [await world.document(deleted_at=world.ago(days=10 + i)) for i in range(5)]
    for doc in docs:
        await world.revision(doc, current=True)

    first = await world.run(batch=2)
    assert first.documents_removed == 2 and first.more_pending is True
    # Oldest deletion first.
    assert await world.documents() == set(docs[:3])
    second = await world.run(batch=2)
    assert second.documents_removed == 2 and second.more_pending is True
    third = await world.run(batch=2)
    assert third.documents_removed == 1 and third.more_pending is False
    assert await world.documents() == set()


async def test_m5_ing20_ac10_a_missing_object_is_not_an_error(world: World) -> None:
    doc = await world.document(deleted_at=world.ago(days=8))
    await world.revision(doc, current=True, put_object=False)
    result = await world.run()
    assert result.items_failed == 0 and result.documents_removed == 1


@pytest.mark.parametrize("crash_at", ["object", "chunks", "revision", "document"])
async def test_m5_ing20_ac10_a_crash_after_any_step_is_completed_by_the_next_run(
    world: World, crash_at: str
) -> None:
    doc = await world.document(deleted_at=world.ago(days=8))
    old = await world.revision(doc, superseded_at=world.ago(days=9), created_at=world.ago(days=20))
    cur = await world.revision(doc, current=True, created_at=world.ago(days=9))
    keep = await world.document()
    keep_rev = await world.revision(keep, current=True)
    seen: list[str] = []

    async def crash(step: str, item: lifecycle_sweep.Item) -> None:
        seen.append(step)
        # Crash on the second revision's step (or the document step), after earlier steps ran.
        if step == crash_at and (crash_at == "document" or seen.count(step) == 2):
            raise Crash

    with pytest.raises(Crash):
        await world.run(hook=crash)
    # Nothing was half-done to the kept document, and the run left a consistent state.
    assert keep in await world.documents() and world.has_object(keep, keep_rev)

    result = await world.run()
    assert result.items_failed == 0
    assert await world.documents() == {keep}
    assert await world.revisions() == {keep_rev}
    assert not world.has_object(doc, old) and not world.has_object(doc, cur)
    assert await world.scalar("SELECT count(*) FROM document_chunks") == 2
    assert await world.run() == SweepResult()


# --- M5-AC07 vs the sweep: a restore or rollback between steps wins ------------------------------


async def test_m5_ing20_ac07_a_restore_before_a_step_makes_the_sweep_skip_the_document(
    world: World,
) -> None:
    doc = await world.document(deleted_at=world.ago(days=8))
    cur = await world.revision(doc, current=True)

    async def restore(step: str, item: lifecycle_sweep.Item) -> None:
        # Committed on another connection after the candidate was selected.
        await world.sql("UPDATE documents SET deleted_at = NULL WHERE id = :d", d=doc)

    result = await world.run(hook=restore)

    assert result == SweepResult()
    assert await world.documents() == {doc}
    assert await world.revisions() == {cur}
    assert world.has_object(doc, cur) and await world.chunks_of(cur) == 2
    assert await world.access_of(doc) == 2


async def test_m5_ing20_ac07_a_rollback_before_a_step_keeps_the_revision(world: World) -> None:
    doc = await world.document()
    old = await world.revision(doc, superseded_at=world.ago(days=8), created_at=world.ago(days=20))
    await world.revision(doc, current=True, created_at=world.ago(days=8))

    async def rollback(step: str, item: lifecycle_sweep.Item) -> None:
        await world.sql("UPDATE document_revisions SET superseded_at = NULL WHERE id = :r", r=old)
        await world.sql("UPDATE documents SET current_revision_id = :r WHERE id = :d", r=old, d=doc)

    result = await world.run(hook=rollback)

    assert result.revisions_removed == 0 and result.objects_removed == 0
    assert old in await world.revisions() and world.has_object(doc, old)
    assert await world.chunks_of(old) == 2


# --- route, failures and audit (M5-AC11, M5-AC15) ------------------------------------------------


class FlakyStore(FakeObjectStore):
    """Refuses to delete one key, like an R2 outage or a read-only token."""

    def __init__(self, refuse: str) -> None:
        super().__init__()
        self.refuse = refuse

    async def delete(self, key: str) -> None:
        if key == self.refuse:
            raise RuntimeError("storage unavailable")
        await super().delete(key)


def sweep_client(engine: AsyncEngine, world: World, store: FakeObjectStore) -> httpx.AsyncClient:
    app = create_app(
        settings=make_settings(world.database_url),
        engine=engine,
        publisher=FakePublisher(),
        handlers={},
        clock=world.clock,
        object_store=store,
    )
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url=PUBLIC_URL, timeout=30)


def signed() -> dict[str, str]:
    return {"Upstash-Signature": sign(b"", sub=SWEEP_URL)}


async def test_m5_ing20_ac11_a_signed_delivery_runs_the_sweep_and_answers_the_counts(
    engine: AsyncEngine, world: World
) -> None:
    doc = await world.document(deleted_at=world.ago(days=8))
    await world.revision(doc, current=True)
    async with sweep_client(engine, world, world.store) as c:
        unsigned = await c.post(LIFECYCLE_SWEEP_PATH)
        assert unsigned.status_code == 401
        assert await world.documents() == {doc}
        response = await c.post(LIFECYCLE_SWEEP_PATH, headers=signed())
    assert response.status_code == 200, response.text
    assert response.json() == SweepResult(1, 1, 1, 2, 0, False).as_dict()
    assert await world.documents() == set()


async def test_m5_ing20_a_failed_item_answers_500_and_the_other_items_still_run(
    engine: AsyncEngine, world: World
) -> None:
    bad = await world.document(deleted_at=world.ago(days=9))
    bad_rev = await world.revision(bad, current=True, put_object=False)
    good = await world.document(deleted_at=world.ago(days=8))
    await world.revision(good, current=True, put_object=False)
    store = FlakyStore(refuse=f"documents/{bad}/{bad_rev}.pdf")
    async with sweep_client(engine, world, store) as c:
        response = await c.post(LIFECYCLE_SWEEP_PATH, headers=signed())
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "SWEEP_FAILED"
    # The failing item kept everything (the object step did not pass); the other was removed.
    assert await world.documents() == {bad}
    assert await world.revisions() == {bad_rev} and await world.chunks_of(bad_rev) == 2
    [audit] = await world.sweep_audits()
    assert audit.details["items_failed"] == 1 and audit.details["documents_removed"] == 1


async def test_m5_ac15_sec18_one_audit_row_per_run_with_counts_and_removed_ids_and_no_ip(
    world: World,
) -> None:
    """Every removal is audited (M5-AC15): the run row lists the removed document and revision
    ids next to the counts. Ids only: no storage key, title or file name, and no IP."""
    doc = await world.document(deleted_at=world.ago(days=8))
    rev = await world.revision(doc, current=True)
    await world.run()
    await world.run()  # an empty run is recorded too, so "the sweep ran" is observable
    first, second = await world.sweep_audits()
    keys = set(SweepResult().as_dict()) | {"removed_document_ids", "removed_revision_ids"}
    for row in (first, second):
        assert row.user_id is None and row.ip is None
        assert set(row.details) == keys
    assert first.details["documents_removed"] == 1
    assert first.details["removed_document_ids"] == [str(doc)]
    assert first.details["removed_revision_ids"] == [str(rev)]
    assert second.details == {
        **SweepResult().as_dict(),
        "removed_document_ids": [],
        "removed_revision_ids": [],
    }
    text_of_rows = str(first.details) + str(second.details)
    assert "documents/" not in text_of_rows and ".pdf" not in text_of_rows

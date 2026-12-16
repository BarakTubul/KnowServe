"""M5-02: the compare-and-swap promotion in ``ingest_revision`` (ADM-15, LIFE-08; M5-AC02, AC03,
AC05, AC06). Real PostgreSQL, the signed Worker endpoint, fake store and embedder, real PDF
extraction. The harness is the M3 one (``test_m3_ingest.py``).
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import text
from test_m3_ingest import Harness, h  # noqa: F401  (fixture)

from knowserve_core.ingestion_contract import INGEST_JOB_TYPE
from knowserve_core.jobs import enqueue_job
from knowserve_core.testing_fixtures import make_pdf, pdf_image_only, pdf_two_pages

pytestmark = [pytest.mark.m5, pytest.mark.worker, pytest.mark.integration]


async def ready_document(h: Harness) -> tuple[uuid.UUID, uuid.UUID]:  # noqa: F811
    """A ready, current, fully indexed document: (document, revision)."""
    doc_id, rev_id, job_id = await h.make(pdf_two_pages())
    async with h.client(h.app()) as c:
        assert (await h.deliver(c, job_id)).json() == {"result": "done"}
    return doc_id, rev_id


async def candidate(h: Harness, doc_id: uuid.UUID, pdf: bytes) -> tuple[uuid.UUID, uuid.UUID]:  # noqa: F811
    """A queued replacement revision with its job, as the replace route creates it."""
    rev_id = uuid.uuid4()
    key = f"documents/{doc_id}/{rev_id}.pdf"
    async with h.factory() as s, s.begin():
        job = await enqueue_job(s, INGEST_JOB_TYPE)
        await s.execute(
            text(
                "INSERT INTO document_revisions (id, document_id, storage_key, status, size_bytes, "
                "content_type, job_id) VALUES (:r, :d, :k, 'queued', :n, 'application/pdf', :j)"
            ),
            {"r": rev_id, "d": doc_id, "k": key, "n": len(pdf), "j": job.id},
        )
    await h.store.put(key, pdf, "application/pdf")
    return rev_id, job.id


async def pointer(h: Harness, doc_id: uuid.UUID) -> uuid.UUID | None:  # noqa: F811
    return (
        await h.one("SELECT current_revision_id FROM documents WHERE id = :d", d=doc_id)
    ).current_revision_id


async def test_m5_ac03_promotion_happens_only_after_the_full_publish_and_supersedes_the_old(
    h: Harness,  # noqa: F811
) -> None:
    doc_id, old = await ready_document(h)
    new, job = await candidate(h, doc_id, make_pdf(["A new version of the policy."]))
    seen: list[tuple[uuid.UUID | None, int]] = []

    async def during_embedding() -> None:
        seen.append((await pointer(h, doc_id), len(await h.chunks(new))))

    h.provider.on_embed = during_embedding
    async with h.client(h.app()) as c:
        assert (await h.deliver(c, job)).json() == {"result": "done"}
    assert seen == [(old, 0)]  # still the old revision, and nothing of the new one written
    assert await pointer(h, doc_id) == new
    old_row, new_row = await h.revision(old), await h.revision(new)
    assert old_row.status == "ready" and old_row.superseded_at is not None
    assert new_row.status == "ready" and new_row.superseded_at is None
    assert await h.chunks(old) and await h.chunks(new)  # the old index stays for rollback
    assert await h.visible() == [doc_id]


async def test_m5_ac02_a_failed_candidate_leaves_the_current_revision_untouched(
    h: Harness,  # noqa: F811
) -> None:
    doc_id, old = await ready_document(h)
    new, job = await candidate(h, doc_id, pdf_image_only())
    async with h.client(h.app()) as c:
        await h.deliver(c, job)
    assert (await h.revision(new)).status == "failed"
    assert await pointer(h, doc_id) == old
    assert (await h.revision(old)).superseded_at is None
    assert await h.chunks(new) == []
    assert await h.visible() == [doc_id]


async def test_m5_ac05_two_concurrent_promotions_leave_exactly_one_current_revision(
    h: Harness,  # noqa: F811
) -> None:
    doc_id, old = await ready_document(h)
    first, first_job = await candidate(h, doc_id, make_pdf(["First replacement text."]))
    second, second_job = await candidate(h, doc_id, make_pdf(["Second replacement text."]))
    # Both attempts start (and note the old revision as current) before either publishes.
    arrived: list[None] = []
    both_started = asyncio.Event()

    async def barrier() -> None:
        arrived.append(None)
        if len(arrived) == 2:
            both_started.set()
        await asyncio.wait_for(both_started.wait(), timeout=30)

    h.provider.on_embed = barrier
    async with h.client(h.app()) as c:
        await asyncio.gather(h.deliver(c, first_job), h.deliver(c, second_job))
    current = await pointer(h, doc_id)
    assert current is not None and current in (first, second)
    loser = second if current == first else first
    assert (await h.revision(current)).status == "ready"
    assert (await h.revision(current)).superseded_at is None
    assert await h.chunks(current)
    # The loser expected the old revision; it wrote nothing and failed so the Admin can decide.
    assert (await h.revision(loser)).status == "failed"
    assert (await h.revision(loser)).superseded_at is None
    assert await h.chunks(loser) == []
    assert (await h.revision(old)).superseded_at is not None


async def test_m5_ac06_a_candidate_of_a_deleted_document_is_never_promoted(
    h: Harness,  # noqa: F811
) -> None:
    doc_id, old = await ready_document(h)
    new, job = await candidate(h, doc_id, make_pdf(["Replacement text."]))

    async def delete() -> None:
        await h.sql("UPDATE documents SET deleted_at = now() WHERE id = :d", d=doc_id)

    h.provider.on_embed = delete
    async with h.client(h.app()) as c:
        await h.deliver(c, job)
    assert await pointer(h, doc_id) == old
    assert (await h.revision(old)).superseded_at is None
    new_row = await h.revision(new)
    assert (new_row.status, new_row.failure_reason) == ("failed", "DOCUMENT_DELETED")
    assert await h.chunks(new) == []


async def test_m5_ing19_a_redelivered_promoted_candidate_changes_nothing(
    h: Harness,  # noqa: F811
) -> None:
    doc_id, old = await ready_document(h)
    new, job = await candidate(h, doc_id, make_pdf(["Replacement text."]))
    async with h.client(h.app()) as c:
        await h.deliver(c, job)
        superseded = (await h.revision(old)).superseded_at
        chunks = await h.chunks(new)
        # A crash between publication and the job's `done`: the job is delivered again.
        await h.sql(
            "UPDATE jobs SET status='processing', claimed_by='dead', lease_expires_at = now() "
            "- interval '1 minute' WHERE id = :j",
            j=job,
        )
        assert (await h.deliver(c, job)).json() == {"result": "done"}
    assert await pointer(h, doc_id) == new
    assert (await h.revision(old)).superseded_at == superseded
    assert await h.chunks(new) == chunks


async def test_m5_ing17_reindex_of_a_superseded_revision_keeps_the_pointer(
    h: Harness,  # noqa: F811
) -> None:
    doc_id, old = await ready_document(h)
    new, job = await candidate(h, doc_id, make_pdf(["Replacement text."]))
    async with h.client(h.app()) as c:
        await h.deliver(c, job)
        # Reindex mode for the superseded revision: a ready revision without chunks.
        await h.sql("DELETE FROM document_chunks WHERE revision_id = :r", r=old)
        async with h.factory() as s, s.begin():
            reindex_job = await enqueue_job(s, INGEST_JOB_TYPE)
            await s.execute(
                text("UPDATE document_revisions SET job_id = :j WHERE id = :r"),
                {"j": reindex_job.id, "r": old},
            )
        assert (await h.deliver(c, reindex_job.id)).json() == {"result": "done"}
    assert await pointer(h, doc_id) == new
    old_row = await h.revision(old)
    assert old_row.status == "ready" and old_row.superseded_at is not None
    assert await h.chunks(old)

"""M5-02: replace of a ready document and rollback (ADM-15, LIFE-08; M5-AC01..AC05).

Real ``create_app``, real PostgreSQL, fake publisher, object store and embedder, and the real
Worker ingest handler (``knowserve_worker.ingest.IngestHandler``) driven in-process, so a
replacement goes the whole way: upload, private processing, compare-and-swap promotion, and what
users then see in the library, the bytes route and retrieval. Hard gates, no skips:

* the current revision stays served while a candidate is queued, processing or failed;
* replace and rollback never change access rows (ADM-05);
* concurrent rollbacks, or a replace racing a rollback, never leave a wrong or missing current
  revision (M5-AC05; the two-promotion race is in ``apps/worker/tests/test_m5_promotion.py``);
* rollback audit rows carry ids only and no client IP (SEC-18).
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from test_m3_admin_manage import (  # type: ignore[import-not-found]
    ENG,
    FIN,
    LEG,
    Factory,
    _settings,
    access_of,
    call,
    count,
    sql,
)

from knowserve_api.app import create_app
from knowserve_core.clock import FakeClock
from knowserve_core.embeddings import FakeEmbeddingProvider
from knowserve_core.job_hooks import NonRetryableJobError, RetryableJobError
from knowserve_core.object_store import FakeObjectStore
from knowserve_core.qstash import FakePublisher
from knowserve_core.ratelimit_pg import PostgresRateLimiter
from knowserve_core.retrieval import build_retrieval_statement
from knowserve_core.revision_hooks import mark_revision_failed
from knowserve_core.testing_fixtures import make_pdf, pdf_image_only, pdf_two_pages
from knowserve_worker.ingest import IngestHandler

pytestmark = [pytest.mark.m5, pytest.mark.admin, pytest.mark.api, pytest.mark.integration]

V1 = pdf_two_pages()
V2 = make_pdf(["Version two of the leave policy.", "Approved changes for the new year."])
V3 = make_pdf(["Version three of the leave policy, a later edit."])


@pytest.fixture
def publisher() -> FakePublisher:
    return FakePublisher()


@pytest.fixture
def store() -> FakeObjectStore:
    return FakeObjectStore()


@pytest_asyncio.fixture
async def app(
    engine: AsyncEngine, clock: FakeClock, publisher: FakePublisher, store: FakeObjectStore
) -> FastAPI:
    return create_app(
        _settings(),
        engine=engine,
        publisher=publisher,
        rate_limiter=PostgresRateLimiter(clock),
        clock=clock,
        object_store=store,
    )


@pytest_asyncio.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://api.test"
    ) as c:
        yield c


@pytest_asyncio.fixture
async def admin(make_user: Any, make_session: Any) -> Any:
    return await make_session(await make_user("admin"), department_id=None)


@pytest_asyncio.fixture
async def reader(make_user: Any, make_session: Any) -> Any:
    """A registered user of Finance, the department every test document is shared with."""
    return await make_session(await make_user("registered"), department_id=FIN)


# --- helpers -------------------------------------------------------------------------------------


class _Ctx:
    """The part of the Worker's job context the ingest handler uses. The fence is the Worker's
    concern and has its own tests (ING-15); here a plain transaction stands in for it."""

    def __init__(self, factory: Factory, job_id: uuid.UUID) -> None:
        self.job_id = job_id
        self._factory = factory

    @asynccontextmanager
    async def fenced_session(self) -> AsyncIterator[AsyncSession]:
        async with self._factory() as session, session.begin():
            yield session


async def run_worker(factory: Factory, store: FakeObjectStore, revision_id: str) -> None:
    """Process one revision's job as the Worker would, including the terminal-failure hook."""
    async with factory() as s:
        job_id = (
            await s.execute(
                text("SELECT job_id FROM document_revisions WHERE id = :r"),
                {"r": uuid.UUID(revision_id)},
            )
        ).scalar_one()
    handler = IngestHandler(factory, store, FakeEmbeddingProvider(), _settings())
    try:
        await handler(_Ctx(factory, job_id))
    except (NonRetryableJobError, RetryableJobError) as exc:
        async with factory() as s, s.begin():
            await s.execute(
                text("UPDATE jobs SET status='failed', attempts=3, completed_at=now() WHERE id=:j"),
                {"j": job_id},
            )
            await mark_revision_failed(s, job_id, exc.failure_code)
        return
    await sql(factory, "UPDATE jobs SET status='done', completed_at=now() WHERE id = :j", j=job_id)


def _headers(session: Any, key: str | None = None) -> dict[str, str]:
    headers = dict(session.headers)
    headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in session.cookies.items())
    if key:
        headers["Idempotency-Key"] = key
    return headers


async def upload_ready(
    client: httpx.AsyncClient, admin: Any, factory: Factory, store: FakeObjectStore
) -> tuple[uuid.UUID, str]:
    """A ready document (owner Finance, shared with Finance and Legal) through the real routes."""
    response = await client.post(
        "/v1/admin/documents",
        headers=_headers(admin, f"create-{uuid.uuid4().hex}"),
        data={
            "title": "Leave policy",
            "owner_department_id": str(FIN),
            "allowed_department_ids": [str(FIN), str(LEG)],
        },
        files={"file": ("leave.pdf", V1, "application/pdf")},
    )
    assert response.status_code == 202, response.text
    body = response.json()
    await run_worker(factory, store, body["revision_id"])
    return uuid.UUID(body["document_id"]), body["revision_id"]


def replace(
    client: httpx.AsyncClient, admin: Any, doc_id: uuid.UUID, data: bytes, key: str | None = None
) -> Any:
    return client.post(
        f"/v1/admin/documents/{doc_id}/replace",
        headers=_headers(admin, key or f"replace-{uuid.uuid4().hex}"),
        files={"file": ("new.pdf", data, "application/pdf")},
    )


def rollback(client: httpx.AsyncClient, admin: Any, doc_id: Any, revision_id: Any) -> Any:
    return client.post(
        f"/v1/admin/documents/{doc_id}/rollback",
        headers=_headers(admin),
        json={"revision_id": str(revision_id)},
    )


async def detail(client: httpx.AsyncClient, admin: Any, doc_id: uuid.UUID) -> dict[str, Any]:
    response = await call(client, "GET", f"/v1/admin/documents/{doc_id}", admin)
    assert response.status_code == 200
    return response.json()


async def state(factory: Factory, doc_id: uuid.UUID) -> dict[str, Any]:
    """The pointer and every revision's status and superseded mark."""
    async with factory() as s:
        current = (
            await s.execute(
                text("SELECT current_revision_id::text FROM documents WHERE id = :d"), {"d": doc_id}
            )
        ).scalar()
        rows = (
            await s.execute(
                text(
                    "SELECT id::text, status, superseded_at IS NOT NULL AS superseded, "
                    "(SELECT count(*) FROM document_chunks c WHERE c.revision_id = r.id) AS chunks "
                    "FROM document_revisions r WHERE document_id = :d"
                ),
                {"d": doc_id},
            )
        ).all()
    return {
        "current": current,
        "revisions": {r.id: (r.status, r.superseded, r.chunks > 0) for r in rows},
    }


async def what_users_see(
    client: httpx.AsyncClient, reader: Any, factory: Factory, doc_id: uuid.UUID
) -> tuple[bool, bytes | None, set[str]]:
    """(listed in the library, the PDF bytes served, revision ids retrieval can return)."""
    listing = (await call(client, "GET", "/v1/documents", reader)).json()
    listed = str(doc_id) in {item["id"] for item in listing["items"]}
    content = await call(client, "GET", f"/v1/documents/{doc_id}/content", reader)
    data = content.content if content.status_code == 200 else None
    provider = FakeEmbeddingProvider()
    statement = build_retrieval_statement(
        FIN,
        (await provider.embed(["leave policy"]))[0],
        embedding_model=provider.model,
        dimensions=provider.dimensions,
        top_k=100,
        min_similarity=-1.0,
    )
    async with factory() as s:
        rows = (await s.execute(statement)).mappings().all()
    return listed, data, {str(r["revision_id"]) for r in rows if r["document_id"] == doc_id}


async def replaced_and_promoted(
    client: httpx.AsyncClient,
    admin: Any,
    clock: FakeClock,
    factory: Factory,
    store: FakeObjectStore,
) -> tuple[uuid.UUID, str, str]:
    """A document whose first revision was replaced by a second one: (document, old, new)."""
    doc_id, first = await upload_ready(client, admin, factory, store)
    clock.advance(minutes=1)
    response = await replace(client, admin, doc_id, V2)
    assert response.status_code == 202, response.text
    second = response.json()["revision_id"]
    await run_worker(factory, store, second)
    return doc_id, first, second


# --- M5-AC01, M5-AC03: replace keeps the old revision served, then promotes -----------------------


async def test_m5_ac01_adm15_replace_of_a_ready_document_keeps_the_current_revision_served(
    client: httpx.AsyncClient,
    admin: Any,
    reader: Any,
    clock: FakeClock,
    session_factory: Factory,
    publisher: FakePublisher,
    store: FakeObjectStore,
) -> None:
    doc_id, first = await upload_ready(client, admin, session_factory, store)
    before = await detail(client, admin, doc_id)
    assert before["status"] == "ready" and before["can_replace"] is True
    assert before["current_revision_id"] == first and before["previous_revision"] is None
    assert before["can_rollback"] is False
    access_before = await access_of(session_factory, doc_id)
    jobs_before = await count(session_factory, "jobs")
    published_before = len(publisher.published)

    clock.advance(minutes=1)
    response = await replace(client, admin, doc_id, V2)
    assert response.status_code == 202, response.text
    body = response.json()
    candidate = body["revision_id"]
    assert candidate != first and body["document_id"] == str(doc_id)
    assert body["status"] == "queued" and body["current_revision_id"] == first
    assert body["can_replace"] is False and body["can_rollback"] is False
    assert await count(session_factory, "jobs") == jobs_before + 1
    assert len(publisher.published) == published_before + 1
    assert await access_of(session_factory, doc_id) == access_before
    async with session_factory() as s:
        audit_row = (
            await s.execute(
                text("SELECT ip, details FROM audit_events WHERE event = 'admin.document.replaced'")
            )
        ).one()
    assert audit_row.ip is None
    assert audit_row.details["previous_revision_id"] == first
    assert audit_row.details["revision_id"] == candidate

    # Queued, then processing: users still get the first revision everywhere.
    assert await what_users_see(client, reader, session_factory, doc_id) == (True, V1, {first})
    await sql(
        session_factory,
        "UPDATE document_revisions SET status='processing', phase='embedding' WHERE id = :r",
        r=uuid.UUID(candidate),
    )
    assert await what_users_see(client, reader, session_factory, doc_id) == (True, V1, {first})
    during = await detail(client, admin, doc_id)
    assert during["status"] == "processing" and during["revision_id"] == candidate
    assert during["current_revision_id"] == first and during["can_replace"] is False
    await sql(
        session_factory,
        "UPDATE document_revisions SET status='queued', phase=NULL WHERE id = :r",
        r=uuid.UUID(candidate),
    )


async def test_m5_ac03_life08_promotion_switches_after_publish_and_marks_the_old_superseded(
    client: httpx.AsyncClient,
    admin: Any,
    reader: Any,
    clock: FakeClock,
    session_factory: Factory,
    store: FakeObjectStore,
) -> None:
    doc_id, first, second = await replaced_and_promoted(
        client, admin, clock, session_factory, store
    )
    after = await state(session_factory, doc_id)
    assert after["current"] == second
    assert after["revisions"] == {
        first: ("ready", True, True),  # superseded, chunks kept for rollback (decision 3)
        second: ("ready", False, True),
    }
    assert await what_users_see(client, reader, session_factory, doc_id) == (True, V2, {second})

    body = await detail(client, admin, doc_id)
    assert body["revision_id"] == second and body["status"] == "ready"
    assert body["current_revision_id"] == second
    assert body["can_replace"] is True and body["can_rollback"] is True
    previous = body["previous_revision"]
    assert previous["revision_id"] == first and previous["ready_at"] is not None
    superseded = previous["superseded_at"]
    assert datetime.fromisoformat(previous["rollback_until"]) - datetime.fromisoformat(
        superseded
    ) == timedelta(days=7)
    listing = (await call(client, "GET", "/v1/admin/documents", admin)).json()["items"]
    assert [item["previous_revision"]["revision_id"] for item in listing] == [first]


# --- M5-AC02: a failed candidate changes nothing users see ---------------------------------------


async def test_m5_ac02_a_failed_replacement_changes_nothing_and_can_be_replaced_again(
    client: httpx.AsyncClient,
    admin: Any,
    reader: Any,
    clock: FakeClock,
    session_factory: Factory,
    store: FakeObjectStore,
) -> None:
    doc_id, first = await upload_ready(client, admin, session_factory, store)
    seen_before = await what_users_see(client, reader, session_factory, doc_id)
    assert seen_before == (True, V1, {first})
    clock.advance(minutes=1)
    failing = (await replace(client, admin, doc_id, pdf_image_only())).json()["revision_id"]
    await run_worker(session_factory, store, failing)

    after = await state(session_factory, doc_id)
    assert after["current"] == first
    assert after["revisions"][first] == ("ready", False, True)
    assert after["revisions"][failing] == ("failed", False, False)
    assert await what_users_see(client, reader, session_factory, doc_id) == seen_before

    body = await detail(client, admin, doc_id)
    assert body["revision_id"] == failing and body["status"] == "failed"
    assert body["failure_code"] == "NO_EXTRACTABLE_TEXT"
    assert body["current_revision_id"] == first
    assert body["can_retry"] is True and body["can_replace"] is True
    assert body["previous_revision"] is None and body["can_rollback"] is False

    clock.advance(minutes=1)
    again = await replace(client, admin, doc_id, V2)
    assert again.status_code == 202, again.text
    await run_worker(session_factory, store, again.json()["revision_id"])
    final = await state(session_factory, doc_id)
    assert final["current"] == again.json()["revision_id"]
    assert final["revisions"][first] == ("ready", True, True)
    assert final["revisions"][failing] == ("failed", False, False)
    assert (await detail(client, admin, doc_id))["previous_revision"]["revision_id"] == first


@pytest.mark.parametrize("candidate_status", ["queued", "processing"])
async def test_m5_adm15_replace_while_another_revision_is_in_progress_is_409(
    client: httpx.AsyncClient,
    admin: Any,
    clock: FakeClock,
    session_factory: Factory,
    publisher: FakePublisher,
    store: FakeObjectStore,
    candidate_status: str,
) -> None:
    doc_id, _ = await upload_ready(client, admin, session_factory, store)
    clock.advance(minutes=1)
    candidate = (await replace(client, admin, doc_id, V2)).json()["revision_id"]
    await sql(
        session_factory,
        "UPDATE document_revisions SET status = :s WHERE id = :r",
        s=candidate_status,
        r=uuid.UUID(candidate),
    )
    before = await state(session_factory, doc_id)
    objects = len(store._objects)  # type: ignore[attr-defined]
    published = len(publisher.published)
    clock.advance(minutes=1)
    response = await replace(client, admin, doc_id, V3)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DOCUMENT_NOT_REPLACEABLE"
    assert await state(session_factory, doc_id) == before
    assert len(store._objects) == objects  # type: ignore[attr-defined]
    assert len(publisher.published) == published


async def test_m5_adm15_same_key_replays_the_ready_replacement(
    client: httpx.AsyncClient,
    admin: Any,
    clock: FakeClock,
    session_factory: Factory,
    store: FakeObjectStore,
) -> None:
    doc_id, _ = await upload_ready(client, admin, session_factory, store)
    clock.advance(minutes=1)
    first = await replace(client, admin, doc_id, V2, key="ready-replace-key-1")
    again = await replace(client, admin, doc_id, V2, key="ready-replace-key-1")
    assert first.status_code == again.status_code == 202
    assert again.json() == first.json()
    assert len((await state(session_factory, doc_id))["revisions"]) == 2


async def test_m5_ac05_concurrent_replacements_of_a_ready_document_start_one_attempt(
    client: httpx.AsyncClient,
    admin: Any,
    clock: FakeClock,
    session_factory: Factory,
    store: FakeObjectStore,
) -> None:
    doc_id, first = await upload_ready(client, admin, session_factory, store)
    clock.advance(minutes=1)
    results = await asyncio.gather(*[replace(client, admin, doc_id, V2) for _ in range(3)])
    assert sorted(r.status_code for r in results) == [202, 409, 409]
    after = await state(session_factory, doc_id)
    assert after["current"] == first and len(after["revisions"]) == 2


# --- M5-AC04: rollback ---------------------------------------------------------------------------


async def test_m5_ac04_rollback_within_grace_restores_the_previous_revision_atomically(
    client: httpx.AsyncClient,
    admin: Any,
    reader: Any,
    clock: FakeClock,
    session_factory: Factory,
    store: FakeObjectStore,
) -> None:
    doc_id, first, second = await replaced_and_promoted(
        client, admin, clock, session_factory, store
    )
    access_before = await access_of(session_factory, doc_id)
    response = await rollback(client, admin, doc_id, first)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["current_revision_id"] == first
    assert body["revision_id"] == first and body["status"] == "ready"
    assert body["previous_revision"]["revision_id"] == second
    assert body["can_replace"] is True

    after = await state(session_factory, doc_id)
    assert after["current"] == first
    assert after["revisions"] == {first: ("ready", False, True), second: ("ready", True, True)}
    assert await access_of(session_factory, doc_id) == access_before
    assert await what_users_see(client, reader, session_factory, doc_id) == (True, V1, {first})

    # The same request again names a revision that is now current: 409, nothing flips back.
    repeat = await rollback(client, admin, doc_id, first)
    assert repeat.status_code == 409
    assert repeat.json()["error"]["code"] == "ROLLBACK_NOT_AVAILABLE"
    assert await state(session_factory, doc_id) == after


async def test_m5_ac15_sec18_rollback_is_audited_with_ids_only_and_no_ip(
    client: httpx.AsyncClient,
    admin: Any,
    clock: FakeClock,
    session_factory: Factory,
    store: FakeObjectStore,
) -> None:
    doc_id, first, second = await replaced_and_promoted(
        client, admin, clock, session_factory, store
    )
    assert (await rollback(client, admin, doc_id, first)).status_code == 200
    async with session_factory() as s:
        row = (
            await s.execute(
                text(
                    "SELECT user_id, ip, details FROM audit_events "
                    "WHERE event = 'admin.document.rolled_back'"
                )
            )
        ).one()
    assert row.user_id == admin.user_id and row.ip is None
    assert row.details == {
        "document_id": str(doc_id),
        "revision_id": first,
        "previous_revision_id": second,
    }
    blob = json.dumps(row.details)
    for forbidden in ("Leave policy", "leave.pdf", "new.pdf", "documents/"):
        assert forbidden not in blob


async def test_m5_ac04_rollback_after_the_grace_period_is_409_and_not_offered(
    client: httpx.AsyncClient,
    admin: Any,
    clock: FakeClock,
    session_factory: Factory,
    store: FakeObjectStore,
) -> None:
    doc_id, first, second = await replaced_and_promoted(
        client, admin, clock, session_factory, store
    )
    await sql(
        session_factory,
        "UPDATE document_revisions SET superseded_at = now() - interval '7 days 1 minute' "
        "WHERE id = :r",
        r=uuid.UUID(first),
    )
    body = await detail(client, admin, doc_id)
    assert body["previous_revision"] is None and body["can_rollback"] is False
    before = await state(session_factory, doc_id)
    response = await rollback(client, admin, doc_id, first)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ROLLBACK_NOT_AVAILABLE"
    assert await state(session_factory, doc_id) == before
    assert before["current"] == second
    assert await count(session_factory, "audit_events", "event = 'admin.document.rolled_back'") == 0


async def test_m5_ac04_rollback_waits_for_a_candidate_in_progress(
    client: httpx.AsyncClient,
    admin: Any,
    clock: FakeClock,
    session_factory: Factory,
    store: FakeObjectStore,
) -> None:
    doc_id, first, second = await replaced_and_promoted(
        client, admin, clock, session_factory, store
    )
    clock.advance(minutes=1)
    candidate = (await replace(client, admin, doc_id, V3)).json()["revision_id"]
    body = await detail(client, admin, doc_id)
    assert body["previous_revision"]["revision_id"] == first and body["can_rollback"] is False
    before = await state(session_factory, doc_id)
    response = await rollback(client, admin, doc_id, first)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ROLLBACK_NOT_AVAILABLE"
    assert await state(session_factory, doc_id) == before

    # Once the candidate is promoted, `second` is the previous revision and `first` is stale.
    await run_worker(session_factory, store, candidate)
    after_promotion = await state(session_factory, doc_id)
    assert after_promotion["current"] == candidate
    stale = await rollback(client, admin, doc_id, first)
    assert stale.status_code == 409
    assert (await rollback(client, admin, doc_id, second)).status_code == 200


async def test_m5_ac04_rollback_is_offered_next_to_a_failed_candidate(
    client: httpx.AsyncClient,
    admin: Any,
    reader: Any,
    clock: FakeClock,
    session_factory: Factory,
    store: FakeObjectStore,
) -> None:
    doc_id, first, second = await replaced_and_promoted(
        client, admin, clock, session_factory, store
    )
    clock.advance(minutes=1)
    failing = (await replace(client, admin, doc_id, pdf_image_only())).json()["revision_id"]
    await run_worker(session_factory, store, failing)
    body = await detail(client, admin, doc_id)
    assert body["status"] == "failed" and body["can_rollback"] is True
    assert (await rollback(client, admin, doc_id, first)).status_code == 200
    assert await what_users_see(client, reader, session_factory, doc_id) == (True, V1, {first})
    # The failed attempt is still the newest revision, so the Admin keeps seeing it (with Retry and
    # Replace) next to the restored current revision; users see only the current one.
    restored = await detail(client, admin, doc_id)
    assert restored["current_revision_id"] == first
    assert restored["revision_id"] == failing and restored["status"] == "failed"
    assert restored["previous_revision"]["revision_id"] == second


async def test_m5_ac04_after_a_rollback_an_older_failed_attempt_is_not_shown_again(
    client: httpx.AsyncClient,
    admin: Any,
    clock: FakeClock,
    session_factory: Factory,
    store: FakeObjectStore,
) -> None:
    doc_id, first = await upload_ready(client, admin, session_factory, store)
    clock.advance(minutes=1)
    failing = (await replace(client, admin, doc_id, pdf_image_only())).json()["revision_id"]
    await run_worker(session_factory, store, failing)
    clock.advance(minutes=1)
    second = (await replace(client, admin, doc_id, V2)).json()["revision_id"]
    await run_worker(session_factory, store, second)
    assert (await rollback(client, admin, doc_id, first)).status_code == 200
    # A later successful replacement overtook the failed attempt: the Admin sees the restored one.
    restored = await detail(client, admin, doc_id)
    assert restored["revision_id"] == first and restored["status"] == "ready"
    assert restored["can_retry"] is False and restored["can_replace"] is True


async def test_m5_ac04_rollback_to_anything_but_the_previous_revision_is_409(
    client: httpx.AsyncClient,
    admin: Any,
    clock: FakeClock,
    session_factory: Factory,
    store: FakeObjectStore,
) -> None:
    doc_id, first, second = await replaced_and_promoted(
        client, admin, clock, session_factory, store
    )
    other_doc, other_first = await upload_ready(client, admin, session_factory, store)
    never_replaced = await detail(client, admin, other_doc)
    assert never_replaced["previous_revision"] is None
    before = await state(session_factory, doc_id)
    for target_doc, revision in (
        (doc_id, second),  # the current one
        (doc_id, uuid.uuid4()),  # unknown
        (doc_id, other_first),  # another document's revision
        (other_doc, first),  # this document's revision through another document
        (other_doc, other_first),  # a document that was never replaced
    ):
        response = await rollback(client, admin, target_doc, revision)
        assert response.status_code == 409, (target_doc, revision)
        assert response.json()["error"]["code"] == "ROLLBACK_NOT_AVAILABLE"
    assert await state(session_factory, doc_id) == before


async def test_m5_sec17_rollback_of_unknown_or_deleted_documents_is_the_uniform_404(
    client: httpx.AsyncClient,
    admin: Any,
    clock: FakeClock,
    session_factory: Factory,
    store: FakeObjectStore,
) -> None:
    doc_id, first, _ = await replaced_and_promoted(client, admin, clock, session_factory, store)
    await sql(session_factory, "UPDATE documents SET deleted_at = now() WHERE id = :d", d=doc_id)
    for target in (doc_id, uuid.uuid4(), "not-a-uuid"):
        response = await rollback(client, admin, target, first)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "DOCUMENT_NOT_FOUND"


async def test_m5_sec17_rollback_needs_the_admin_and_csrf(
    client: httpx.AsyncClient,
    admin: Any,
    reader: Any,
    clock: FakeClock,
    session_factory: Factory,
    store: FakeObjectStore,
) -> None:
    doc_id, first, second = await replaced_and_promoted(
        client, admin, clock, session_factory, store
    )
    assert (await rollback(client, reader, doc_id, first)).status_code == 403
    no_csrf = _headers(admin)
    no_csrf.pop("X-CSRF-Token")
    response = await client.post(
        f"/v1/admin/documents/{doc_id}/rollback",
        headers=no_csrf,
        json={"revision_id": first},
    )
    assert response.status_code == 403
    assert (await state(session_factory, doc_id))["current"] == second


# --- ADM-05: access never changes ----------------------------------------------------------------


async def test_m5_adm05_replace_promotion_and_rollback_never_change_access_rows(
    client: httpx.AsyncClient,
    admin: Any,
    clock: FakeClock,
    session_factory: Factory,
    store: FakeObjectStore,
) -> None:
    doc_id, first = await upload_ready(client, admin, session_factory, store)
    narrowed = await call(
        client,
        "PATCH",
        f"/v1/admin/documents/{doc_id}/access",
        admin,
        json={"allowed_department_ids": [str(ENG)]},
    )
    assert narrowed.status_code == 200
    expected = {ENG}
    clock.advance(minutes=1)
    second = (await replace(client, admin, doc_id, V2)).json()["revision_id"]
    assert await access_of(session_factory, doc_id) == expected
    await run_worker(session_factory, store, second)
    assert await access_of(session_factory, doc_id) == expected
    assert (await rollback(client, admin, doc_id, first)).status_code == 200
    assert await access_of(session_factory, doc_id) == expected
    assert {d["id"] for d in (await detail(client, admin, doc_id))["allowed_departments"]} == {
        str(ENG)
    }


# --- M5-AC05: concurrent promotions --------------------------------------------------------------


def _coherent(after: dict[str, Any]) -> None:
    """The current revision exists, is ready, has its chunks and is not marked superseded."""
    current = after["current"]
    assert current is not None and current in after["revisions"]
    assert after["revisions"][current] == ("ready", False, True)


async def test_m5_ac05_two_concurrent_rollbacks_flip_the_document_once(
    client: httpx.AsyncClient,
    admin: Any,
    clock: FakeClock,
    session_factory: Factory,
    store: FakeObjectStore,
) -> None:
    doc_id, first, second = await replaced_and_promoted(
        client, admin, clock, session_factory, store
    )
    results = await asyncio.gather(*[rollback(client, admin, doc_id, first) for _ in range(3)])
    assert sorted(r.status_code for r in results) == [200, 409, 409]
    after = await state(session_factory, doc_id)
    _coherent(after)
    assert after["current"] == first and after["revisions"][second] == ("ready", True, True)
    assert await count(session_factory, "audit_events", "event = 'admin.document.rolled_back'") == 1


async def test_m5_ac05_replace_racing_a_rollback_leaves_one_coherent_outcome(
    client: httpx.AsyncClient,
    admin: Any,
    clock: FakeClock,
    session_factory: Factory,
    store: FakeObjectStore,
) -> None:
    doc_id, first, second = await replaced_and_promoted(
        client, admin, clock, session_factory, store
    )
    clock.advance(minutes=1)
    replaced, rolled = await asyncio.gather(
        replace(client, admin, doc_id, V3), rollback(client, admin, doc_id, first)
    )
    assert replaced.status_code in (202, 409) and rolled.status_code in (200, 409)
    assert (replaced.status_code, rolled.status_code) != (409, 409)
    after = await state(session_factory, doc_id)
    _coherent(after)
    assert after["current"] == (first if rolled.status_code == 200 else second)
    if replaced.status_code == 202:
        candidate = replaced.json()["revision_id"]
        assert after["revisions"][candidate] == ("queued", False, False)
        # Whichever came first, the candidate now promotes over what users see at that moment.
        await run_worker(session_factory, store, candidate)
        final = await state(session_factory, doc_id)
        _coherent(final)
        assert final["current"] == candidate
        assert all(
            superseded
            for revision, (_, superseded, _) in final["revisions"].items()
            if revision != candidate
        )


# --- M6 (OPEN-37 point 3, migration 0009): the live version's file name -------------------------


async def test_m6_the_file_name_follows_the_live_version_through_replace_and_rollback(
    client: httpx.AsyncClient,
    admin: Any,
    clock: FakeClock,
    session_factory: Factory,
    store: FakeObjectStore,
) -> None:
    doc_id, first, second = await replaced_and_promoted(
        client, admin, clock, session_factory, store
    )
    assert (await detail(client, admin, doc_id))["filename"] == "new.pdf"
    listing = (await call(client, "GET", "/v1/admin/documents", admin)).json()["items"]
    assert [item["filename"] for item in listing] == ["new.pdf"]
    response = await rollback(client, admin, doc_id, first)
    assert response.status_code == 200, response.text
    assert response.json()["filename"] == "leave.pdf"
    assert (await detail(client, admin, doc_id))["filename"] == "leave.pdf"

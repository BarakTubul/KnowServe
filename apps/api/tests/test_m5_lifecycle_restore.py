"""M5-03: delete grace, restore and the "recently deleted" list (ADM-08, LIFE-06; M5-AC06, M5-AC07,
M5-AC15).

Real ``create_app``, real PostgreSQL, fake clock. The authorization matrix (session 401, CSRF and
Origin 403, Admin 403) for both routes is in ``test_m3_admin_contract.py`` with every other Admin
route; this file holds the behaviour, the uniform 404 and the audit rows. Every test also runs on
a one-connection pool (``KS_TEST_POOL_SIZE=1``).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from knowserve_api.app import create_app
from knowserve_core import lifecycle_sweep
from knowserve_core.clock import FakeClock
from knowserve_core.lifecycle_contract import AUDIT_RESTORED
from knowserve_core.object_store import FakeObjectStore
from knowserve_core.qstash import FakePublisher
from knowserve_core.ratelimit_pg import PostgresRateLimiter
from knowserve_core.settings import Settings
from knowserve_core.testing import DEPARTMENT_IDS, make_document

pytestmark = [pytest.mark.m5, pytest.mark.admin, pytest.mark.api, pytest.mark.integration]

Factory = async_sessionmaker[AsyncSession]
FIN = uuid.UUID(DEPARTMENT_IDS["finance"])
GRACE = timedelta(days=7)
ORIGIN = "http://localhost:5173"


def _settings(**overrides: Any) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        api_allowed_origins=[ORIGIN],
        **overrides,
    )


@pytest.fixture
def clock() -> FakeClock:
    # The delete route stamps ``deleted_at`` with the database clock; start the app clock there.
    return FakeClock(datetime.now(UTC))


@pytest_asyncio.fixture
async def app(engine: AsyncEngine, clock: FakeClock) -> FastAPI:
    return create_app(
        _settings(),
        engine=engine,
        publisher=FakePublisher(),
        rate_limiter=PostgresRateLimiter(clock),
        clock=clock,
        object_store=FakeObjectStore(),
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
    """A registered Finance user, to see what the library shows."""
    return await make_session(await make_user("registered"), department_id=FIN)


async def new_document(factory: Factory, **kw: Any) -> uuid.UUID:
    async with factory() as s, s.begin():
        return (await make_document(s, **kw)).id


async def set_deleted(factory: Factory, doc: uuid.UUID, at: datetime | None) -> None:
    async with factory() as s, s.begin():
        await s.execute(
            text("UPDATE documents SET deleted_at = :at WHERE id = :id"), {"at": at, "id": doc}
        )


async def row(factory: Factory, doc: uuid.UUID) -> Any:
    async with factory() as s:
        return (
            await s.execute(
                text("SELECT deleted_at, current_revision_id FROM documents WHERE id = :id"),
                {"id": doc},
            )
        ).first()


async def access(factory: Factory, doc: uuid.UUID) -> set[uuid.UUID]:
    async with factory() as s:
        return set(
            (
                await s.execute(
                    text(
                        "SELECT department_id FROM document_department_access "
                        "WHERE document_id = :id"
                    ),
                    {"id": doc},
                )
            ).scalars()
        )


async def restore_audits(factory: Factory) -> list[Any]:
    async with factory() as s:
        return list(
            (
                await s.execute(
                    text("SELECT user_id, ip, details FROM audit_events WHERE event = :e"),
                    {"e": AUDIT_RESTORED},
                )
            ).all()
        )


async def restore(client: httpx.AsyncClient, session: Any, doc: Any) -> httpx.Response:
    return await client.post(
        f"/v1/admin/documents/{doc}/restore", cookies=session.cookies, headers=session.headers
    )


async def deleted_list(client: httpx.AsyncClient, session: Any, **params: Any) -> httpx.Response:
    return await client.get("/v1/admin/documents/deleted", cookies=session.cookies, params=params)


# --- M5-AC07: restore ------------------------------------------------------------------------


async def test_m5_ac07_restore_within_grace_brings_back_the_same_document(
    client: httpx.AsyncClient, session_factory: Factory, admin: Any, reader: Any
) -> None:
    doc = await new_document(session_factory, allowed=("finance", "legal"))
    before = await row(session_factory, doc)
    before_access = await access(session_factory, doc)

    deleted = await client.delete(
        f"/v1/admin/documents/{doc}", cookies=admin.cookies, headers=admin.headers
    )
    assert deleted.status_code == 204
    # M5-AC06: hidden from the user path on the next request.
    hidden = await client.get(f"/v1/documents/{doc}", cookies=reader.cookies)
    assert hidden.status_code == 404

    response = await restore(client, admin, doc)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["document_id"] == str(doc)
    # The document's only revision is its current one (``current_revision_id`` in the response is
    # filled by the M5-02 views; the database row is checked below).
    assert body["revision_id"] == str(before.current_revision_id)
    assert body["status"] == "ready"
    assert {d["id"] for d in body["allowed_departments"]} == {str(d) for d in before_access}
    after = await row(session_factory, doc)
    assert after.deleted_at is None and after.current_revision_id == before.current_revision_id
    assert await access(session_factory, doc) == before_access
    visible = await client.get(f"/v1/documents/{doc}", cookies=reader.cookies)
    assert visible.status_code == 200


async def test_m5_ac07_restore_after_grace_is_the_uniform_404_and_changes_nothing(
    client: httpx.AsyncClient, session_factory: Factory, admin: Any, clock: FakeClock
) -> None:
    doc = await new_document(session_factory)
    deleted_at = clock.now() - GRACE  # exactly at the boundary: no longer restorable
    await set_deleted(session_factory, doc, deleted_at)

    response = await restore(client, admin, doc)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "DOCUMENT_NOT_FOUND"
    assert (await row(session_factory, doc)).deleted_at == deleted_at
    assert await restore_audits(session_factory) == []


async def test_m5_ac07_restore_one_second_before_the_end_of_grace_still_works(
    client: httpx.AsyncClient, session_factory: Factory, admin: Any, clock: FakeClock
) -> None:
    doc = await new_document(session_factory)
    await set_deleted(session_factory, doc, clock.now() - GRACE + timedelta(seconds=1))
    response = await restore(client, admin, doc)
    assert response.status_code == 200, response.text


async def test_m5_ac07_restore_after_the_sweep_removed_the_document_is_404(
    client: httpx.AsyncClient, session_factory: Factory, admin: Any, clock: FakeClock
) -> None:
    doc = await new_document(session_factory)
    await set_deleted(session_factory, doc, clock.now() - GRACE - timedelta(hours=1))
    result = await lifecycle_sweep.run(
        session_factory, lambda: FakeObjectStore(), _settings(), clock
    )
    assert result.documents_removed == 1

    response = await restore(client, admin, doc)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "DOCUMENT_NOT_FOUND"


async def test_m5_sec17_restore_unknown_and_malformed_ids_are_the_same_404(
    client: httpx.AsyncClient, admin: Any
) -> None:
    for doc in (uuid.uuid4(), "not-a-uuid"):
        response = await restore(client, admin, doc)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "DOCUMENT_NOT_FOUND"


async def test_m5_ac07_restoring_a_live_document_returns_it_unchanged_without_an_audit_row(
    client: httpx.AsyncClient, session_factory: Factory, admin: Any
) -> None:
    doc = await new_document(session_factory)
    async with session_factory() as s:
        updated_before = (
            await s.execute(text("SELECT updated_at FROM documents WHERE id = :id"), {"id": doc})
        ).scalar_one()

    response = await restore(client, admin, doc)

    assert response.status_code == 200
    assert response.json()["document_id"] == str(doc)
    async with session_factory() as s:
        updated_after = (
            await s.execute(text("SELECT updated_at FROM documents WHERE id = :id"), {"id": doc})
        ).scalar_one()
    assert updated_after == updated_before
    assert await restore_audits(session_factory) == []


async def test_m5_ac15_sec18_a_repeated_restore_writes_one_audit_row_with_ids_only(
    client: httpx.AsyncClient, session_factory: Factory, admin: Any, clock: FakeClock
) -> None:
    doc = await new_document(session_factory)
    await set_deleted(session_factory, doc, clock.now() - timedelta(days=1))

    first = await restore(client, admin, doc)
    second = await restore(client, admin, doc)

    assert first.status_code == 200 and second.status_code == 200
    [audit] = await restore_audits(session_factory)
    assert audit.user_id == admin.user_id
    assert audit.ip is None
    assert audit.details == {"document_id": str(doc)}


async def test_m5_ac07_restore_needs_csrf_and_the_admin_role(
    client: httpx.AsyncClient, session_factory: Factory, admin: Any, reader: Any, clock: FakeClock
) -> None:
    doc = await new_document(session_factory)
    await set_deleted(session_factory, doc, clock.now() - timedelta(days=1))
    no_csrf = await client.post(
        f"/v1/admin/documents/{doc}/restore",
        cookies=admin.cookies,
        headers={"Origin": ORIGIN},
    )
    not_admin = await restore(client, reader, doc)
    listed = await deleted_list(client, reader)
    assert no_csrf.status_code == 403 and not_admin.status_code == 403
    assert listed.status_code == 403
    assert (await row(session_factory, doc)).deleted_at is not None


# --- the deleted list ------------------------------------------------------------------------


async def test_m5_ing20_the_deleted_list_shows_restorable_documents_newest_first(
    client: httpx.AsyncClient, session_factory: Factory, admin: Any, clock: FakeClock
) -> None:
    now = clock.now()
    older = await new_document(session_factory, title="Older", filename="older.pdf")
    newer = await new_document(session_factory, title="Newer", filename="newer.pdf")
    expired = await new_document(session_factory, title="Expired")
    await new_document(session_factory, title="Live")
    await set_deleted(session_factory, older, now - timedelta(days=6))
    await set_deleted(session_factory, newer, now - timedelta(hours=1))
    await set_deleted(session_factory, expired, now - GRACE)

    response = await deleted_list(client, admin)

    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [i["document_id"] for i in items] == [str(newer), str(older)]
    first = items[0]
    assert first["title"] == "Newer" and first["filename"] == "newer.pdf"
    assert first["owner_department"]["id"] == str(FIN)
    deleted_at = datetime.fromisoformat(first["deleted_at"].replace("Z", "+00:00"))
    purge_after = datetime.fromisoformat(first["purge_after"].replace("Z", "+00:00"))
    assert purge_after - deleted_at == GRACE

    limited = await deleted_list(client, admin, limit=1)
    assert [i["document_id"] for i in limited.json()["items"]] == [str(newer)]
    too_many = await deleted_list(client, admin, limit=101)
    assert too_many.status_code == 422


async def test_m5_ing20_a_restored_document_leaves_the_deleted_list(
    client: httpx.AsyncClient, session_factory: Factory, admin: Any, clock: FakeClock
) -> None:
    doc = await new_document(session_factory)
    await set_deleted(session_factory, doc, clock.now() - timedelta(days=2))
    assert len((await deleted_list(client, admin)).json()["items"]) == 1
    assert (await restore(client, admin, doc)).status_code == 200
    assert (await deleted_list(client, admin)).json()["items"] == []

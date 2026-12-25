"""M6-09: "Recently deleted" pages past 100 documents (M6-AC21; ADM-08, LIFE-06).

``GET /v1/admin/documents/deleted`` is a cursor page keyed on ``(deleted_at, id)``, in the format of
the Admin documents list: ``next_cursor`` and ``has_more``, no total count. Real ``create_app``,
real PostgreSQL, fake clock. Every test also runs on a one-connection pool
(``KS_TEST_POOL_SIZE=1``).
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
from knowserve_core.clock import FakeClock
from knowserve_core.object_store import FakeObjectStore
from knowserve_core.qstash import FakePublisher
from knowserve_core.ratelimit_pg import PostgresRateLimiter
from knowserve_core.settings import Settings
from knowserve_core.testing import make_document

pytestmark = [pytest.mark.m6, pytest.mark.admin, pytest.mark.api, pytest.mark.integration]

Factory = async_sessionmaker[AsyncSession]
GRACE = timedelta(days=7)
ORIGIN = "http://localhost:5173"
PATH = "/v1/admin/documents/deleted"


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(datetime.now(UTC))


@pytest_asyncio.fixture
async def app(engine: AsyncEngine, clock: FakeClock) -> FastAPI:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        api_allowed_origins=[ORIGIN],
    )
    return create_app(
        settings,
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


async def deleted_documents(factory: Factory, at: list[datetime]) -> list[uuid.UUID]:
    """One deleted document per timestamp, inserted in one transaction; returns their ids."""
    ids: list[uuid.UUID] = []
    async with factory() as s, s.begin():
        for when in at:
            doc = await make_document(s, title="Deleted", filename="deleted.pdf")
            await s.execute(
                text("UPDATE documents SET deleted_at = :at WHERE id = :id"),
                {"at": when, "id": doc.id},
            )
            ids.append(doc.id)
    return ids


def newest_first(ids: list[uuid.UUID], at: list[datetime]) -> list[str]:
    """The order the route promises: ``deleted_at`` descending, then id descending."""
    return [str(i) for _, i in sorted(zip(at, ids, strict=True), reverse=True)]


async def page(client: httpx.AsyncClient, session: Any, **params: Any) -> dict[str, Any]:
    response = await client.get(PATH, cookies=session.cookies, params=params)
    assert response.status_code == 200, response.text
    return response.json()


async def walk(client: httpx.AsyncClient, session: Any, limit: int) -> list[dict[str, Any]]:
    """Every page from the first until ``has_more`` is false."""
    pages = [await page(client, session, limit=limit)]
    while pages[-1]["has_more"]:
        assert pages[-1]["next_cursor"]
        pages.append(await page(client, session, limit=limit, cursor=pages[-1]["next_cursor"]))
        assert len(pages) < 50
    return pages


async def test_m6_ac21_adm08_the_empty_deleted_list_has_no_next_page(
    client: httpx.AsyncClient, admin: Any
) -> None:
    body = await page(client, admin, limit=100)
    assert body == {"items": [], "next_cursor": None, "has_more": False}


async def test_m6_ac21_adm08_exactly_100_deleted_documents_fit_one_page(
    client: httpx.AsyncClient, admin: Any, session_factory: Factory, clock: FakeClock
) -> None:
    at = [clock.now() - timedelta(minutes=i + 1) for i in range(100)]
    ids = await deleted_documents(session_factory, at)

    body = await page(client, admin, limit=100)

    assert [item["document_id"] for item in body["items"]] == newest_first(ids, at)
    assert body["has_more"] is False and body["next_cursor"] is None


async def test_m6_ac21_adm08_the_101st_deleted_document_is_on_the_second_page(
    client: httpx.AsyncClient, admin: Any, session_factory: Factory, clock: FakeClock
) -> None:
    at = [clock.now() - timedelta(minutes=i + 1) for i in range(101)]
    ids = await deleted_documents(session_factory, at)

    first = await page(client, admin, limit=100)
    assert len(first["items"]) == 100
    assert first["has_more"] is True and first["next_cursor"]
    second = await page(client, admin, limit=100, cursor=first["next_cursor"])

    assert len(second["items"]) == 1
    assert second["has_more"] is False and second["next_cursor"] is None
    listed = [item["document_id"] for item in first["items"] + second["items"]]
    assert listed == newest_first(ids, at)
    # The oldest deletion is the one left over.
    assert second["items"][0]["document_id"] == str(ids[-1])


async def test_m6_ac21_adm08_equal_deletion_times_are_paged_by_id_without_gaps_or_repeats(
    client: httpx.AsyncClient, admin: Any, session_factory: Factory, clock: FakeClock
) -> None:
    same = clock.now() - timedelta(hours=1)
    at = [same] * 5 + [same - timedelta(seconds=1)] * 2
    ids = await deleted_documents(session_factory, at)

    pages = await walk(client, admin, limit=2)

    listed = [item["document_id"] for p in pages for item in p["items"]]
    assert listed == newest_first(ids, at)
    assert len(pages) == 4


async def test_m6_ac21_life06_pages_never_include_documents_past_the_grace_period(
    client: httpx.AsyncClient, admin: Any, session_factory: Factory, clock: FakeClock
) -> None:
    now = clock.now()
    at = [now - timedelta(days=1), now - timedelta(days=2), now - GRACE, now - GRACE - timedelta(1)]
    ids = await deleted_documents(session_factory, at)

    pages = await walk(client, admin, limit=1)

    assert [item["document_id"] for p in pages for item in p["items"]] == [
        str(ids[0]),
        str(ids[1]),
    ]


@pytest.mark.parametrize("cursor", ["not-a-cursor", "W10", "x" * 513])
async def test_m6_ac21_adm08_a_malformed_cursor_is_422(
    client: httpx.AsyncClient, admin: Any, cursor: str
) -> None:
    response = await client.get(PATH, cookies=admin.cookies, params={"cursor": cursor})
    assert response.status_code == 422

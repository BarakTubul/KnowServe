"""M6-01 tests: the chat mode on the Admin AI Chat routes and on the chat status (M6-AC01, M6-AC02,
M6-AC12 contract part). The authorization matrix of ``/v1/admin/ai-chat`` is unchanged and stays in
``test_m4_contract.py`` and ``test_m3_admin_contract.py``."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from knowserve_api.app import create_app
from knowserve_core.clock import FakeClock
from knowserve_core.models import AuditEvent
from knowserve_core.object_store import FakeObjectStore
from knowserve_core.ratelimit_pg import PostgresRateLimiter
from knowserve_core.settings import Settings

pytestmark = [pytest.mark.m6, pytest.mark.chat, pytest.mark.api, pytest.mark.integration]


def _app(engine: AsyncEngine, clock: FakeClock) -> FastAPI:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        api_allowed_origins=["http://localhost:5173"],
    )
    return create_app(
        settings,
        engine=engine,
        rate_limiter=PostgresRateLimiter(clock),
        clock=clock,
        object_store=FakeObjectStore(),
    )


@pytest_asyncio.fixture
async def client(engine: AsyncEngine, clock: FakeClock) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=_app(engine, clock))
    async with httpx.AsyncClient(transport=transport, base_url="https://api.test") as c:
        yield c


async def _put(client: httpx.AsyncClient, session: Any, body: dict[str, Any]) -> httpx.Response:
    return await client.put(
        "/v1/admin/ai-chat", json=body, headers=session.headers, cookies=session.cookies
    )


async def _status(client: httpx.AsyncClient, session: Any) -> dict[str, Any]:
    response = await client.get("/v1/chat/status", cookies=session.cookies)
    assert response.status_code == 200, response.text
    return response.json()


async def _mode_audit(factory: async_sessionmaker[AsyncSession]) -> list[AuditEvent]:
    async with factory() as session:
        rows = await session.execute(
            select(AuditEvent)
            .where(AuditEvent.event == "admin.ai_chat_mode.set")
            .order_by(AuditEvent.occurred_at, AuditEvent.id)
        )
        return list(rows.scalars())


async def test_m6_ac01_get_shows_the_seeded_pipeline_mode(
    client: httpx.AsyncClient, make_user: Any, make_session: Any
) -> None:
    admin = await make_session(await make_user("admin"))
    response = await client.get("/v1/admin/ai-chat", headers=admin.headers, cookies=admin.cookies)
    assert response.status_code == 200
    assert response.json()["mode"] == "pipeline"


async def test_m6_ac01_put_mode_only_sets_and_audits_the_mode_and_leaves_the_state(
    client: httpx.AsyncClient,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    user = await make_user("admin")
    admin = await make_session(user)
    response = await _put(client, admin, {"mode": "conversational_admins"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "conversational_admins"
    assert body["mode_updated_at"] is not None
    assert body["state"] == "disabled"  # untouched
    again = await _put(client, admin, {"mode": "conversational_admins"})
    assert again.status_code == 200
    rows = await _mode_audit(session_factory)
    assert [r.details["result"] for r in rows] == ["changed", "unchanged"]
    assert rows[0].details["old_mode"] == "pipeline"
    assert rows[0].details["new_mode"] == "conversational_admins"
    assert rows[0].user_id == user.id
    assert "ip" not in rows[0].details


async def test_m6_ac01_put_state_and_mode_together(
    client: httpx.AsyncClient, make_user: Any, make_session: Any
) -> None:
    admin = await make_session(await make_user("admin"))
    response = await _put(client, admin, {"state": "admin_only", "mode": "conversational_all"})
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "admin_only"
    assert response.json()["mode"] == "conversational_all"


@pytest.mark.parametrize(
    "body",
    [{}, {"mode": "agent"}, {"mode": None, "state": None}, {"mode": "pipeline", "extra": 1}],
)
async def test_m6_ac01_put_needs_a_valid_state_or_mode(
    client: httpx.AsyncClient, make_user: Any, make_session: Any, body: dict[str, Any]
) -> None:
    admin = await make_session(await make_user("admin"))
    assert (await _put(client, admin, body)).status_code == 422


async def test_m6_ac01_only_an_admin_changes_the_mode(
    client: httpx.AsyncClient, make_user: Any, make_session: Any
) -> None:
    registered = await make_session(await make_user("registered"))
    response = await _put(client, registered, {"mode": "conversational_all"})
    assert response.status_code == 403


async def test_m6_ac02_status_reports_each_callers_effective_mode(
    client: httpx.AsyncClient, make_user: Any, make_session: Any
) -> None:
    admin = await make_session(await make_user("admin"))
    registered = await make_session(await make_user("registered"))
    assert (await _status(client, admin))["mode"] == "pipeline"
    assert (await _put(client, admin, {"mode": "conversational_admins"})).status_code == 200
    admin_status = await _status(client, admin)
    registered_status = await _status(client, registered)
    assert admin_status["mode"] == "conversational"
    assert registered_status["mode"] == "pipeline"
    # M6-04 fills the allowance fields for conversational users only (OPEN-36 point 1).
    assert admin_status["allowance_percent_left"] == 100
    assert admin_status["messages_left"] == 200
    assert registered_status["allowance_percent_left"] is None
    assert registered_status["messages_left"] is None
    assert (await _put(client, admin, {"mode": "conversational_all"})).status_code == 200
    assert (await _status(client, registered))["mode"] == "conversational"

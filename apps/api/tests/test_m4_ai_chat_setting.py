"""M4-04c tests: the Admin AI Chat setting routes (ADM-19, M4-AC27).

Authorization (401, 403, CSRF, Origin) is in test_m4_contract.py and test_m3_admin_contract.py.
This file tests the behavior: the stored state, idempotence, the audit row and the override flag.
"""

from __future__ import annotations

import asyncio
import uuid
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

pytestmark = [pytest.mark.m4, pytest.mark.chat, pytest.mark.api, pytest.mark.integration]


def _app(engine: AsyncEngine, clock: FakeClock, **overrides: Any) -> FastAPI:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        api_allowed_origins=["http://localhost:5173"],
        **overrides,
    )
    return create_app(
        settings,
        engine=engine,
        rate_limiter=PostgresRateLimiter(clock),
        clock=clock,
        object_store=FakeObjectStore(),
    )


async def _client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://api.test")


@pytest_asyncio.fixture
async def client(engine: AsyncEngine, clock: FakeClock) -> AsyncIterator[httpx.AsyncClient]:
    async with await _client(_app(engine, clock)) as c:
        yield c


async def _admin(make_user: Any, make_session: Any) -> Any:
    user = await make_user("admin")
    return user, await make_session(user)


async def _put(client: httpx.AsyncClient, session: Any, state: str) -> httpx.Response:
    return await client.put(
        "/v1/admin/ai-chat", json={"state": state}, headers=session.headers, cookies=session.cookies
    )


async def _get(client: httpx.AsyncClient, session: Any) -> httpx.Response:
    return await client.get("/v1/admin/ai-chat", headers=session.headers, cookies=session.cookies)


async def _audit(factory: async_sessionmaker[AsyncSession]) -> list[AuditEvent]:
    async with factory() as session:
        rows = await session.execute(
            select(AuditEvent)
            .where(AuditEvent.event == "admin.ai_chat.set")
            .order_by(AuditEvent.occurred_at, AuditEvent.id)
        )
        return list(rows.scalars())


async def test_m4_adm19_get_starts_disabled_with_no_override(
    client: httpx.AsyncClient, make_user: Any, make_session: Any
) -> None:
    _, session = await _admin(make_user, make_session)
    response = await _get(client, session)
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "disabled"
    assert body["emergency_override_active"] is False


@pytest.mark.parametrize("state", ["admin_only", "enabled", "disabled"])
async def test_m4_adm19_put_stores_the_state_and_get_returns_it(
    client: httpx.AsyncClient, make_user: Any, make_session: Any, state: str
) -> None:
    _, session = await _admin(make_user, make_session)
    put = await _put(client, session, state)
    assert put.status_code == 200
    assert put.json()["state"] == state
    assert put.json()["updated_at"] is not None
    assert (await _get(client, session)).json()["state"] == state


async def test_m4_ac27_put_writes_one_audit_row_with_only_the_allowed_fields(
    client: httpx.AsyncClient,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    user, session = await _admin(make_user, make_session)
    await _put(client, session, "admin_only")
    rows = await _audit(session_factory)
    assert len(rows) == 1
    assert rows[0].user_id == user.id
    assert rows[0].details == {
        "old_state": "disabled",
        "new_state": "admin_only",
        "result": "changed",
    }
    assert rows[0].ip is None


async def test_m4_ac27_a_repeated_put_changes_nothing_and_is_audited_as_unchanged(
    client: httpx.AsyncClient,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _, session = await _admin(make_user, make_session)
    first = await _put(client, session, "enabled")
    second = await _put(client, session, "enabled")
    assert second.status_code == 200
    assert second.json() == first.json()  # updated_at did not move
    rows = await _audit(session_factory)
    assert [r.details["result"] for r in rows] == ["changed", "unchanged"]
    assert rows[1].details["old_state"] == rows[1].details["new_state"] == "enabled"


async def test_m4_ac27_the_override_flag_is_reported_and_does_not_change_the_state(
    engine: AsyncEngine, clock: FakeClock, make_user: Any, make_session: Any
) -> None:
    _, session = await _admin(make_user, make_session)
    async with await _client(_app(engine, clock, ai_kill_switch=True)) as client:
        await _put(client, session, "enabled")
        body = (await _get(client, session)).json()
    assert body["emergency_override_active"] is True
    assert body["state"] == "enabled"  # the stored state is unchanged by the override


async def test_m4_ac27_rejected_and_refused_requests_leave_state_and_audit_untouched(
    client: httpx.AsyncClient,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _, admin = await _admin(make_user, make_session)
    registered = await make_session(await make_user("registered"))
    bad = await client.put(
        "/v1/admin/ai-chat",
        json={"state": "on"},
        headers=admin.headers,
        cookies=admin.cookies,
    )
    assert bad.status_code == 422
    refused = await _put(client, registered, "enabled")
    assert refused.status_code == 403
    assert (await _get(client, admin)).json()["state"] == "disabled"
    assert await _audit(session_factory) == []


async def test_m4_ac27_concurrent_changes_serialize_and_each_audit_row_sees_the_true_old_state(
    client: httpx.AsyncClient,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _, session = await _admin(make_user, make_session)
    responses = await asyncio.gather(
        _put(client, session, "admin_only"), _put(client, session, "enabled")
    )
    assert [r.status_code for r in responses] == [200, 200]
    rows = await _audit(session_factory)
    assert len(rows) == 2
    # One change started from disabled; the other started from where the first ended.
    pairs = {(r.details["old_state"], r.details["new_state"]) for r in rows}
    final = (await _get(client, session)).json()["state"]
    first = next(p for p in pairs if p[0] == "disabled")
    second = next(p for p in pairs if p != first)
    assert second[0] == first[1]
    assert second[1] == final
    assert uuid.UUID(str(rows[0].id))

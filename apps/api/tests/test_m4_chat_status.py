"""M4-04b tests: ``GET /v1/chat/status`` (CHAT-17, M4-AC14, M4-AC26).

Reads only. The reason follows the stream route's order: override and state, then the global
quota, the user's quota and the dollar budget.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from knowserve_api.app import create_app
from knowserve_core.ai_budget import PostgresAiBudget, worst_case_micro_usd
from knowserve_core.ai_settings import write_ai_chat_state
from knowserve_core.clock import FakeClock
from knowserve_core.models import AiUsageDaily, UsageCounter
from knowserve_core.object_store import FakeObjectStore
from knowserve_core.quotas_pg import PostgresQuotaService
from knowserve_core.ratelimit_pg import PostgresRateLimiter
from knowserve_core.settings import Settings
from knowserve_core.testing import DEPARTMENT_IDS

pytestmark = [pytest.mark.m4, pytest.mark.chat, pytest.mark.api, pytest.mark.integration]

FIN = uuid.UUID(DEPARTMENT_IDS["finance"])


def _settings(**overrides: Any) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        api_allowed_origins=["http://localhost:5173"],
        **overrides,
    )


def _app(engine: AsyncEngine, clock: FakeClock, settings: Settings) -> FastAPI:
    return create_app(
        settings,
        engine=engine,
        rate_limiter=PostgresRateLimiter(clock),
        clock=clock,
        object_store=FakeObjectStore(),
    )


@pytest_asyncio.fixture
async def make_client(engine: AsyncEngine, clock: FakeClock):  # type: ignore[no-untyped-def]
    opened: list[httpx.AsyncClient] = []

    def _make(**overrides: Any) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=_app(engine, clock, _settings(**overrides))),
            base_url="https://api.test",
        )
        opened.append(client)
        return client

    yield _make
    for client in opened:
        await client.aclose()


async def _state(factory: async_sessionmaker[AsyncSession], state: str) -> None:
    async with factory() as session, session.begin():
        await write_ai_chat_state(session, state, updated_by=None)  # type: ignore[arg-type]


async def _status(client: httpx.AsyncClient, session: Any) -> dict[str, Any]:
    response = await client.get("/v1/chat/status", cookies=session.cookies)
    assert response.status_code == 200, response.text
    return response.json()


async def test_m4_chat17_the_default_state_reports_ai_disabled_for_everyone(
    make_client: Any, make_user: Any, make_session: Any
) -> None:
    client = make_client()
    for kind in ("admin", "registered", "demo"):
        body = await _status(client, await make_session(await make_user(kind), department_id=FIN))
        assert (body["available"], body["reason"]) == (False, "ai_disabled")


async def test_m4_ac26_admin_only_gives_the_admin_ok_and_everyone_else_admin_only(
    make_client: Any,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await _state(session_factory, "admin_only")
    client = make_client()
    admin = await _status(client, await make_session(await make_user("admin")))
    registered = await _status(client, await make_session(await make_user("registered")))
    demo = await _status(client, await make_session(await make_user("demo")))
    assert (admin["available"], admin["reason"]) == (True, "ok")
    assert (registered["available"], registered["reason"]) == (False, "admin_only")
    assert (demo["available"], demo["reason"]) == (False, "admin_only")


async def test_m4_ac29_the_override_outranks_an_enabled_state(
    make_client: Any,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await _state(session_factory, "enabled")
    client = make_client(ai_kill_switch=True)
    body = await _status(client, await make_session(await make_user("admin")))
    assert (body["available"], body["reason"]) == (False, "emergency_override")


async def test_m4_chat17_enabled_reports_the_callers_own_limit_and_remaining_count(
    make_client: Any,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
) -> None:
    await _state(session_factory, "enabled")
    registered = await make_user("registered")
    demo = await make_user("demo")
    client = make_client()
    quotas = PostgresQuotaService(_settings(), clock)
    async with session_factory() as session:
        for _ in range(3):
            await quotas.consume_ai_question(session, user_id=registered.id, kind="registered")
    body = await _status(client, await make_session(registered))
    assert (body["available"], body["reason"], body["remaining_today"], body["limit"]) == (
        True,
        "ok",
        97,
        100,
    )
    demo_body = await _status(client, await make_session(demo))
    assert (demo_body["remaining_today"], demo_body["limit"]) == (20, 20)


async def test_m4_chat17_status_consumes_nothing(
    engine: AsyncEngine,
    make_client: Any,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await _state(session_factory, "enabled")
    client = make_client()
    session = await make_session(await make_user("registered"))
    for _ in range(3):
        await _status(client, session)
    async with engine.connect() as conn:
        assert (await conn.execute(select(AiUsageDaily))).all() == []
        assert (await conn.execute(select(UsageCounter))).all() == []


async def test_m4_ac13_user_quota_global_quota_and_budget_each_report_their_reason(
    make_client: Any,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
) -> None:
    await _state(session_factory, "enabled")
    user = await make_user("registered")
    other = await make_user("registered")
    handle = await make_session(user)

    # The user's quota.
    settings = _settings(quota_registered_daily=1)
    client = make_client(quota_registered_daily=1)
    async with session_factory() as session:
        await PostgresQuotaService(settings, clock).consume_ai_question(
            session, user_id=user.id, kind="registered"
        )
    body = await _status(client, handle)
    assert (body["available"], body["reason"], body["remaining_today"]) == (False, "user_quota", 0)

    # The global quota reaches another user who has questions left.
    other_handle = await make_session(other)
    body = await _status(client, other_handle)
    assert body["reason"] == "ok"
    tight = make_client(ai_global_daily_quota=1)
    body = await _status(tight, other_handle)
    assert (body["available"], body["reason"]) == (False, "global_quota")

    # The dollar budget: room for one worst-case call, then none.
    small = _settings(ai_daily_budget_usd=0.0008)
    budget_client = make_client(ai_daily_budget_usd=0.0008)
    async with session_factory() as session:
        decision = await PostgresAiBudget(small, clock).reserve_budget(
            session, worst_case_micro_usd=worst_case_micro_usd(small)
        )
        assert decision.allowed
    body = await _status(budget_client, other_handle)
    assert (body["available"], body["reason"]) == (False, "budget")


async def test_m4_chat17_status_needs_a_session_and_no_department(
    make_client: Any, make_user: Any, make_session: Any
) -> None:
    client = make_client()
    assert (await client.get("/v1/chat/status")).status_code == 401
    body = await _status(client, await make_session(await make_user("registered")))
    assert body["reason"] == "ai_disabled"  # no 409 without an active department

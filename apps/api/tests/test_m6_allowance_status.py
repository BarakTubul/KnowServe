"""M6-04 tests: ``GET /v1/chat/status`` with the daily cost allowance (M6-AC11, M6-AC12 API part,
AUTH-36 revised, OPEN-36 point 1).

Conversational users get ``allowance_percent_left`` and ``messages_left`` and the conversational
reasons; pipeline users keep the question counts with both fields ``null``. Every route test also
runs in the one-connection mode (``KS_TEST_POOL_SIZE=1``).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from knowserve_api.app import create_app
from knowserve_core.ai_budget import PostgresAiBudget
from knowserve_core.ai_settings import write_ai_chat_mode, write_ai_chat_state
from knowserve_core.allowance import PostgresCostAllowanceService
from knowserve_core.clock import FakeClock
from knowserve_core.models import AiUsageDaily, UsageCounter
from knowserve_core.object_store import FakeObjectStore
from knowserve_core.quotas_pg import PostgresQuotaService
from knowserve_core.ratelimit_pg import PostgresRateLimiter
from knowserve_core.settings import Settings

pytestmark = [pytest.mark.m6, pytest.mark.chat, pytest.mark.api, pytest.mark.integration]

WORST = 2150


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


async def _setup(
    factory: async_sessionmaker[AsyncSession], *, state: str = "enabled", mode: str
) -> None:
    async with factory() as session, session.begin():
        await write_ai_chat_state(session, state, updated_by=None)  # type: ignore[arg-type]
        await write_ai_chat_mode(session, mode, updated_by=None)  # type: ignore[arg-type]


async def _status(client: httpx.AsyncClient, session: Any) -> dict[str, Any]:
    response = await client.get("/v1/chat/status", cookies=session.cookies)
    assert response.status_code == 200, response.text
    return response.json()


async def _reserve(
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    clock: FakeClock,
    user_id: Any,
    kind: Any,
    times: int,
    *,
    settle_to: int | None = None,
) -> None:
    service = PostgresCostAllowanceService(settings, clock)
    async with factory() as session:
        for _ in range(times):
            decision = await service.reserve_call(
                session, user_id=user_id, kind=kind, worst_case_micro_usd=WORST
            )
            assert decision.allowed
            if settle_to is not None:
                await service.settle_call(
                    session, user_id=user_id, reserved_micro_usd=WORST, actual_micro_usd=settle_to
                )


@pytest.mark.parametrize("kind", ["demo", "registered", "admin"])
async def test_m6_ac12_conversational_status_reports_a_full_allowance_for_each_role(
    make_client: Any,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
    kind: str,
) -> None:
    await _setup(session_factory, mode="conversational_all")
    body = await _status(make_client(), await make_session(await make_user(kind)))
    assert body["mode"] == "conversational"
    assert (body["available"], body["reason"]) == (True, "ok")
    assert (body["allowance_percent_left"], body["messages_left"]) == (100, 200)


async def test_m6_ac12_percent_left_follows_each_roles_own_allowance(
    make_client: Any,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
) -> None:
    await _setup(session_factory, mode="conversational_all")
    settings = _settings()
    client = make_client()
    expected = {"demo": 57, "registered": 91, "admin": 95}  # 4,300 of 10,000 / 50,000 / 100,000
    for kind, percent in expected.items():
        user = await make_user(kind)
        await _reserve(session_factory, settings, clock, user.id, kind, 2)
        body = await _status(client, await make_session(user))
        assert body["allowance_percent_left"] == percent, kind


async def test_m6_ac12_status_shows_messages_left_and_settled_cost(
    make_client: Any,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
) -> None:
    await _setup(session_factory, mode="conversational_all")
    settings = _settings()
    user = await make_user("registered")
    service = PostgresCostAllowanceService(settings, clock)
    async with session_factory() as session:
        for _ in range(3):
            assert (
                await service.admit_message(session, user_id=user.id, kind="registered")
            ).allowed
    await _reserve(session_factory, settings, clock, user.id, "registered", 3, settle_to=600)
    body = await _status(make_client(), await make_session(user))
    # 1,800 of 50,000 spent: 96.4% left, shown rounded down.
    assert (body["allowance_percent_left"], body["messages_left"]) == (96, 197)
    # The pipeline question counts are still reported and untouched.
    assert (body["remaining_today"], body["limit"]) == (100, 100)


async def test_m6_ac11_conversational_status_reports_message_cap_then_user_allowance(
    make_client: Any,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
) -> None:
    await _setup(session_factory, mode="conversational_all")
    overrides = {"chat_daily_message_cap": 1, "allowance_demo_daily_usd": 0.0029}
    settings = _settings(**overrides)
    client = make_client(**overrides)
    user = await make_user("demo")
    handle = await make_session(user)

    # One worst case taken, 750 left: less than another worst case, so already user_allowance.
    await _reserve(session_factory, settings, clock, user.id, "demo", 1)
    body = await _status(client, handle)
    assert (body["available"], body["reason"]) == (False, "user_allowance")
    assert body["allowance_percent_left"] == 25  # 750 of 2,900

    # The message cap is checked first, as admit_message runs before reserve_call.
    async with session_factory() as session:
        await PostgresCostAllowanceService(settings, clock).admit_message(
            session, user_id=user.id, kind="demo"
        )
    body = await _status(client, handle)
    assert (body["available"], body["reason"], body["messages_left"]) == (False, "message_cap", 0)


async def test_m6_ac11_conversational_status_reports_the_shared_ceiling_as_budget(
    make_client: Any,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
) -> None:
    await _setup(session_factory, mode="conversational_all")
    overrides = {"ai_daily_budget_usd": 0.0029}
    settings = _settings(**overrides)
    # A pipeline reservation of 800 leaves 2,100 of the shared 2,900: no room for 2,150.
    async with session_factory() as session:
        assert (
            await PostgresAiBudget(settings, clock).reserve_budget(
                session, worst_case_micro_usd=800
            )
        ).allowed
    body = await _status(make_client(**overrides), await make_session(await make_user("admin")))
    assert (body["available"], body["reason"]) == (False, "budget")
    assert body["allowance_percent_left"] == 100


async def test_m6_auth36_question_quotas_do_not_apply_to_conversational_users(
    make_client: Any,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
) -> None:
    await _setup(session_factory, mode="conversational_all")
    overrides = {"quota_registered_daily": 1, "ai_global_daily_quota": 1}
    user = await make_user("registered")
    async with session_factory() as session:
        assert (
            await PostgresQuotaService(_settings(**overrides), clock).consume_ai_question(
                session, user_id=user.id, kind="registered"
            )
        ).allowed
    body = await _status(make_client(**overrides), await make_session(user))
    assert (body["available"], body["reason"]) == (True, "ok")
    assert (body["remaining_today"], body["limit"]) == (0, 1)


async def test_m6_auth36_pipeline_users_keep_question_counts_and_null_allowance_fields(
    make_client: Any,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
) -> None:
    await _setup(session_factory, mode="conversational_admins")
    overrides = {"quota_registered_daily": 1, "allowance_registered_daily_usd": 0.0}
    client = make_client(**overrides)
    admin = await _status(client, await make_session(await make_user("admin")))
    assert admin["mode"] == "conversational"
    assert admin["allowance_percent_left"] == 100

    registered = await make_user("registered")
    handle = await make_session(registered)
    body = await _status(client, handle)
    # A zero allowance does not matter on the pipeline.
    assert (body["mode"], body["available"], body["reason"]) == ("pipeline", True, "ok")
    assert (body["allowance_percent_left"], body["messages_left"]) == (None, None)
    async with session_factory() as session:
        await PostgresQuotaService(_settings(**overrides), clock).consume_ai_question(
            session, user_id=registered.id, kind="registered"
        )
    body = await _status(client, handle)
    assert (body["available"], body["reason"], body["remaining_today"]) == (False, "user_quota", 0)
    assert body["allowance_percent_left"] is None


async def test_m6_ac12_the_gate_outranks_the_allowance_and_keeps_the_fields(
    make_client: Any,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await _setup(session_factory, mode="conversational_all")
    handle = await make_session(await make_user("admin"))
    body = await _status(make_client(ai_kill_switch=True), handle)
    assert (body["available"], body["reason"]) == (False, "emergency_override")
    assert (body["allowance_percent_left"], body["messages_left"]) == (100, 200)
    await _setup(session_factory, state="disabled", mode="conversational_all")
    body = await _status(make_client(), handle)
    assert (body["available"], body["reason"]) == (False, "ai_disabled")


async def test_m6_ac12_a_new_utc_day_shows_a_full_allowance_again(
    make_client: Any,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
) -> None:
    await _setup(session_factory, mode="conversational_all")
    settings = _settings()
    user = await make_user("demo")
    await _reserve(session_factory, settings, clock, user.id, "demo", 4)
    client = make_client()
    handle = await make_session(user, ttl=timedelta(days=3))
    body = await _status(client, handle)
    assert (body["reason"], body["allowance_percent_left"]) == ("user_allowance", 14)  # 1,400 left
    clock.advance(days=1)
    body = await _status(client, handle)
    assert (body["reason"], body["allowance_percent_left"]) == ("ok", 100)


async def test_m6_ac12_conversational_status_consumes_nothing(
    engine: AsyncEngine,
    make_client: Any,
    make_user: Any,
    make_session: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await _setup(session_factory, mode="conversational_all")
    client = make_client()
    handle = await make_session(await make_user("registered"))
    for _ in range(3):
        await _status(client, handle)
    async with engine.connect() as conn:
        assert (await conn.execute(select(AiUsageDaily))).all() == []
        assert (await conn.execute(select(UsageCounter))).all() == []

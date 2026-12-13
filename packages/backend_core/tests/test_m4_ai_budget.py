"""M4-04b tests: the dollar budget, refunds and usage events (COST-03, M4-AC13, M4-AC17).

Real PostgreSQL. The concurrency test fires more reservations than the ceiling allows at the same
instant and checks that reserved plus spent never passes it.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from knowserve_core.ai_budget import (
    PostgresAiBudget,
    ceiling_micro_usd,
    estimate_cost_micro_usd,
    worst_case_micro_usd,
)
from knowserve_core.chat_interfaces import UsageEventRecord
from knowserve_core.clock import FakeClock
from knowserve_core.models import AiUsageDaily, AiUsageEvent, UsageCounter, User
from knowserve_core.quotas_pg import PostgresQuotaService
from knowserve_core.settings import Settings

pytestmark = [pytest.mark.m4, pytest.mark.chat, pytest.mark.integration]

MakeUser = Callable[..., Awaitable[User]]


def _settings(**overrides: Any) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        **overrides,
    )


async def _daily(engine: AsyncEngine) -> tuple[int, int]:
    async with engine.connect() as conn:
        row = (
            await conn.execute(select(AiUsageDaily.used, AiUsageDaily.cost_micro_usd))
        ).one_or_none()
    return (row[0], row[1]) if row else (0, 0)


def test_m4_cost_the_default_prices_give_the_documented_amounts() -> None:
    settings = _settings()
    assert worst_case_micro_usd(settings) == 800  # 4,500 in at 0.10 and 700 out at 0.50
    assert estimate_cost_micro_usd(settings, tokens_in=3600, tokens_out=350) == 535
    assert ceiling_micro_usd(settings) == 200_000  # 0.20 USD


def test_m4_cost_the_estimate_follows_the_price_keys() -> None:
    settings = _settings(chat_price_input_usd_per_mtok=1.0, chat_price_output_usd_per_mtok=2.0)
    assert estimate_cost_micro_usd(settings, tokens_in=1000, tokens_out=100) == 1200


async def test_m4_ac13_reserve_adds_the_worst_case_and_reconcile_swaps_it_for_the_actual(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession], clock: FakeClock
) -> None:
    budget = PostgresAiBudget(_settings(), clock)
    async with session_factory() as session:
        decision = await budget.reserve_budget(session, worst_case_micro_usd=800)
        assert (decision.allowed, decision.reserved_micro_usd) == (True, 800)
        assert (await _daily(engine))[1] == 800
        await budget.reconcile_budget(session, reserved_micro_usd=800, actual_micro_usd=535)
    assert (await _daily(engine))[1] == 535


async def test_m4_ac13_a_reservation_over_the_ceiling_is_refused_and_changes_nothing(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession], clock: FakeClock
) -> None:
    budget = PostgresAiBudget(_settings(ai_daily_budget_usd=0.002), clock)  # 2,000 micro-dollars
    async with session_factory() as session:
        assert (await budget.reserve_budget(session, worst_case_micro_usd=800)).allowed
        assert (await budget.reserve_budget(session, worst_case_micro_usd=800)).allowed
        refused = await budget.reserve_budget(session, worst_case_micro_usd=800)
    assert (refused.allowed, refused.reason, refused.reserved_micro_usd) == (False, "budget", 0)
    assert (await _daily(engine))[1] == 1600


async def test_m4_ac13_a_reservation_that_fits_exactly_is_allowed(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession], clock: FakeClock
) -> None:
    budget = PostgresAiBudget(_settings(ai_daily_budget_usd=0.0016), clock)
    async with session_factory() as session:
        assert (await budget.reserve_budget(session, worst_case_micro_usd=800)).allowed
        assert (await budget.reserve_budget(session, worst_case_micro_usd=800)).allowed
        assert not (await budget.reserve_budget(session, worst_case_micro_usd=1)).allowed


@pytest.mark.parametrize("round_number", range(3))
async def test_m4_ac13_parallel_reservations_never_pass_the_ceiling(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    round_number: int,
) -> None:
    budget = PostgresAiBudget(_settings(ai_daily_budget_usd=0.004), clock)  # room for 5 of 800

    async def reserve() -> bool:
        async with session_factory() as session:
            return (await budget.reserve_budget(session, worst_case_micro_usd=800)).allowed

    results = await asyncio.gather(*(reserve() for _ in range(20)))
    assert sum(results) == 5
    assert (await _daily(engine))[1] == 4000


async def test_m4_ac13_the_last_unit_goes_to_exactly_one_of_two_simultaneous_requests(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession], clock: FakeClock
) -> None:
    budget = PostgresAiBudget(_settings(ai_daily_budget_usd=0.0008), clock)

    async def reserve() -> bool:
        async with session_factory() as session:
            return (await budget.reserve_budget(session, worst_case_micro_usd=800)).allowed

    assert sorted(await asyncio.gather(reserve(), reserve())) == [False, True]


async def test_m4_ac13_a_refund_gives_back_the_question_and_the_reservation(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    settings = _settings()
    user = await make_user("registered")
    quotas, budget = PostgresQuotaService(settings, clock), PostgresAiBudget(settings, clock)
    async with session_factory() as session:
        assert (
            await quotas.consume_ai_question(session, user_id=user.id, kind="registered")
        ).allowed
        assert (await budget.reserve_budget(session, worst_case_micro_usd=800)).allowed
        assert await _daily(engine) == (1, 800)
        await budget.refund_ai_question(session, user_id=user.id, reserved_micro_usd=800)
    assert await _daily(engine) == (0, 0)
    async with engine.connect() as conn:
        count = (await conn.execute(select(UsageCounter.count))).scalar_one()
    assert count == 0


async def test_m4_ac13_a_refund_never_goes_below_zero(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    settings = _settings()
    user = await make_user("registered")
    budget = PostgresAiBudget(settings, clock)
    async with session_factory() as session:
        await budget.reserve_budget(session, worst_case_micro_usd=100)
        await budget.refund_ai_question(session, user_id=user.id, reserved_micro_usd=800)
        await budget.refund_ai_question(session, user_id=user.id, reserved_micro_usd=800)
    assert await _daily(engine) == (0, 0)


async def test_m4_ac13_a_refund_frees_room_for_the_next_reservation(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    user = await make_user("registered")
    budget = PostgresAiBudget(_settings(ai_daily_budget_usd=0.0008), clock)
    async with session_factory() as session:
        assert (await budget.reserve_budget(session, worst_case_micro_usd=800)).allowed
        assert not (await budget.reserve_budget(session, worst_case_micro_usd=800)).allowed
        await budget.refund_ai_question(session, user_id=user.id, reserved_micro_usd=800)
        assert (await budget.reserve_budget(session, worst_case_micro_usd=800)).allowed


async def test_m4_ac13_the_budget_resets_on_the_next_utc_day(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession], clock: FakeClock
) -> None:
    budget = PostgresAiBudget(_settings(ai_daily_budget_usd=0.0008), clock)
    async with session_factory() as session:
        assert (await budget.reserve_budget(session, worst_case_micro_usd=800)).allowed
        assert not (await budget.reserve_budget(session, worst_case_micro_usd=800)).allowed
        clock.advance(days=1)
        assert (await budget.reserve_budget(session, worst_case_micro_usd=800)).allowed


async def test_m4_ac17_a_usage_event_stores_numbers_only_and_survives_the_user(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    user = await make_user("demo")
    budget = PostgresAiBudget(_settings(), clock)
    record = UsageEventRecord(
        user_id=user.id,
        identity_kind="demo",
        department_id=None,
        message_id=uuid.uuid4(),
        model="openai/gpt-6-luna",
        tokens_in=3600,
        tokens_out=350,
        reasoning_tokens=0,
        cost_micro_usd=535,
        outcome="done",
        latency_ms=4200,
        first_token_ms=900,
    )
    async with session_factory() as session:
        await budget.record_usage(session, record)
    async with engine.connect() as conn:
        columns = (
            await conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'ai_usage_events'"
                )
            )
        ).scalars()
        assert not {c for c in columns if "text" in c or "content" in c or "prompt" in c}
        row = (
            await conn.execute(
                select(
                    AiUsageEvent.user_id,
                    AiUsageEvent.tokens_in,
                    AiUsageEvent.tokens_out,
                    AiUsageEvent.cost_micro_usd,
                    AiUsageEvent.outcome,
                )
            )
        ).one()
        assert (row.tokens_in, row.tokens_out, row.cost_micro_usd, row.outcome) == (
            3600,
            350,
            535,
            "done",
        )
        await conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": user.id})
        await conn.commit()
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                select(
                    AiUsageEvent.user_id,
                    AiUsageEvent.tokens_in,
                    AiUsageEvent.tokens_out,
                    AiUsageEvent.cost_micro_usd,
                    AiUsageEvent.outcome,
                )
            )
        ).one()
    assert row.user_id is None and row.cost_micro_usd == 535

"""M6-04 tests: the daily cost allowance and the message cap (AUTH-36 revised, M6-AC09, M6-AC11).

Real PostgreSQL. The concurrency tests fire more calls than a limit allows at the same instant, on
separate sessions, and check that the limit is never passed and that refusals take nothing (the
AUTH-36 hard gate of plan section 10).
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from knowserve_core.ai_budget import PostgresAiBudget
from knowserve_core.allowance import (
    AI_COST_METRIC,
    AI_MESSAGE_METRIC,
    PostgresCostAllowanceService,
    allowance_error,
    allowance_micro_usd,
    conversational_worst_case_micro_usd,
    get_cost_allowance_service,
    percent_left,
)
from knowserve_core.chat_interfaces import AllowanceDecision
from knowserve_core.clock import FakeClock
from knowserve_core.identity import IdentityKind
from knowserve_core.models import AiUsageDaily, UsageCounter, User
from knowserve_core.quotas_pg import AI_QUESTION_METRIC, PostgresQuotaService
from knowserve_core.settings import Settings

pytestmark = [pytest.mark.m6, pytest.mark.chat, pytest.mark.integration]

MakeUser = Callable[..., Awaitable[User]]
WORST = 2150  # the default conversational worst case


def _settings(**overrides: Any) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        **overrides,
    )


async def _counter(engine: AsyncEngine, user_id: uuid.UUID, metric: str) -> int:
    async with engine.connect() as conn:
        value = (
            await conn.execute(
                select(UsageCounter.count).where(
                    UsageCounter.user_id == user_id, UsageCounter.metric == metric
                )
            )
        ).scalar_one_or_none()
    return value or 0


async def _global_cost(engine: AsyncEngine) -> int:
    async with engine.connect() as conn:
        value = (await conn.execute(select(AiUsageDaily.cost_micro_usd))).scalar_one_or_none()
    return value or 0


# --- Configuration and pure helpers ---------------------------------------------------------------


def test_m6_auth36_role_allowances_come_from_settings_in_micro_dollars() -> None:
    settings = _settings()
    assert allowance_micro_usd(settings, "demo") == 10_000
    assert allowance_micro_usd(settings, "registered") == 50_000
    assert allowance_micro_usd(settings, "admin") == 100_000
    custom = _settings(
        allowance_demo_daily_usd=0.002,
        allowance_registered_daily_usd=0.07,
        allowance_admin_daily_usd=1.5,
    )
    assert allowance_micro_usd(custom, "demo") == 2_000
    assert allowance_micro_usd(custom, "registered") == 70_000
    assert allowance_micro_usd(custom, "admin") == 1_500_000


def test_m6_ac09_conversational_worst_case_is_18000_in_plus_the_output_cap() -> None:
    assert conversational_worst_case_micro_usd(_settings()) == WORST  # 1,800 + 350
    assert (
        conversational_worst_case_micro_usd(
            _settings(chat_conversational_worst_case_input_tokens=1000, chat_max_output_tokens=100)
        )
        == 150
    )


@pytest.mark.parametrize(
    ("allowance", "spent", "expected"),
    [
        (50_000, 0, 100),
        (50_000, 1, 99),  # rounded down
        (50_000, 25_000, 50),
        (50_000, 49_999, 0),
        (50_000, 50_000, 0),
        (50_000, 60_000, 0),  # never negative
        (10_000, 9_899, 1),
        (0, 0, 0),  # no allowance means nothing left
    ],
)
def test_m6_ac12_snapshot_percent_is_rounded_down_and_kept_in_range(
    allowance: int, spent: int, expected: int
) -> None:
    assert percent_left(allowance=allowance, spent=spent) == expected


def test_m6_auth36_refusals_map_to_the_existing_errors() -> None:
    assert allowance_error(AllowanceDecision(True, "ok", 0, 10)) is None
    for reason in ("message_cap", "user_allowance"):
        error = allowance_error(AllowanceDecision(False, reason, 0, 3600))  # type: ignore[arg-type]
        assert error is not None
        assert (error.status_code, error.code) == (429, "QUOTA_EXCEEDED")
        assert error.headers == {"Retry-After": "3600"}
        assert "3600 seconds" in error.message
    budget = allowance_error(AllowanceDecision(False, "budget", 0, 3600))
    assert budget is not None
    assert (budget.status_code, budget.code) == (503, "AI_UNAVAILABLE")


def test_m6_auth36_the_provider_returns_the_postgres_service() -> None:
    assert isinstance(
        get_cost_allowance_service(_settings(), FakeClock()), PostgresCostAllowanceService
    )


# --- Message cap -------------------------------------------------------------------------------


async def test_m6_auth36_message_cap_counts_messages_and_refuses_past_the_cap(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    service = PostgresCostAllowanceService(_settings(chat_daily_message_cap=3), clock)
    user = await make_user("registered")
    async with session_factory() as session:
        for _ in range(3):
            decision = await service.admit_message(session, user_id=user.id, kind="registered")
            assert (decision.allowed, decision.reason, decision.reserved_micro_usd) == (
                True,
                "ok",
                0,
            )
        refused = await service.admit_message(session, user_id=user.id, kind="registered")
    assert (refused.allowed, refused.reason, refused.reserved_micro_usd) == (
        False,
        "message_cap",
        0,
    )
    assert refused.retry_after_seconds == 12 * 3600  # FakeClock starts at 12:00 UTC
    assert await _counter(engine, user.id, AI_MESSAGE_METRIC) == 3
    # The message cap reserves no money and touches neither cost counter.
    assert await _counter(engine, user.id, AI_COST_METRIC) == 0
    assert await _global_cost(engine) == 0


async def test_m6_auth36_default_message_cap_is_200_for_every_role(
    session_factory: async_sessionmaker[AsyncSession], clock: FakeClock, make_user: MakeUser
) -> None:
    service = PostgresCostAllowanceService(_settings(), clock)
    for kind in ("demo", "registered", "admin"):
        user = await make_user(kind)
        async with session_factory() as session:
            for _ in range(200):
                assert (await service.admit_message(session, user_id=user.id, kind=kind)).allowed
            refused = await service.admit_message(session, user_id=user.id, kind=kind)
            assert refused.reason == "message_cap"
            assert (await service.snapshot(session, user_id=user.id, kind=kind)).messages_left == 0


async def test_m6_auth36_concurrent_messages_never_pass_the_cap(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    service = PostgresCostAllowanceService(_settings(chat_daily_message_cap=5), clock)
    user = await make_user("registered")

    async def admit() -> bool:
        async with session_factory() as session:
            return (
                await service.admit_message(session, user_id=user.id, kind="registered")
            ).allowed

    results = await asyncio.gather(*(admit() for _ in range(20)))
    assert sum(results) == 5
    assert await _counter(engine, user.id, AI_MESSAGE_METRIC) == 5


# --- Reserve and settle ------------------------------------------------------------------------


async def test_m6_ac09_reserve_takes_the_worst_case_from_user_and_global_and_settle_swaps_it(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    service = PostgresCostAllowanceService(_settings(), clock)
    user = await make_user("registered")
    async with session_factory() as session:
        decision = await service.reserve_call(
            session, user_id=user.id, kind="registered", worst_case_micro_usd=WORST
        )
        assert (decision.allowed, decision.reason, decision.reserved_micro_usd) == (
            True,
            "ok",
            WORST,
        )
        assert await _counter(engine, user.id, AI_COST_METRIC) == WORST
        assert await _global_cost(engine) == WORST
        await service.settle_call(
            session, user_id=user.id, reserved_micro_usd=WORST, actual_micro_usd=600
        )
    assert await _counter(engine, user.id, AI_COST_METRIC) == 600
    assert await _global_cost(engine) == 600


async def test_m6_ac09_two_calls_of_one_answer_hold_both_worst_cases_until_settled(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    service = PostgresCostAllowanceService(_settings(), clock)
    user = await make_user("demo")
    async with session_factory() as session:
        for _ in range(3):  # a tool loop with two searches: three model calls
            reserved = await service.reserve_call(
                session, user_id=user.id, kind="demo", worst_case_micro_usd=WORST
            )
            assert reserved.allowed
            await service.settle_call(
                session, user_id=user.id, reserved_micro_usd=WORST, actual_micro_usd=200
            )
    assert await _counter(engine, user.id, AI_COST_METRIC) == 600
    assert await _global_cost(engine) == 600


async def test_m6_ac09_a_failed_call_settles_to_zero(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    service = PostgresCostAllowanceService(_settings(), clock)
    user = await make_user("registered")
    async with session_factory() as session:
        await service.reserve_call(
            session, user_id=user.id, kind="registered", worst_case_micro_usd=WORST
        )
        await service.settle_call(
            session, user_id=user.id, reserved_micro_usd=WORST, actual_micro_usd=0
        )
    assert await _counter(engine, user.id, AI_COST_METRIC) == 0
    assert await _global_cost(engine) == 0


async def test_m6_ac09_settle_never_goes_below_zero(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    service = PostgresCostAllowanceService(_settings(), clock)
    user = await make_user("registered")
    async with session_factory() as session:
        await service.reserve_call(
            session, user_id=user.id, kind="registered", worst_case_micro_usd=100
        )
        # A settlement larger than what is on the counters (for example after a day rollover).
        await service.settle_call(
            session, user_id=user.id, reserved_micro_usd=5_000, actual_micro_usd=0
        )
        # A settlement with no counters at all changes nothing and does not fail.
        stranger = await make_user("registered")
        await service.settle_call(
            session, user_id=stranger.id, reserved_micro_usd=WORST, actual_micro_usd=10
        )
    assert await _counter(engine, user.id, AI_COST_METRIC) == 0
    assert await _counter(engine, stranger.id, AI_COST_METRIC) == 0
    assert await _global_cost(engine) == 0


async def test_m6_ac09_settle_records_a_real_cost_above_the_reservation(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    service = PostgresCostAllowanceService(_settings(), clock)
    user = await make_user("admin")
    async with session_factory() as session:
        await service.reserve_call(
            session, user_id=user.id, kind="admin", worst_case_micro_usd=WORST
        )
        await service.settle_call(
            session, user_id=user.id, reserved_micro_usd=WORST, actual_micro_usd=2_000
        )
    assert await _counter(engine, user.id, AI_COST_METRIC) == 2_000
    assert await _global_cost(engine) == 2_000


@pytest.mark.parametrize(
    ("kind", "calls"),
    [("demo", 4), ("registered", 23), ("admin", 46)],  # allowance // 2,150
)
async def test_m6_auth36_each_role_reserves_up_to_its_own_allowance(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
    kind: IdentityKind,
    calls: int,
) -> None:
    # A wide ceiling so only the user's allowance limits.
    service = PostgresCostAllowanceService(_settings(ai_daily_budget_usd=10.0), clock)
    user = await make_user(kind)
    async with session_factory() as session:
        for _ in range(calls):
            assert (
                await service.reserve_call(
                    session, user_id=user.id, kind=kind, worst_case_micro_usd=WORST
                )
            ).allowed
        refused = await service.reserve_call(
            session, user_id=user.id, kind=kind, worst_case_micro_usd=WORST
        )
    assert (refused.allowed, refused.reason, refused.reserved_micro_usd) == (
        False,
        "user_allowance",
        0,
    )
    assert refused.retry_after_seconds == 12 * 3600
    assert await _counter(engine, user.id, AI_COST_METRIC) == calls * WORST
    assert await _global_cost(engine) == calls * WORST


async def test_m6_auth36_a_reservation_that_fits_the_allowance_exactly_is_allowed(
    session_factory: async_sessionmaker[AsyncSession], clock: FakeClock, make_user: MakeUser
) -> None:
    service = PostgresCostAllowanceService(_settings(allowance_demo_daily_usd=0.0043), clock)
    user = await make_user("demo")
    async with session_factory() as session:
        for _ in range(2):
            assert (
                await service.reserve_call(
                    session, user_id=user.id, kind="demo", worst_case_micro_usd=WORST
                )
            ).allowed
        assert not (
            await service.reserve_call(
                session, user_id=user.id, kind="demo", worst_case_micro_usd=1
            )
        ).allowed


async def test_m6_auth36_a_user_allowance_refusal_takes_nothing_from_either_counter(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    service = PostgresCostAllowanceService(_settings(allowance_demo_daily_usd=0.0029), clock)
    user = await make_user("demo")
    async with session_factory() as session:
        assert (
            await service.reserve_call(
                session, user_id=user.id, kind="demo", worst_case_micro_usd=WORST
            )
        ).allowed
        refused = await service.reserve_call(
            session, user_id=user.id, kind="demo", worst_case_micro_usd=WORST
        )
    assert refused.reason == "user_allowance"
    assert await _counter(engine, user.id, AI_COST_METRIC) == WORST
    assert await _global_cost(engine) == WORST


async def test_m6_auth36_a_ceiling_refusal_rolls_back_the_users_reservation(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    settings = _settings(ai_daily_budget_usd=0.005)  # 5,000: room for two calls of 2,150
    service = PostgresCostAllowanceService(settings, clock)
    first, second = await make_user("admin"), await make_user("admin")
    async with session_factory() as session:
        for user in (first, first):
            assert (
                await service.reserve_call(
                    session, user_id=user.id, kind="admin", worst_case_micro_usd=WORST
                )
            ).allowed
        refused = await service.reserve_call(
            session, user_id=second.id, kind="admin", worst_case_micro_usd=WORST
        )
    assert (refused.allowed, refused.reason, refused.reserved_micro_usd) == (False, "budget", 0)
    assert await _counter(engine, second.id, AI_COST_METRIC) == 0
    assert await _global_cost(engine) == 2 * WORST


async def test_m6_auth36_the_ceiling_is_shared_with_the_pipeline_budget(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    settings = _settings(ai_daily_budget_usd=0.0029)  # 2,900
    service = PostgresCostAllowanceService(settings, clock)
    pipeline = PostgresAiBudget(settings, clock)
    user = await make_user("admin")
    async with session_factory() as session:
        assert (await pipeline.reserve_budget(session, worst_case_micro_usd=800)).allowed
        assert (
            await service.reserve_call(
                session, user_id=user.id, kind="admin", worst_case_micro_usd=WORST
            )
        ).reason == "budget"  # 800 + 2,150 > 2,900
        assert (
            await service.reserve_call(
                session, user_id=user.id, kind="admin", worst_case_micro_usd=2_100
            )
        ).allowed
        assert not (await pipeline.reserve_budget(session, worst_case_micro_usd=800)).allowed
    assert await _global_cost(engine) == 2_900


async def test_m6_auth36_the_kill_switch_refuses_before_touching_any_counter(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    service = PostgresCostAllowanceService(_settings(ai_kill_switch=True), clock)
    user = await make_user("admin")
    async with session_factory() as session:
        admitted = await service.admit_message(session, user_id=user.id, kind="admin")
        reserved = await service.reserve_call(
            session, user_id=user.id, kind="admin", worst_case_micro_usd=WORST
        )
    for decision in (admitted, reserved):
        assert (decision.allowed, decision.reason, decision.reserved_micro_usd) == (
            False,
            "budget",
            0,
        )
        error = allowance_error(decision)
        assert error is not None and error.status_code == 503
    assert await _counter(engine, user.id, AI_MESSAGE_METRIC) == 0
    assert await _counter(engine, user.id, AI_COST_METRIC) == 0
    assert await _global_cost(engine) == 0


async def test_m6_auth36_pipeline_question_counts_are_untouched_by_the_allowance(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    settings = _settings()
    service = PostgresCostAllowanceService(settings, clock)
    user = await make_user("registered")
    async with session_factory() as session:
        await service.admit_message(session, user_id=user.id, kind="registered")
        await service.reserve_call(
            session, user_id=user.id, kind="registered", worst_case_micro_usd=WORST
        )
        # The pipeline's question count and the global question total stay at zero.
        assert await _counter(engine, user.id, AI_QUESTION_METRIC) == 0
        async with engine.connect() as conn:
            assert (await conn.execute(select(AiUsageDaily.used))).scalar_one() == 0
        # And the pipeline still counts its own questions as before.
        counted = await PostgresQuotaService(settings, clock).consume_ai_question(
            session, user_id=user.id, kind="registered"
        )
    assert (counted.allowed, counted.used) == (True, 1)
    assert await _counter(engine, user.id, AI_MESSAGE_METRIC) == 1


# --- Concurrency hard gate (AUTH-36, plan section 10) -------------------------------------------


@pytest.mark.parametrize("round_number", range(3))
async def test_m6_auth36_concurrent_calls_never_pass_the_users_allowance(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
    round_number: int,
) -> None:
    service = PostgresCostAllowanceService(_settings(ai_daily_budget_usd=10.0), clock)
    user = await make_user("demo")  # 10,000: room for 4 calls of 2,150

    async def reserve() -> bool:
        async with session_factory() as session:
            return (
                await service.reserve_call(
                    session, user_id=user.id, kind="demo", worst_case_micro_usd=WORST
                )
            ).allowed

    results = await asyncio.gather(*(reserve() for _ in range(25)))
    assert sum(results) == 4
    assert await _counter(engine, user.id, AI_COST_METRIC) == 4 * WORST
    assert await _global_cost(engine) == 4 * WORST


@pytest.mark.parametrize("round_number", range(3))
async def test_m6_auth36_concurrent_calls_of_many_users_never_pass_the_ceiling(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
    round_number: int,
) -> None:
    service = PostgresCostAllowanceService(_settings(ai_daily_budget_usd=0.0088), clock)  # 4 calls
    users = [await make_user("admin") for _ in range(10)]

    async def reserve(user: User) -> bool:
        async with session_factory() as session:
            return (
                await service.reserve_call(
                    session, user_id=user.id, kind="admin", worst_case_micro_usd=WORST
                )
            ).allowed

    results = await asyncio.gather(*(reserve(user) for user in users for _ in range(2)))
    assert sum(results) == 4
    assert await _global_cost(engine) == 4 * WORST
    per_user = [await _counter(engine, user.id, AI_COST_METRIC) for user in users]
    # Refused calls took nothing: the user counters add up to exactly the global total.
    assert sum(per_user) == 4 * WORST


async def test_m6_auth36_the_last_of_an_allowance_goes_to_exactly_one_of_two_messages(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    service = PostgresCostAllowanceService(_settings(allowance_demo_daily_usd=0.00215), clock)
    user = await make_user("demo")

    async def message() -> bool:
        async with session_factory() as session:
            admitted = await service.admit_message(session, user_id=user.id, kind="demo")
            assert admitted.allowed
            return (
                await service.reserve_call(
                    session, user_id=user.id, kind="demo", worst_case_micro_usd=WORST
                )
            ).allowed

    assert sorted(await asyncio.gather(message(), message())) == [False, True]
    assert await _counter(engine, user.id, AI_COST_METRIC) == WORST


async def test_m6_auth36_concurrent_reserve_and_settle_keep_the_counters_consistent(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    """Interleaved reserve and settle on the same rows (the lock order user, then global) neither
    deadlocks nor loses an update."""
    service = PostgresCostAllowanceService(_settings(ai_daily_budget_usd=10.0), clock)
    users = [await make_user("admin") for _ in range(4)]

    async def answer(user: User) -> None:
        async with session_factory() as session:
            for _ in range(5):
                decision = await service.reserve_call(
                    session, user_id=user.id, kind="admin", worst_case_micro_usd=WORST
                )
                assert decision.allowed
                await service.settle_call(
                    session, user_id=user.id, reserved_micro_usd=WORST, actual_micro_usd=100
                )

    await asyncio.wait_for(asyncio.gather(*(answer(user) for user in users for _ in range(3))), 60)
    for user in users:
        assert await _counter(engine, user.id, AI_COST_METRIC) == 3 * 5 * 100
    assert await _global_cost(engine) == 4 * 3 * 5 * 100


# --- UTC day rollover and snapshot -------------------------------------------------------------


async def test_m6_auth36_a_new_utc_day_starts_fresh_counters(
    session_factory: async_sessionmaker[AsyncSession], make_user: MakeUser
) -> None:
    clock = FakeClock(datetime(2026, 12, 17, 23, 59, 30, tzinfo=UTC))
    service = PostgresCostAllowanceService(
        _settings(chat_daily_message_cap=1, allowance_demo_daily_usd=0.00215), clock
    )
    user = await make_user("demo")
    async with session_factory() as session:
        assert (await service.admit_message(session, user_id=user.id, kind="demo")).allowed
        assert (
            await service.reserve_call(
                session, user_id=user.id, kind="demo", worst_case_micro_usd=WORST
            )
        ).allowed
        cap = await service.admit_message(session, user_id=user.id, kind="demo")
        assert (cap.reason, cap.retry_after_seconds) == ("message_cap", 30)
        spent = await service.reserve_call(
            session, user_id=user.id, kind="demo", worst_case_micro_usd=WORST
        )
        assert (spent.reason, spent.retry_after_seconds) == ("user_allowance", 30)
        before = await service.snapshot(session, user_id=user.id, kind="demo")
        await session.commit()  # the read holds a connection, and a pool of one has no other
        assert (before.percent_left, before.messages_left) == (0, 0)

        clock.advance(seconds=31)  # 00:00:01 the next UTC day
        after = await service.snapshot(session, user_id=user.id, kind="demo")
        assert (after.percent_left, after.messages_left) == (100, 1)
        await session.commit()
        assert (await service.admit_message(session, user_id=user.id, kind="demo")).allowed
        renewed = await service.reserve_call(
            session, user_id=user.id, kind="demo", worst_case_micro_usd=WORST
        )
        assert renewed.allowed
        assert renewed.retry_after_seconds == 24 * 3600 - 1


async def test_m6_ac12_snapshot_reports_percent_and_messages_left_and_consumes_nothing(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FakeClock,
    make_user: MakeUser,
) -> None:
    service = PostgresCostAllowanceService(_settings(), clock)
    user = await make_user("registered")  # 50,000
    async with session_factory() as session:
        fresh = await service.snapshot(session, user_id=user.id, kind="registered")
        assert (fresh.percent_left, fresh.messages_left) == (100, 200)
        await session.commit()  # the read holds a connection, and a pool of one has no other
        await service.admit_message(session, user_id=user.id, kind="registered")
        await service.reserve_call(
            session, user_id=user.id, kind="registered", worst_case_micro_usd=WORST
        )
        # While held, the reservation counts: 47,850 of 50,000 left is 95.7%, shown as 95.
        held = await service.snapshot(session, user_id=user.id, kind="registered")
        assert (held.percent_left, held.messages_left) == (95, 199)
        await session.commit()
        await service.settle_call(
            session, user_id=user.id, reserved_micro_usd=WORST, actual_micro_usd=600
        )
        settled = await service.snapshot(session, user_id=user.id, kind="registered")
        assert (settled.percent_left, settled.messages_left) == (98, 199)  # 98.8 rounded down
        await session.commit()
    assert await _counter(engine, user.id, AI_MESSAGE_METRIC) == 1
    assert await _counter(engine, user.id, AI_COST_METRIC) == 600

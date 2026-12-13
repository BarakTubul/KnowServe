"""Daily dollar budget, refunds and usage events for chat (M4-04b, COST-02, COST-03, MON-02).

The budget is ``KS_AI_DAILY_BUDGET_USD`` per UTC day, kept in ``ai_usage_daily.cost_micro_usd`` as
reserved plus spent millionths of a dollar (ADR 0015).

- ``reserve_budget`` adds the worst case of one call with one conditional ``UPDATE`` that only
  matches while the total stays at or under the ceiling. The row lock makes concurrent callers
  queue, so reserved plus spent can never pass the ceiling.
- ``reconcile_budget`` swaps the reservation for what the call really cost.
- ``refund_ai_question`` gives back one counted question and the whole reservation. It is called
  only for a failure before the first token.

Each call is one short transaction on the session's engine, like the quota service, and joins the
caller's transaction in a savepoint when the session has no engine. A call that crosses UTC
midnight reconciles on the new day's row (the totals are clamped at zero), a rare and harmless
imprecision for a 90 s stream.

Usage events hold numbers only, never text (MON-05, SEC-18).
"""

from __future__ import annotations

import math
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date
from typing import TypeVar

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from .chat_interfaces import BudgetDecision, UsageEventRecord
from .clock import Clock, SystemClock
from .models import AiUsageDaily, AiUsageEvent, UsageCounter
from .quotas_pg import AI_QUESTION_METRIC
from .settings import Settings

# The prompt of one request is about 4,500 tokens at most (plan section 13): the system prompt, five
# sources of about 500 tokens, six history messages and the question.
WORST_CASE_INPUT_TOKENS = 4500

T = TypeVar("T")


def micro_usd(usd: float) -> int:
    return math.ceil(usd * 1_000_000)


def estimate_cost_micro_usd(settings: Settings, *, tokens_in: int, tokens_out: int) -> int:
    """Cost from the configured price keys. A price in USD per million tokens equals the cost of
    one token in millionths of a dollar, so no scaling is needed."""
    cost = (
        tokens_in * settings.chat_price_input_usd_per_mtok
        + tokens_out * settings.chat_price_output_usd_per_mtok
    )
    return math.ceil(cost)


def worst_case_micro_usd(settings: Settings) -> int:
    return estimate_cost_micro_usd(
        settings,
        tokens_in=WORST_CASE_INPUT_TOKENS,
        tokens_out=settings.chat_max_output_tokens,
    )


def ceiling_micro_usd(settings: Settings) -> int:
    return micro_usd(settings.ai_daily_budget_usd)


@dataclass(frozen=True)
class UsageSnapshot:
    """Today's counters, read only (``GET /v1/chat/status`` consumes nothing)."""

    global_used: int
    user_used: int
    cost_micro_usd: int


class PostgresAiBudget:
    def __init__(self, settings: Settings, clock: Clock | None = None) -> None:
        self._settings = settings
        self._clock: Clock = clock or SystemClock()

    def _day(self) -> date:
        return self._clock.now().astimezone(UTC).date()

    async def _run(
        self, session: AsyncSession, work: Callable[[AsyncConnection | AsyncSession], Awaitable[T]]
    ) -> T:
        bind = session.bind
        if isinstance(bind, AsyncEngine):
            async with bind.begin() as conn:
                return await work(conn)
        async with session.begin_nested():
            return await work(session)

    async def reserve_budget(
        self, session: AsyncSession, *, worst_case_micro_usd: int
    ) -> BudgetDecision:
        ceiling = ceiling_micro_usd(self._settings)
        day = self._day()

        async def work(conn: AsyncConnection | AsyncSession) -> BudgetDecision:
            await conn.execute(
                pg_insert(AiUsageDaily).values(day=day, used=0).on_conflict_do_nothing()
            )
            reserved = (
                await conn.execute(
                    update(AiUsageDaily)
                    .where(
                        AiUsageDaily.day == day,
                        AiUsageDaily.cost_micro_usd + worst_case_micro_usd <= ceiling,
                    )
                    .values(cost_micro_usd=AiUsageDaily.cost_micro_usd + worst_case_micro_usd)
                    .returning(AiUsageDaily.cost_micro_usd)
                )
            ).scalar_one_or_none()
            if reserved is None:
                return BudgetDecision(False, "budget", 0, ceiling)
            return BudgetDecision(True, "ok", worst_case_micro_usd, ceiling)

        return await self._run(session, work)

    async def reconcile_budget(
        self, session: AsyncSession, *, reserved_micro_usd: int, actual_micro_usd: int
    ) -> None:
        day = self._day()

        async def work(conn: AsyncConnection | AsyncSession) -> None:
            await conn.execute(
                update(AiUsageDaily)
                .where(AiUsageDaily.day == day)
                .values(
                    cost_micro_usd=func.greatest(
                        AiUsageDaily.cost_micro_usd - reserved_micro_usd + actual_micro_usd, 0
                    )
                )
            )

        await self._run(session, work)

    async def refund_ai_question(
        self, session: AsyncSession, *, user_id: uuid.UUID, reserved_micro_usd: int
    ) -> None:
        day = self._day()

        async def work(conn: AsyncConnection | AsyncSession) -> None:
            await conn.execute(
                update(AiUsageDaily)
                .where(AiUsageDaily.day == day)
                .values(
                    used=func.greatest(AiUsageDaily.used - 1, 0),
                    cost_micro_usd=func.greatest(
                        AiUsageDaily.cost_micro_usd - reserved_micro_usd, 0
                    ),
                )
            )
            await conn.execute(
                update(UsageCounter)
                .where(
                    UsageCounter.user_id == user_id,
                    UsageCounter.day == day,
                    UsageCounter.metric == AI_QUESTION_METRIC,
                )
                .values(count=func.greatest(UsageCounter.count - 1, 0))
            )

        await self._run(session, work)

    async def record_usage(self, session: AsyncSession, record: UsageEventRecord) -> None:
        async def work(conn: AsyncConnection | AsyncSession) -> None:
            await conn.execute(
                pg_insert(AiUsageEvent).values(
                    user_id=record.user_id,
                    identity_kind=record.identity_kind,
                    department_id=record.department_id,
                    message_id=record.message_id,
                    model=record.model,
                    tokens_in=record.tokens_in,
                    tokens_out=record.tokens_out,
                    reasoning_tokens=record.reasoning_tokens,
                    cost_micro_usd=record.cost_micro_usd,
                    outcome=record.outcome,
                    latency_ms=record.latency_ms,
                    first_token_ms=record.first_token_ms,
                )
            )

        await self._run(session, work)

    async def snapshot(self, session: AsyncSession, *, user_id: uuid.UUID) -> UsageSnapshot:
        day = self._day()
        daily = (
            await session.execute(
                select(AiUsageDaily.used, AiUsageDaily.cost_micro_usd).where(
                    AiUsageDaily.day == day
                )
            )
        ).one_or_none()
        user_used = (
            await session.execute(
                select(UsageCounter.count).where(
                    UsageCounter.user_id == user_id,
                    UsageCounter.day == day,
                    UsageCounter.metric == AI_QUESTION_METRIC,
                )
            )
        ).scalar_one_or_none()
        return UsageSnapshot(
            global_used=daily[0] if daily else 0,
            user_used=user_used or 0,
            cost_micro_usd=daily[1] if daily else 0,
        )

"""Daily cost allowance and message cap for the conversational design (M6-04, AUTH-36 revised).

The per-user side of CHAT-19 in the conversational design (M6 decision 9, OPEN-36 points 1 and 2).
The pipeline keeps the question counts of ``quotas_pg``; this module is never called for it.

Counters live in ``usage_counters`` (no new table, plan section 17), per user and UTC day:

- ``ai_message``: messages counted against ``KS_CHAT_DAILY_MESSAGE_CAP``;
- ``ai_cost_micro_usd``: reserved plus spent millionths of a dollar against the role's allowance
  (``KS_ALLOWANCE_{DEMO,REGISTERED,ADMIN}_DAILY_USD``).

The global ceiling is the M4 one: ``ai_usage_daily.cost_micro_usd`` against
``KS_AI_DAILY_BUDGET_USD``, the same row ``PostgresAiBudget`` uses, so the pipeline and the
conversational design share one ceiling (ADR 0015).

Concurrency (the AUTH-36 hard gate). ``reserve_call`` is one transaction with two conditional
``UPDATE ... SET n = n + w WHERE n + w <= limit``: first on the user's cost counter, then on the
global row. Each update takes its row lock, so concurrent callers queue on the row and re-check the
condition against the committed total; two messages can never both pass the last of an allowance
or of the ceiling. If either update matches nothing the whole transaction rolls back, so a refusal
takes nothing. ``settle_call`` locks the rows in the same order (user, then global), so the two
cannot deadlock; the pipeline's quota locks the global row and then a different user row
(``ai_question``), which closes no cycle either.

Like the quota and budget services, each call is one short transaction on the session's engine, or
a savepoint in the caller's transaction when the session has no engine. A call that crosses UTC
midnight settles on the new day's counters (clamped at zero), the same harmless imprecision
``ai_budget`` accepts for a 90 s stream.

The Admin kill switch (``KS_AI_KILL_SWITCH``) keeps working as today: with it on, ``admit_message``
and ``reserve_call`` refuse before touching any counter, with reason ``budget``, which maps to the
same ``503 AI_UNAVAILABLE`` the kill switch gives in the pipeline.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, date
from typing import Any, TypeVar

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from .ai_budget import ceiling_micro_usd, estimate_cost_micro_usd
from .chat_interfaces import (
    AllowanceDecision,
    AllowanceSnapshot,
    CostAllowanceService,
)
from .clock import Clock, SystemClock
from .identity import IdentityKind
from .models import AiUsageDaily, UsageCounter
from .quotas_pg import seconds_until_next_utc_day
from .settings import Settings
from .web import AppError

AI_MESSAGE_METRIC = "ai_message"
AI_COST_METRIC = "ai_cost_micro_usd"

T = TypeVar("T")


def allowance_micro_usd(settings: Settings, kind: IdentityKind) -> int:
    """The role's daily allowance in millionths of a dollar (rounded, so 0.05 is exactly 50,000)."""
    if kind == "demo":
        usd = settings.allowance_demo_daily_usd
    elif kind == "admin":
        usd = settings.allowance_admin_daily_usd
    else:
        usd = settings.allowance_registered_daily_usd
    return round(usd * 1_000_000)


def conversational_worst_case_micro_usd(settings: Settings) -> int:
    """The hold for one conversational model call (M6-AC09, OPEN-36 point 2): the configured
    input estimate plus the output cap, at the configured prices. 2,150 with the defaults. An
    estimate, not a bound on the real request (OPEN-40)."""
    return estimate_cost_micro_usd(
        settings,
        tokens_in=settings.chat_conversational_worst_case_input_tokens,
        tokens_out=settings.chat_max_output_tokens,
    )


def percent_left(*, allowance: int, spent: int) -> int:
    """Share of the allowance left, rounded down and kept in 0..100. No allowance means 0."""
    if allowance <= 0:
        return 0
    left = (allowance - spent) * 100 // allowance
    return max(0, min(100, left))


def allowance_error(decision: AllowanceDecision) -> AppError | None:
    """Map a refusal to the client-visible error, or ``None`` when allowed.

    The message cap and the user's allowance give the existing ``429 QUOTA_EXCEEDED`` with a
    ``Retry-After`` header (the reason is in the message and in ``GET /v1/chat/status``). The
    global ceiling and the kill switch give the existing ``503 AI_UNAVAILABLE``.
    """
    if decision.allowed:
        return None
    retry = max(1, decision.retry_after_seconds)
    if decision.reason == "message_cap":
        return AppError(
            429,
            "QUOTA_EXCEEDED",
            f"Daily message limit reached. Try again in {retry} seconds.",
            headers={"Retry-After": str(retry)},
        )
    if decision.reason == "user_allowance":
        return AppError(
            429,
            "QUOTA_EXCEEDED",
            f"Daily usage allowance used up. Try again in {retry} seconds.",
            headers={"Retry-After": str(retry)},
        )
    return AppError(503, "AI_UNAVAILABLE", "AI features are temporarily unavailable")


class _Refused(Exception):
    """Raised inside the transaction to roll it back; carries the decision."""

    def __init__(self, decision: AllowanceDecision) -> None:
        super().__init__(decision.reason)
        self.decision = decision


class PostgresCostAllowanceService:
    """``CostAllowanceService`` on PostgreSQL. See the module docstring for the locking."""

    def __init__(self, settings: Settings, clock: Clock | None = None) -> None:
        self._settings = settings
        self._clock: Clock = clock or SystemClock()

    def allowance_micro_usd(self, kind: IdentityKind) -> int:
        return allowance_micro_usd(self._settings, kind)

    def _day(self) -> date:
        return self._clock.now().astimezone(UTC).date()

    def _retry(self) -> int:
        return seconds_until_next_utc_day(self._clock.now())

    async def _run(
        self, session: AsyncSession, work: Callable[[AsyncConnection | AsyncSession], Awaitable[T]]
    ) -> T:
        bind = session.bind
        if isinstance(bind, AsyncEngine):
            async with bind.begin() as conn:
                return await work(conn)
        async with session.begin_nested():
            return await work(session)

    async def admit_message(
        self, session: AsyncSession, *, user_id: uuid.UUID, kind: IdentityKind
    ) -> AllowanceDecision:
        retry = self._retry()
        if self._settings.ai_kill_switch:
            return AllowanceDecision(False, "budget", 0, retry)
        cap = self._settings.chat_daily_message_cap
        day = self._day()

        async def work(conn: AsyncConnection | AsyncSession) -> int | None:
            await _ensure_counter(conn, user_id, day, AI_MESSAGE_METRIC)
            return await _scalar(
                conn,
                update(UsageCounter)
                .where(*_counter_key(user_id, day, AI_MESSAGE_METRIC), UsageCounter.count < cap)
                .values(count=UsageCounter.count + 1)
                .returning(UsageCounter.count),
            )

        counted = await self._run(session, work)
        if counted is None:
            return AllowanceDecision(False, "message_cap", 0, retry)
        return AllowanceDecision(True, "ok", 0, retry)

    async def reserve_call(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        kind: IdentityKind,
        worst_case_micro_usd: int,
    ) -> AllowanceDecision:
        retry = self._retry()
        if self._settings.ai_kill_switch:
            return AllowanceDecision(False, "budget", 0, retry)
        worst = max(0, worst_case_micro_usd)
        allowance = self.allowance_micro_usd(kind)
        ceiling = ceiling_micro_usd(self._settings)
        day = self._day()

        async def work(conn: AsyncConnection | AsyncSession) -> AllowanceDecision:
            await _ensure_counter(conn, user_id, day, AI_COST_METRIC)
            await conn.execute(
                pg_insert(AiUsageDaily).values(day=day, used=0).on_conflict_do_nothing()
            )
            # User row first, then the global row: the order settle_call uses too.
            user_total = await _scalar(
                conn,
                update(UsageCounter)
                .where(
                    *_counter_key(user_id, day, AI_COST_METRIC),
                    UsageCounter.count + worst <= allowance,
                )
                .values(count=UsageCounter.count + worst)
                .returning(UsageCounter.count),
            )
            if user_total is None:
                raise _Refused(AllowanceDecision(False, "user_allowance", 0, retry))
            global_total = await _scalar(
                conn,
                update(AiUsageDaily)
                .where(AiUsageDaily.day == day, AiUsageDaily.cost_micro_usd + worst <= ceiling)
                .values(cost_micro_usd=AiUsageDaily.cost_micro_usd + worst)
                .returning(AiUsageDaily.cost_micro_usd),
            )
            if global_total is None:
                # Rolls back the user's reservation too: a refusal takes nothing.
                raise _Refused(AllowanceDecision(False, "budget", 0, retry))
            return AllowanceDecision(True, "ok", worst, retry)

        try:
            return await self._run(session, work)
        except _Refused as refused:
            return refused.decision

    async def settle_call(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        reserved_micro_usd: int,
        actual_micro_usd: int,
    ) -> None:
        """Swap the reservation for the real cost on both counters, never below 0. A failed call
        is settled with ``actual_micro_usd=0``, which gives the whole reservation back."""
        delta = max(0, actual_micro_usd) - max(0, reserved_micro_usd)
        day = self._day()

        async def work(conn: AsyncConnection | AsyncSession) -> None:
            await conn.execute(
                update(UsageCounter)
                .where(*_counter_key(user_id, day, AI_COST_METRIC))
                .values(count=func.greatest(UsageCounter.count + delta, 0))
            )
            await conn.execute(
                update(AiUsageDaily)
                .where(AiUsageDaily.day == day)
                .values(cost_micro_usd=func.greatest(AiUsageDaily.cost_micro_usd + delta, 0))
            )

        await self._run(session, work)

    async def snapshot(
        self, session: AsyncSession, *, user_id: uuid.UUID, kind: IdentityKind
    ) -> AllowanceSnapshot:
        spent, messages = await self.usage(session, user_id=user_id)
        return AllowanceSnapshot(
            percent_left=percent_left(allowance=self.allowance_micro_usd(kind), spent=spent),
            messages_left=max(0, self._settings.chat_daily_message_cap - messages),
        )

    async def usage(self, session: AsyncSession, *, user_id: uuid.UUID) -> tuple[int, int]:
        """Today's reserved-plus-spent micro-dollars and message count, read only."""
        day = self._day()
        rows = (
            await session.execute(
                select(UsageCounter.metric, UsageCounter.count).where(
                    UsageCounter.user_id == user_id,
                    UsageCounter.day == day,
                    UsageCounter.metric.in_((AI_COST_METRIC, AI_MESSAGE_METRIC)),
                )
            )
        ).all()
        counts = {metric: count for metric, count in rows}
        return counts.get(AI_COST_METRIC, 0), counts.get(AI_MESSAGE_METRIC, 0)


def get_cost_allowance_service(
    settings: Settings, clock: Clock | None = None
) -> CostAllowanceService:
    """The provider the chat backend calls (M6-03)."""
    return PostgresCostAllowanceService(settings, clock)


def _counter_key(user_id: uuid.UUID, day: date, metric: str) -> tuple[Any, ...]:
    return (
        UsageCounter.user_id == user_id,
        UsageCounter.day == day,
        UsageCounter.metric == metric,
    )


async def _ensure_counter(
    conn: AsyncConnection | AsyncSession, user_id: uuid.UUID, day: date, metric: str
) -> None:
    await conn.execute(
        pg_insert(UsageCounter)
        .values(user_id=user_id, day=day, metric=metric, count=0)
        .on_conflict_do_nothing()
    )


async def _scalar(conn: AsyncConnection | AsyncSession, stmt: Any) -> int | None:
    return (await conn.execute(stmt)).scalar_one_or_none()

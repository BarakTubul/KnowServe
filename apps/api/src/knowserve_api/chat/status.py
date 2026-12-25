"""``GET /v1/chat/status``: whether the caller may ask now, and why not (CHAT-17, M4-04b).

Reads only and consumes nothing: no question or message is counted, no budget is reserved and no
lease is taken. ``remaining_today`` and ``limit`` are the caller's own daily question counts.

Since M6 it also reports ``mode``, the design that answers the caller's next message, and the
reason follows that design's checks (OPEN-36 point 1):

- pipeline: the emergency override and the operational state, then the global question quota, the
  user's question quota and the dollar ceiling (plan 7.1 of M4); ``allowance_percent_left`` and
  ``messages_left`` stay ``null``;
- conversational: the same gate, then the daily message cap, the user's cost allowance and the
  dollar ceiling, in the order ``admit_message`` and ``reserve_call`` check them (M6-04). The
  question quotas do not apply. The allowance and the ceiling count as used up when one more
  worst-case call would not fit, so ``allowance_percent_left`` can be above 0 while the reason is
  ``user_allowance`` (OPEN-36 point 2).
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from knowserve_core.ai_budget import (
    PostgresAiBudget,
    ceiling_micro_usd,
    worst_case_micro_usd,
)
from knowserve_core.ai_settings import PostgresAiGate, read_ai_chat_mode
from knowserve_core.allowance import (
    PostgresCostAllowanceService,
    conversational_worst_case_micro_usd,
    percent_left,
)
from knowserve_core.chat_contract import StatusReason, effective_chat_mode
from knowserve_core.clock import Clock
from knowserve_core.identity import Identity
from knowserve_core.quotas_pg import PostgresQuotaService
from knowserve_core.settings import Settings

from .schemas import ChatStatusResponse


async def compute_chat_status(
    session: AsyncSession, settings: Settings, clock: Clock, identity: Identity
) -> ChatStatusResponse:
    limit = PostgresQuotaService(settings, clock).user_limit(identity.kind)
    usage = await PostgresAiBudget(settings, clock).snapshot(session, user_id=identity.user_id)
    remaining = max(0, limit - usage.user_used)
    mode = effective_chat_mode((await read_ai_chat_mode(session)).mode, identity_kind=identity.kind)

    allowance_left: int | None = None
    messages_left: int | None = None
    reason: StatusReason = "ok"
    if mode == "conversational":
        allowance = PostgresCostAllowanceService(settings, clock)
        user_allowance = allowance.allowance_micro_usd(identity.kind)
        spent, messages = await allowance.usage(session, user_id=identity.user_id)
        allowance_left = percent_left(allowance=user_allowance, spent=spent)
        messages_left = max(0, settings.chat_daily_message_cap - messages)
        worst = conversational_worst_case_micro_usd(settings)
        if messages_left == 0:
            reason = "message_cap"
        elif spent + worst > user_allowance:
            reason = "user_allowance"
        elif usage.cost_micro_usd + worst > ceiling_micro_usd(settings):
            reason = "budget"
    elif usage.global_used >= settings.ai_global_daily_quota:
        reason = "global_quota"
    elif usage.user_used >= limit:
        reason = "user_quota"
    elif usage.cost_micro_usd + worst_case_micro_usd(settings) > ceiling_micro_usd(settings):
        reason = "budget"

    decision = await PostgresAiGate(settings).check(session, identity)
    if not decision.allowed:
        reason = decision.reason
    return ChatStatusResponse(
        available=reason == "ok",
        reason=reason,
        remaining_today=remaining,
        limit=limit,
        mode=mode,
        allowance_percent_left=allowance_left,
        messages_left=messages_left,
    )

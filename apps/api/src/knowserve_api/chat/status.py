"""``GET /v1/chat/status``: whether the caller may ask now, and why not (CHAT-17, M4-04b).

Reads only and consumes nothing: no question is counted, no budget is reserved and no lease is
taken. The reason follows the order the stream route checks things in (plan 7.1): the emergency
override and the operational state first, then the global question quota, the user's quota and the
dollar budget. ``remaining_today`` and ``limit`` are the caller's own daily question counts.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from knowserve_core.ai_budget import (
    PostgresAiBudget,
    ceiling_micro_usd,
    worst_case_micro_usd,
)
from knowserve_core.ai_settings import PostgresAiGate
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

    decision = await PostgresAiGate(settings).check(session, identity)
    if not decision.allowed:
        return ChatStatusResponse(
            available=False, reason=decision.reason, remaining_today=remaining, limit=limit
        )
    if usage.global_used >= settings.ai_global_daily_quota:
        reason = "global_quota"
    elif usage.user_used >= limit:
        reason = "user_quota"
    elif usage.cost_micro_usd + worst_case_micro_usd(settings) > ceiling_micro_usd(settings):
        reason = "budget"
    else:
        return ChatStatusResponse(
            available=True, reason="ok", remaining_today=remaining, limit=limit
        )
    return ChatStatusResponse(
        available=False,
        reason=reason,  # type: ignore[arg-type]
        remaining_today=remaining,
        limit=limit,
    )

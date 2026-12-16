"""The AI Chat operational state and the gate that reads it (M4-04c, CHAT-20, ADR 0016).

The state lives in one row of ``operational_settings`` (key ``ai_chat_state``). It is read on every
chat request and every ``KS_CHAT_REVALIDATE_SECONDS`` while streaming, so a change needs no deploy.
Reads fail closed: a missing row, an unknown value or a database error all count as ``disabled``.
The pure rule is ``chat_contract.decide_gate``; this module only supplies its inputs.

Since M6 the same table holds the chat mode (key ``ai_chat_mode``): which design answers, read once
per message. Anything unreadable counts as ``pipeline``, the design M4 and M5 tested.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from .chat_contract import (
    AI_CHAT_MODE_DEFAULT,
    AI_CHAT_MODE_KEY,
    AI_CHAT_STATE_DEFAULT,
    AI_CHAT_STATE_KEY,
    AiChatMode,
    AiChatState,
    GateDecision,
    decide_gate,
    parse_ai_chat_mode,
    parse_ai_chat_state,
)
from .identity import Identity
from .models import OperationalSetting
from .settings import Settings

logger = logging.getLogger("knowserve.ai_settings")


@dataclass(frozen=True)
class AiChatSetting:
    state: AiChatState
    updated_at: datetime | None


async def read_ai_chat_setting(session: AsyncSession) -> AiChatSetting:
    """One primary-key read. Never raises: anything unreadable is ``disabled`` (SEC-13)."""
    try:
        row = (
            await session.execute(
                select(OperationalSetting.value, OperationalSetting.updated_at).where(
                    OperationalSetting.key == AI_CHAT_STATE_KEY
                )
            )
        ).one_or_none()
    except SQLAlchemyError:
        logger.error("ai chat state unreadable, treating as disabled")
        return AiChatSetting(AI_CHAT_STATE_DEFAULT, None)
    if row is None:
        return AiChatSetting(AI_CHAT_STATE_DEFAULT, None)
    return AiChatSetting(parse_ai_chat_state(row[0]), row[1])


async def write_ai_chat_state(
    session: AsyncSession, state: AiChatState, *, updated_by: uuid.UUID | None
) -> AiChatState:
    """Set the state inside the caller's transaction and return the previous one.

    The row is locked first, so two concurrent changes serialize and each audit row sees the true
    old value. A missing row (migration not applied or a reset test database) is created.
    """
    current = (
        await session.execute(
            select(OperationalSetting.value)
            .where(OperationalSetting.key == AI_CHAT_STATE_KEY)
            .with_for_update()
        )
    ).scalar_one_or_none()
    previous = parse_ai_chat_state(current)
    if current == state:
        return previous
    statement = pg_insert(OperationalSetting).values(
        key=AI_CHAT_STATE_KEY, value=state, updated_by=updated_by
    )
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=["key"],
            set_={"value": state, "updated_at": func.now(), "updated_by": updated_by},
        )
    )
    return previous


class PostgresAiGate:
    """``AiGate`` over PostgreSQL: the emergency override first, then the stored state."""

    def __init__(self, settings: Settings) -> None:
        self._override = settings.ai_kill_switch

    async def check(self, session: AsyncSession, identity: Identity) -> GateDecision:
        if self._override:
            # The override outranks every state, so the state need not be read at all.
            return decide_gate("disabled", override_active=True, identity_kind=identity.kind)
        setting = await read_ai_chat_setting(session)
        return decide_gate(setting.state, override_active=False, identity_kind=identity.kind)


@dataclass(frozen=True)
class AiChatModeSetting:
    mode: AiChatMode
    updated_at: datetime | None


async def read_ai_chat_mode(session: AsyncSession) -> AiChatModeSetting:
    """One primary-key read. Never raises: anything unreadable is ``pipeline`` (M6-AC01)."""
    try:
        row = (
            await session.execute(
                select(OperationalSetting.value, OperationalSetting.updated_at).where(
                    OperationalSetting.key == AI_CHAT_MODE_KEY
                )
            )
        ).one_or_none()
    except SQLAlchemyError:
        logger.error("ai chat mode unreadable, treating as pipeline")
        return AiChatModeSetting(AI_CHAT_MODE_DEFAULT, None)
    if row is None:
        return AiChatModeSetting(AI_CHAT_MODE_DEFAULT, None)
    return AiChatModeSetting(parse_ai_chat_mode(row[0]), row[1])


async def write_ai_chat_mode(
    session: AsyncSession, mode: AiChatMode, *, updated_by: uuid.UUID | None
) -> AiChatMode:
    """Set the mode inside the caller's transaction and return the previous one (same locking as
    ``write_ai_chat_state``)."""
    current = (
        await session.execute(
            select(OperationalSetting.value)
            .where(OperationalSetting.key == AI_CHAT_MODE_KEY)
            .with_for_update()
        )
    ).scalar_one_or_none()
    previous = parse_ai_chat_mode(current)
    if current == mode:
        return previous
    statement = pg_insert(OperationalSetting).values(
        key=AI_CHAT_MODE_KEY, value=mode, updated_by=updated_by
    )
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=["key"],
            set_={"value": mode, "updated_at": func.now(), "updated_by": updated_by},
        )
    )
    return previous

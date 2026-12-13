"""M4-04c tests: the AI gate against the database (CHAT-20, M4-AC26, M4-AC29).

The pure rule is tested as a table in test_m4_contracts.py. These tests check the part that reads
the stored state and the emergency override, and that every failed read counts as ``disabled``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from knowserve_core.ai_settings import PostgresAiGate, read_ai_chat_setting, write_ai_chat_state
from knowserve_core.chat_contract import AI_CHAT_STATES
from knowserve_core.identity import Identity, IdentityKind
from knowserve_core.settings import Settings

pytestmark = [pytest.mark.m4, pytest.mark.chat, pytest.mark.integration]


def _settings(**overrides: Any) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        **overrides,
    )


def _identity(kind: IdentityKind) -> Identity:
    return Identity(
        kind=kind,
        user_id=uuid.uuid4(),
        firebase_uid="uid",
        session_id=uuid.uuid4(),
        sign_in_provider="password",
        email=None,
        display_name=None,
        active_department_id=uuid.uuid4(),
        expires_at=dt.datetime.now(dt.UTC),
        csrf_token="x",
    )


async def _set(factory: async_sessionmaker[AsyncSession], state: str) -> None:
    async with factory() as session, session.begin():
        await write_ai_chat_state(session, state, updated_by=None)  # type: ignore[arg-type]


async def test_m4_ac26_the_migration_seeds_disabled(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session:
        setting = await read_ai_chat_setting(session)
    assert setting.state == "disabled"
    assert setting.updated_at is not None


@pytest.mark.parametrize("override", [False, True])
@pytest.mark.parametrize("state", AI_CHAT_STATES)
@pytest.mark.parametrize("kind", ["admin", "registered", "demo"])
async def test_m4_ac29_the_gate_applies_the_stored_state_and_the_override(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    kind: IdentityKind,
    state: str,
    override: bool,
) -> None:
    await _set(session_factory, state)
    gate = PostgresAiGate(_settings(ai_kill_switch=override))
    async with session_factory() as session:
        decision = await gate.check(session, _identity(kind))
    expected = not override and (state == "enabled" or (state == "admin_only" and kind == "admin"))
    assert decision.allowed is expected
    if override:
        assert decision.reason == "emergency_override"
    elif not expected:
        assert decision.reason == ("admin_only" if state == "admin_only" else "ai_disabled")


async def test_m4_ac26_a_change_applies_to_the_next_request_with_no_restart(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    gate = PostgresAiGate(_settings())
    admin = _identity("admin")
    async with session_factory() as session:
        assert not (await gate.check(session, admin)).allowed
    await _set(session_factory, "admin_only")
    async with session_factory() as session:
        assert (await gate.check(session, admin)).allowed
        assert not (await gate.check(session, _identity("registered"))).allowed
    await _set(session_factory, "enabled")
    async with session_factory() as session:
        assert (await gate.check(session, _identity("registered"))).allowed
    await _set(session_factory, "disabled")
    async with session_factory() as session:
        assert not (await gate.check(session, admin)).allowed


async def test_m4_ac26_a_missing_row_counts_as_disabled(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await _set(session_factory, "enabled")
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM operational_settings"))
    gate = PostgresAiGate(_settings())
    async with session_factory() as session:
        assert not (await gate.check(session, _identity("admin"))).allowed


class _BrokenSession:
    async def execute(self, *args: Any, **kwargs: Any) -> Any:
        raise OperationalError("select", {}, Exception("connection lost"))


async def test_m4_ac26_an_unreadable_state_counts_as_disabled() -> None:
    gate = PostgresAiGate(_settings())
    decision = await gate.check(_BrokenSession(), _identity("admin"))  # type: ignore[arg-type]
    assert not decision.allowed
    assert decision.reason == "ai_disabled"


async def test_m4_ac29_the_override_never_reads_the_state() -> None:
    gate = PostgresAiGate(_settings(ai_kill_switch=True))
    decision = await gate.check(_BrokenSession(), _identity("admin"))  # type: ignore[arg-type]
    assert decision.reason == "emergency_override"


async def test_m4_adm19_write_returns_the_previous_state_and_is_idempotent(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session, session.begin():
        assert await write_ai_chat_state(session, "admin_only", updated_by=None) == "disabled"
    async with session_factory() as session, session.begin():
        assert await write_ai_chat_state(session, "admin_only", updated_by=None) == "admin_only"
    async with session_factory() as session:
        assert (await read_ai_chat_setting(session)).state == "admin_only"

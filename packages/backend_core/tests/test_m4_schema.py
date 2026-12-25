"""M4-01 tests: migration 0005 (conversations, messages, citations, usage events, operational
settings, stream admission tables).

Schema level only: constraints, defaults, seeds, cascades and the upgrade over M3 data. The behavior
of the slices that write these tables is tested by the slices (M4-04a, M4-04b, M4-04c).
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from conftest import ALEMBIC_INI
from knowserve_core.db import create_engine
from knowserve_core.models import (
    AiUsageDaily,
    AiUsageEvent,
    Base,
    ChatCitation,
    ChatMessage,
    Conversation,
    OperationalSetting,
    User,
)
from knowserve_core.testing import DEPARTMENT_IDS

pytestmark = [pytest.mark.m4, pytest.mark.chat, pytest.mark.integration]

FIN = uuid.UUID(DEPARTMENT_IDS["finance"])
M4_TABLES = (
    "conversations",
    "chat_messages",
    "chat_citations",
    "ai_usage_events",
    "operational_settings",
    "chat_admission_gate",
    "chat_stream_leases",
    "ai_usage_daily",
)


async def _user(session: AsyncSession, kind: str = "registered") -> User:
    user = User(firebase_uid=f"uid-{uuid.uuid4().hex[:12]}", kind=kind)
    session.add(user)
    await session.flush()
    return user


async def _conversation(session: AsyncSession, user: User) -> Conversation:
    conversation = Conversation(user_id=user.id, department_id=FIN, title="How many days?")
    session.add(conversation)
    await session.flush()
    return conversation


def _message(conversation: Conversation, seq: int = 1, **kw: object) -> ChatMessage:
    values: dict[str, object] = {
        "conversation_id": conversation.id,
        "seq": seq,
        "role": "user",
        "content": "Hello",
        "status": "done",
    }
    values.update(kw)
    return ChatMessage(**values)


async def test_m4_schema_columns_match_the_models(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        for table in M4_TABLES:
            db_columns = await conn.run_sync(
                lambda c, t=table: {col["name"] for col in inspect(c).get_columns(t)}
            )
            model_columns = {col.name for col in Base.metadata.tables[table].columns}
            assert db_columns == model_columns, table


async def test_m4_ac26_migration_seeds_the_ai_chat_state_as_disabled(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT key, value, updated_by FROM operational_settings ORDER BY key")
            )
        ).all()
    # Since M6 migration 0008 also seeds the chat mode (``test_m6_contracts.py``).
    assert [tuple(r) for r in rows] == [
        ("ai_chat_mode", "pipeline", None),
        ("ai_chat_state", "disabled", None),
    ]


async def test_m4_ac26_the_state_column_accepts_only_the_three_states(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        row = await session.get(OperationalSetting, "ai_chat_state")
        assert row is not None
        for good in ("admin_only", "enabled", "disabled"):
            row.value = good
            await session.commit()
    for bad in ("on", "true", "ENABLED", "", "enabled "):
        async with session_factory() as session:
            row = await session.get(OperationalSetting, "ai_chat_state")
            assert row is not None
            row.value = bad
            with pytest.raises(IntegrityError):
                await session.commit()


async def test_m4_ac36_the_admission_gate_is_one_seeded_row_and_stays_one(
    engine: AsyncEngine,
) -> None:
    async with engine.connect() as conn:
        ids = (await conn.execute(text("SELECT id FROM chat_admission_gate"))).scalars().all()
    assert ids == [1]
    with pytest.raises(IntegrityError):
        async with engine.begin() as conn:
            await conn.execute(text("INSERT INTO chat_admission_gate (id) VALUES (2)"))


async def test_m4_ac36_a_user_can_hold_only_one_lease(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session:
        user = await _user(session)
        await session.commit()
    now = datetime.now(UTC)
    insert = text(
        "INSERT INTO chat_stream_leases (id, user_id, acquired_at, expires_at) "
        "VALUES (:id, :user, :now, :now)"
    )
    async with engine.begin() as conn:
        await conn.execute(insert, {"id": uuid.uuid4(), "user": user.id, "now": now})
    with pytest.raises(IntegrityError):
        async with engine.begin() as conn:
            await conn.execute(insert, {"id": uuid.uuid4(), "user": user.id, "now": now})


async def test_m4_chat_messages_constraints(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        conversation = await _conversation(session, await _user(session))
        session.add(_message(conversation, 1))
        session.add(_message(conversation, 2, role="assistant", status="streaming", content=""))
        await session.commit()
        conversation_id = conversation.id
    bad_rows = [
        {"seq": 1},  # unique (conversation, seq)
        {"seq": 0},
        {"seq": 3, "role": "system"},
        {"seq": 3, "status": "pending"},
        {"seq": 3, "role": "user", "status": "streaming"},  # a user message is never streaming
        {"seq": 3, "role": "user", "status": "failed"},
    ]
    for bad in bad_rows:
        async with session_factory() as session:
            session.add(
                ChatMessage(
                    **{
                        "conversation_id": conversation_id,
                        "seq": 3,
                        "role": "assistant",
                        "content": "x",
                        "status": "done",
                        **bad,
                    }
                )
            )
            with pytest.raises(IntegrityError):
                await session.commit()
    async with session_factory() as session:
        for status in ("done", "failed", "aborted"):
            session.add(_message(conversation, 10, role="assistant", status=status))
            await session.flush()
            await session.rollback()


async def test_m4_conversation_title_is_one_to_120_characters(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        user = await _user(session)
        await session.commit()
        user_id = user.id
    for title, ok in (("a", True), ("x" * 120, True), ("", False), ("x" * 121, False)):
        async with session_factory() as session:
            session.add(Conversation(user_id=user_id, department_id=FIN, title=title))
            if ok:
                await session.commit()
            else:
                with pytest.raises(IntegrityError):
                    await session.commit()


async def test_m4_citations_have_no_foreign_key_to_documents_revisions_or_chunks(
    engine: AsyncEngine,
) -> None:
    async with engine.connect() as conn:
        fks = await conn.run_sync(lambda c: inspect(c).get_foreign_keys("chat_citations"))
        usage_fks = await conn.run_sync(lambda c: inspect(c).get_foreign_keys("ai_usage_events"))
    assert [fk["referred_table"] for fk in fks] == ["chat_messages"]
    assert fks[0].get("options", {}).get("ondelete") == "CASCADE"
    # The usage event keeps cost data when a conversation is deleted: no key to messages.
    assert sorted(fk["referred_table"] for fk in usage_fks) == ["departments", "users"]


async def test_m4_ac12_deleting_a_user_deletes_conversations_messages_and_citations_and_keeps_usage(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session:
        user = await _user(session, "demo")
        conversation = await _conversation(session, user)
        message = _message(conversation, 2, role="assistant")
        session.add(message)
        await session.flush()
        session.add(
            ChatCitation(
                message_id=message.id,
                ordinal=1,
                document_id=uuid.uuid4(),  # a document that does not exist: no foreign key
                revision_id=uuid.uuid4(),
                chunk_id=uuid.uuid4(),
                page=1,
            )
        )
        session.add(
            AiUsageEvent(
                user_id=user.id,
                identity_kind="demo",
                department_id=FIN,
                message_id=message.id,
                model="openai/gpt-6-luna",
                tokens_in=3600,
                tokens_out=350,
                cost_micro_usd=540,
                outcome="done",
                latency_ms=2100,
                first_token_ms=800,
            )
        )
        await session.commit()
        user_id = user.id
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
        counts = {
            table: (await conn.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()
            for table in ("conversations", "chat_messages", "chat_citations")
        }
        usage = (
            await conn.execute(text("SELECT user_id, cost_micro_usd FROM ai_usage_events"))
        ).all()
    assert counts == {"conversations": 0, "chat_messages": 0, "chat_citations": 0}
    assert [tuple(r) for r in usage] == [(None, 540)]


async def test_m4_deleting_a_conversation_keeps_its_usage_events(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session:
        user = await _user(session)
        conversation = await _conversation(session, user)
        message = _message(conversation, 1, role="assistant")
        session.add(message)
        await session.flush()
        session.add(
            AiUsageEvent(
                user_id=user.id,
                identity_kind="registered",
                message_id=message.id,
                model="m",
                outcome="failed",
            )
        )
        await session.commit()
        conversation_id = conversation.id
    async with engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM conversations WHERE id = :id"), {"id": conversation_id}
        )
        assert (await conn.execute(text("SELECT count(*) FROM ai_usage_events"))).scalar_one() == 1
        assert (await conn.execute(text("SELECT count(*) FROM chat_messages"))).scalar_one() == 0


async def test_m4_usage_event_constraints_and_no_text_columns(
    session_factory: async_sessionmaker[AsyncSession], engine: AsyncEngine
) -> None:
    columns = {col.name for col in Base.metadata.tables["ai_usage_events"].columns}
    assert not columns & {"question", "answer", "prompt", "text", "content", "message", "body"}
    async with session_factory() as session:
        user = await _user(session)
        await session.commit()
        user_id = user.id
    for bad in (
        {"outcome": "ok"},
        {"identity_kind": "guest"},
        {"tokens_in": -1},
        {"cost_micro_usd": -1},
    ):
        async with session_factory() as session:
            session.add(
                AiUsageEvent(
                    **{
                        "user_id": user_id,
                        "identity_kind": "registered",
                        "model": "m",
                        "outcome": "done",
                        **bad,
                    }
                )
            )
            with pytest.raises(IntegrityError):
                await session.commit()


async def test_m4_ai_usage_daily_gets_a_dollar_column_defaulting_to_zero(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        session.add(AiUsageDaily(day=datetime(2026, 1, 1, tzinfo=UTC).date()))
        await session.commit()
        row = await session.get(AiUsageDaily, datetime(2026, 1, 1, tzinfo=UTC).date())
        assert row is not None
        assert (row.used, row.cost_micro_usd) == (0, 0)


# --- Upgrade over M3 data, downgrade and re-upgrade (additive migration, INFRA-05) ----------------


def _alembic(target: str, url: str, *, up: bool) -> None:
    os.environ["KS_DATABASE_URL"] = url
    config = Config(str(ALEMBIC_INI))
    (command.upgrade if up else command.downgrade)(config, target)


def test_m4_migration_0005_upgrades_over_m3_data_and_downgrades_cleanly(
    database_url: str,
) -> None:
    """Uses its own scratch database so the shared test schema is untouched."""
    scratch = "knowserve_m4_migration"
    admin_url = database_url.rsplit("/", 1)[0] + "/postgres"
    scratch_url = database_url.rsplit("/", 1)[0] + "/" + scratch

    async def admin(statement: str) -> None:
        engine = create_engine(admin_url, null_pool=True)
        try:
            async with engine.execution_options(isolation_level="AUTOCOMMIT").connect() as conn:
                await conn.execute(text(statement))
        finally:
            await engine.dispose()

    async def scratch_query(statement: str, params: dict[str, object] | None = None) -> list[tuple]:
        engine = create_engine(scratch_url, null_pool=True)
        try:
            async with engine.begin() as conn:
                result = await conn.execute(text(statement), params or {})
                return [tuple(r) for r in result.all()] if result.returns_rows else []
        finally:
            await engine.dispose()

    asyncio.run(admin(f"DROP DATABASE IF EXISTS {scratch} WITH (FORCE)"))
    asyncio.run(admin(f"CREATE DATABASE {scratch}"))
    previous = os.environ.get("KS_DATABASE_URL")
    try:
        _alembic("0004", scratch_url, up=True)
        # M3-era data that must survive 0005: a user, a usage counter and the daily guard row.
        user_id = uuid.uuid4()
        asyncio.run(
            scratch_query(
                "INSERT INTO users (id, firebase_uid, kind) VALUES (:id, 'uid-m3', 'registered')",
                {"id": user_id},
            )
        )
        asyncio.run(
            scratch_query("INSERT INTO ai_usage_daily (day, used) VALUES ('2026-11-18', 7)")
        )
        _alembic("0005", scratch_url, up=True)
        assert asyncio.run(scratch_query("SELECT used, cost_micro_usd FROM ai_usage_daily")) == [
            (7, 0)
        ]
        assert asyncio.run(scratch_query("SELECT count(*) FROM users")) == [(1,)]
        assert asyncio.run(scratch_query("SELECT key, value FROM operational_settings")) == [
            ("ai_chat_state", "disabled")
        ]
        assert asyncio.run(scratch_query("SELECT id FROM chat_admission_gate")) == [(1,)]
        # The downgrade removes only what 0005 added.
        _alembic("0004", scratch_url, up=False)
        tables = {
            r[0]
            for r in asyncio.run(
                scratch_query("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
        }
        assert not tables & {
            "conversations",
            "chat_messages",
            "chat_citations",
            "ai_usage_events",
            "operational_settings",
            "chat_admission_gate",
            "chat_stream_leases",
        }
        assert asyncio.run(scratch_query("SELECT used FROM ai_usage_daily")) == [(7,)]
        _alembic("0005", scratch_url, up=True)
        assert asyncio.run(scratch_query("SELECT value FROM operational_settings")) == [
            ("disabled",)
        ]
    finally:
        if previous is None:
            os.environ.pop("KS_DATABASE_URL", None)
        else:
            os.environ["KS_DATABASE_URL"] = previous
        asyncio.run(admin(f"DROP DATABASE IF EXISTS {scratch} WITH (FORCE)"))

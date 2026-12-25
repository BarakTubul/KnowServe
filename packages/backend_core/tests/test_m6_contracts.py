"""M6-01 tests: the chat mode, the search tool contract, the tool types on the chat model, the
allowance settings and migration 0008. The behaviour behind them is M6-03 and M6-04."""

from __future__ import annotations

import asyncio
import os
import uuid
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from knowserve_core.ai_settings import read_ai_chat_mode, write_ai_chat_mode
from knowserve_core.chat_contract import (
    AI_CHAT_MODES,
    SEARCH_DOCUMENTS_PARAMETERS,
    SEARCH_DOCUMENTS_TOOL,
    SEARCH_QUERY_MAX_CHARS,
    effective_chat_mode,
    parse_ai_chat_mode,
    parse_search_query,
    parse_translated_query,
)
from knowserve_core.chat_interfaces import ChatDelta, PromptMessage, ToolSpec
from knowserve_core.chat_model import FakeChatModel
from knowserve_core.chat_openrouter import OpenRouterChatModel
from knowserve_core.settings import Settings

pytestmark = [pytest.mark.m6, pytest.mark.chat]


def _settings(**overrides: Any) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        **overrides,
    )


# --- chat mode (M6-AC01, M6-AC02) ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "kind", "expected"),
    [
        ("pipeline", "admin", "pipeline"),
        ("pipeline", "registered", "pipeline"),
        ("pipeline", "demo", "pipeline"),
        ("conversational_admins", "admin", "conversational"),
        ("conversational_admins", "registered", "pipeline"),
        ("conversational_admins", "demo", "pipeline"),
        ("conversational_all", "admin", "conversational"),
        ("conversational_all", "registered", "conversational"),
        ("conversational_all", "demo", "conversational"),
    ],
)
def test_m6_ac02_effective_mode_table(mode: str, kind: str, expected: str) -> None:
    assert effective_chat_mode(mode, identity_kind=kind) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "value", [None, "", "Conversational_all", " conversational_all", "enabled", 1, "conversational"]
)
def test_m6_ac01_anything_unknown_is_pipeline(value: object) -> None:
    assert parse_ai_chat_mode(value) == "pipeline"
    assert effective_chat_mode(value, identity_kind="admin") == "pipeline"


@pytest.mark.integration
async def test_m6_ac01_mode_round_trip_and_missing_row(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session:
        assert (await read_ai_chat_mode(session)).mode == "pipeline"  # seeded
    async with session_factory() as session, session.begin():
        previous = await write_ai_chat_mode(session, "conversational_admins", updated_by=None)
    assert previous == "pipeline"
    async with session_factory() as session:
        setting = await read_ai_chat_mode(session)
    assert setting.mode == "conversational_admins"
    assert setting.updated_at is not None
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM operational_settings WHERE key = 'ai_chat_mode'"))
    async with session_factory() as session:
        assert (await read_ai_chat_mode(session)).mode == "pipeline"


class _BrokenSession:
    async def execute(self, *args: Any, **kwargs: Any) -> Any:
        raise OperationalError("select", {}, Exception("connection lost"))


async def test_m6_ac01_an_unreadable_mode_is_pipeline() -> None:
    setting = await read_ai_chat_mode(_BrokenSession())  # type: ignore[arg-type]
    assert setting.mode == "pipeline"


@pytest.mark.integration
async def test_m6_ac01_the_database_refuses_an_unknown_mode(engine: AsyncEngine) -> None:
    with pytest.raises(IntegrityError):
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE operational_settings SET value = 'agent' WHERE key = 'ai_chat_mode'")
            )
    # The state key keeps its own check: a mode value is not a valid state.
    with pytest.raises(IntegrityError):
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE operational_settings SET value = 'pipeline' WHERE key = 'ai_chat_state'"
                )
            )


@pytest.mark.parametrize(
    ("query", "translated", "expected"),
    [
        ("sick days", " ימי מחלה ", "ימי מחלה"),
        ("ימי מחלה", "sick days", "sick days"),
        ("sick days", "paid sick days", None),  # not the other language
        ("ימי מחלה", "ימי היעדרות", None),
        ("sick days", "", None),
        ("sick days", 7, None),
        ("sick days", None, None),
    ],
)
def test_m6_ac23_the_translated_query_is_used_only_in_the_other_language(
    query: str, translated: object, expected: str | None
) -> None:
    arguments = {"query": query, "translated_query": translated}
    assert parse_translated_query(arguments, query) == expected
    assert parse_translated_query("not json", query) is None


# --- the search tool (M6-AC04) -------------------------------------------------------------------


def test_m6_ac04_the_tool_takes_only_a_query_and_its_translation() -> None:
    assert SEARCH_DOCUMENTS_TOOL == "search_documents"
    assert SEARCH_DOCUMENTS_PARAMETERS["required"] == ["query"]
    assert SEARCH_DOCUMENTS_PARAMETERS["additionalProperties"] is False
    properties = list(SEARCH_DOCUMENTS_PARAMETERS["properties"])  # type: ignore[call-overload]
    assert properties == ["query", "translated_query"]


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ('{"query": "travel limit Finance"}', "travel limit Finance"),
        ({"query": "  padded  "}, "padded"),
        # Extra keys are ignored, never used: scope comes from the session (CHAT-09).
        ('{"query": "q", "department_id": "x", "top_k": 50}', "q"),
        ('{"query": ""}', None),
        ('{"query": "   "}', None),
        ('{"query": 5}', None),
        ("{}", None),
        ("not json", None),
        ("[1, 2]", None),
        (None, None),
    ],
)
def test_m6_ac04_parse_search_query(arguments: object, expected: str | None) -> None:
    assert parse_search_query(arguments) == expected


def test_m6_ac04_a_long_query_is_cut_to_the_limit() -> None:
    query = parse_search_query({"query": "x" * (SEARCH_QUERY_MAX_CHARS + 50)})
    assert query is not None
    assert len(query) == SEARCH_QUERY_MAX_CHARS


# --- the chat model with tools -------------------------------------------------------------------

_TOOL = ToolSpec(
    SEARCH_DOCUMENTS_TOOL, "Search the company documents.", SEARCH_DOCUMENTS_PARAMETERS
)


async def test_m6_the_fake_model_records_the_tools_it_was_offered() -> None:
    model = FakeChatModel(["Hello"])
    items = [item async for item in model.stream([PromptMessage("user", "Hi")], max_tokens=10)]
    assert any(isinstance(item, ChatDelta) for item in items)
    _ = [
        item
        async for item in model.stream([PromptMessage("user", "Hi")], max_tokens=10, tools=[_TOOL])
    ]
    assert model.tools_seen == [(), (_TOOL,)]


def test_m6_openrouter_accepts_the_tool_since_m6_03() -> None:
    """M6-03 built the tool request (``test_m6_chat_openrouter.py``); the M6-01 refusal is gone."""
    model = OpenRouterChatModel(api_key="test-key-not-real", model="openai/gpt-6-luna")
    body = model.request_body([PromptMessage("user", "Hi")], 10, [_TOOL])
    assert [t["function"]["name"] for t in body["tools"]] == [SEARCH_DOCUMENTS_TOOL]


def test_m6_prompt_messages_default_to_no_tool_fields() -> None:
    message = PromptMessage("assistant", "text")
    assert message.tool_calls == ()
    assert message.tool_call_id is None


# --- settings (M6-AC09, M6-AC11) -----------------------------------------------------------------


def test_m6_settings_defaults() -> None:
    settings = _settings()
    assert settings.chat_conversational_history_messages == 10
    assert settings.chat_max_searches_per_answer == 2
    assert settings.chat_conversational_worst_case_input_tokens == 18000
    assert settings.allowance_demo_daily_usd == 0.01
    assert settings.allowance_registered_daily_usd == 0.05
    assert settings.allowance_admin_daily_usd == 0.10
    assert settings.chat_daily_message_cap == 200
    # The pipeline keeps its own values (M6-AC03).
    assert settings.chat_history_messages == 6


@pytest.mark.parametrize(
    "overrides",
    [
        {"chat_max_searches_per_answer": 6},
        {"chat_max_searches_per_answer": -1},
        {"chat_daily_message_cap": 0},
        {"allowance_demo_daily_usd": -0.01},
        {"chat_conversational_history_messages": -1},
    ],
)
def test_m6_settings_bounds(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _settings(**overrides)


# --- migration 0008 ------------------------------------------------------------------------------


@pytest.mark.integration
def test_m6_migration_0008_seeds_pipeline_and_downgrades(database_url: str) -> None:
    """``0008`` seeds the mode row and its check; the downgrade removes both and the new counter
    rows. Runs on its own disposable database."""
    from alembic import command
    from alembic.config import Config

    from conftest import ALEMBIC_INI
    from knowserve_core.db import create_engine

    name = f"knowserve_test_m6_{uuid.uuid4().hex[:8]}"
    admin_url = database_url.rsplit("/", 1)[0] + "/postgres"
    url = database_url.rsplit("/", 1)[0] + f"/{name}"

    async def run(target: str, sql: str) -> list[object]:
        eng = create_engine(target, null_pool=True)
        try:
            async with eng.connect() as conn:
                if target == admin_url:
                    await conn.execution_options(isolation_level="AUTOCOMMIT")
                result = await conn.execute(text(sql))
                rows = list(result.scalars()) if result.returns_rows else []
                await conn.commit()
                return rows
        finally:
            await eng.dispose()

    mode_sql = "SELECT value FROM operational_settings WHERE key = 'ai_chat_mode'"
    check_sql = (
        "SELECT conname FROM pg_constraint WHERE conname = 'operational_settings_ai_chat_mode'"
    )
    previous = os.environ.get("KS_DATABASE_URL")
    asyncio.run(run(admin_url, f'CREATE DATABASE "{name}"'))
    try:
        os.environ["KS_DATABASE_URL"] = url
        cfg = Config(str(ALEMBIC_INI))
        command.upgrade(cfg, "0007")
        assert asyncio.run(run(url, mode_sql)) == []
        command.upgrade(cfg, "0008")
        assert asyncio.run(run(url, mode_sql)) == ["pipeline"]
        assert asyncio.run(run(url, check_sql)) == ["operational_settings_ai_chat_mode"]
        assert set(AI_CHAT_MODES) == {"pipeline", "conversational_admins", "conversational_all"}
        command.downgrade(cfg, "0007")
        assert asyncio.run(run(url, mode_sql)) == []
        assert asyncio.run(run(url, check_sql)) == []
        command.upgrade(cfg, "head")
        assert asyncio.run(run(url, mode_sql)) == ["pipeline"]
    finally:
        if previous is None:
            os.environ.pop("KS_DATABASE_URL", None)
        else:
            os.environ["KS_DATABASE_URL"] = previous
        asyncio.run(run(admin_url, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))

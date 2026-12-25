"""Regression tests for the M6-10 review findings: text written before a search (CHAT-11),
access withdrawn while an answer reuses history (CHAT-13), a settlement that fails (M6-AC09) and
the conversational chat's own reasoning effort (M6-AC03).

Same rig as ``test_m6_conversational``: real app and PostgreSQL, scripted model, no provider call.
"""

# ruff: noqa: F811  (the imported `conv` and `make_rig` fixtures)

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from test_m4_stream import (  # noqa: F401  (make_rig is a fixture)
    FIN,
    _count,
    _daily,
    _events,
    _indexed,
    _names,
    _until,
    make_rig,
)
from test_m6_conversational import (  # noqa: F401  (conv is a fixture)
    CALL_COST,
    Factory,
    MakeUser,
    _assistant,
    _prompt_text,
    conv,
)

from knowserve_api.chat.router import get_chat_runtime
from knowserve_core.allowance import PostgresCostAllowanceService
from knowserve_core.chat_model import ScriptedToolChatModel, search_call
from knowserve_core.models import ChatCitation, ChatStreamLease
from knowserve_core.settings import Settings

pytestmark = [pytest.mark.m6, pytest.mark.chat, pytest.mark.api, pytest.mark.integration]


async def _revoke(factory: Factory, document_id: Any) -> None:
    async with factory() as s, s.begin():
        await s.execute(
            text("DELETE FROM document_department_access WHERE document_id = :d"),
            {"d": document_id},
        )


# --- text written before a search ---------------------------------------------------------------


async def test_m6_chat10_blank_text_before_a_search_does_not_block_the_search(
    conv: Any, make_user: MakeUser, make_session: Any, session_factory: Factory
) -> None:
    await _indexed(session_factory, title="Policy")
    model = ScriptedToolChatModel([["\n\n", " ", search_call("a")], ["\n", "The limit is X [S1]."]])
    rig = await conv(model=model)
    session = await make_session(await make_user("registered"), department_id=FIN)
    events = _events((await rig.ask(session)).text)
    assert events[-1][0] == "done"
    assert events[-1][1]["text"] == "The limit is X [S1]."
    assert len(events[-1][1]["citations"]) == 1
    assert [e for n, e in events if n == "generating"] == [{"sources": 1}]
    assert "".join(e["text"] for n, e in events if n == "delta") == "The limit is X [S1]."


@pytest.mark.parametrize(
    "rounds",
    [
        [["Let me check. The limit is 500.", search_call("a")], ["The limit is X [S1]."]],
        [[search_call("a")], ["It is 500.", search_call("b", call_id="call_2")], ["X [S1]."]],
    ],
    ids=["before the first search", "before a second search"],
)
async def test_m6_chat11_text_followed_by_a_search_is_never_saved_as_an_answer(
    conv: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
    rounds: list[list[Any]],
) -> None:
    await _indexed(session_factory, title="Policy")
    model = ScriptedToolChatModel(rounds)
    rig = await conv(model=model)
    session = await make_session(await make_user("registered"), department_id=FIN)
    events = _events((await rig.ask(session)).text)
    assert events[-1][0] == "error" and events[-1][1]["code"] == "GENERATION_FAILED"
    assert "done" not in [n for n, _ in events]
    saved = await _assistant(engine)
    assert (saved.status, saved.failure_code) == ("failed", "GENERATION_FAILED")
    assert model.calls == len(rounds) - 1  # no further call after the one that broke the order
    assert await _count(engine, ChatCitation) == 0
    assert await _count(engine, ChatStreamLease) == 0
    assert (await _daily(engine))[1] == CALL_COST * model.calls  # settled at the real cost
    # A failed answer is never history.
    model.prompts.clear()
    await rig.ask(session, "And now?", conversation_id=events[0][1]["conversation_id"])
    assert "500" not in _prompt_text(model.prompts[0])


# --- access withdrawn while an answer reuses history (CHAT-13) ----------------------------------


async def _grounded_first_turn(
    conv: Any, make_user: MakeUser, make_session: Any, later: list[str], **kw: Any
) -> tuple[Any, Any, Any, str]:
    model = ScriptedToolChatModel([[search_call("a")], ["FIRST [S1]."], later], **kw.pop("m", {}))
    rig = await conv(model=model, **kw)
    session = await make_session(await make_user("registered"), department_id=FIN)
    first = _events((await rig.ask(session)).text)
    assert first[-1][0] == "done"
    return rig, model, session, first[0][1]["conversation_id"]


@pytest.mark.parametrize("revalidate", [1, 30], ids=["periodic check", "final check"])
async def test_m6_chat13_a_rework_stops_when_its_source_is_withdrawn_mid_answer(
    conv: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
    revalidate: int,
) -> None:
    doc = await _indexed(session_factory, title="Salary bands")
    rig, model, session, cid = await _grounded_first_turn(
        conv,
        make_user,
        make_session,
        ["w "] * 12,
        m={"delay_seconds": 0.25},
        chat_revalidate_seconds=revalidate,
        chat_max_stream_seconds=60,
        chat_first_token_timeout_seconds=10,
        chat_keepalive_seconds=50,
    )
    task = asyncio.ensure_future(rig.ask(session, "Shorter", conversation_id=cid))
    await _until(lambda: model.calls == 3)
    await asyncio.sleep(0.6)
    await _revoke(session_factory, doc.id)
    events = _events((await asyncio.wait_for(task, 15)).text)
    assert events[-1][1]["code"] == "SOURCE_ACCESS_CHANGED"
    assert "done" not in [n for n, _ in events]
    if revalidate == 1:
        assert model.cancelled == 1
    async with engine.connect() as conn:
        failed = (
            await conn.execute(
                text("SELECT count(*) FROM chat_messages WHERE failure_code = :c"),
                {"c": "SOURCE_ACCESS_CHANGED"},
            )
        ).scalar_one()
    assert failed == 1
    assert await _count(engine, ChatStreamLease) == 0


async def test_m6_chat13_withdrawing_an_unused_document_does_not_stop_a_rework(
    conv: Any, make_user: MakeUser, make_session: Any, session_factory: Factory
) -> None:
    await _indexed(session_factory, title="Used", similarity=1.0)
    other = await _indexed(session_factory, title="Unused", similarity=0.0)
    rig, model, session, cid = await _grounded_first_turn(
        conv,
        make_user,
        make_session,
        ["w "] * 6,
        m={"delay_seconds": 0.25},
        chat_revalidate_seconds=1,
        chat_max_stream_seconds=60,
    )
    task = asyncio.ensure_future(rig.ask(session, "Shorter", conversation_id=cid))
    await _until(lambda: model.calls == 3)
    await _revoke(session_factory, other.id)
    assert _names((await asyncio.wait_for(task, 15)).text)[-1] == "done"


# --- a settlement that fails --------------------------------------------------------------------


async def test_m6_ac09_a_failed_settlement_is_retried_and_leaves_no_hold(
    conv: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _indexed(session_factory, title="Policy")
    original = PostgresCostAllowanceService.settle_call
    calls: list[int] = []

    async def flaky(self: Any, session: Any, **kw: Any) -> None:
        calls.append(kw["actual_micro_usd"])
        if len(calls) == 1:
            raise RuntimeError("database blip")
        await original(self, session, **kw)

    monkeypatch.setattr(PostgresCostAllowanceService, "settle_call", flaky)
    rig = await conv(model=ScriptedToolChatModel([[search_call("a")], ["X [S1]."]]))
    session = await make_session(await make_user("registered"), department_id=FIN)
    events = _events((await rig.ask(session)).text)
    assert events[-1][0] == "error"
    assert calls == [CALL_COST, CALL_COST]
    assert (await _daily(engine))[1] == CALL_COST  # nothing left held, nothing released twice
    assert await _count(engine, ChatStreamLease) == 0


# --- reasoning effort ---------------------------------------------------------------------------


def test_m6_ac03_the_conversational_effort_does_not_change_the_pipelines() -> None:
    cfg = Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        embedding_provider="fake",
        llm_provider="openrouter",
        openrouter_api_key=SecretStr("not-a-real-key"),
        chat_conversational_reasoning_effort="low",
    )

    class _State:
        chat_runtime = None

    class _App:
        state = _State()

    class _Request:
        app = _App()

    runtime = get_chat_runtime(_Request(), cfg)  # type: ignore[arg-type]
    assert runtime.model._effort == "none"  # type: ignore[attr-defined]
    assert runtime.conversational_model._effort == "low"  # type: ignore[union-attr]


async def test_m6_ac03_the_conversational_chat_uses_its_own_model_client(
    conv: Any, make_user: MakeUser, make_session: Any
) -> None:
    pipeline = ScriptedToolChatModel([["pipeline"]])
    conversational = ScriptedToolChatModel([["Hello."]])
    rig = await conv(model=pipeline)
    rig.app.state.chat_runtime.conversational_model = conversational
    session = await make_session(await make_user("registered"), department_id=FIN)
    assert _events((await rig.ask(session, "Hi")).text)[-1][1]["text"] == "Hello."
    assert (conversational.calls, pipeline.calls) == (1, 0)

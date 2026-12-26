"""An answer cut at the output limit is never saved or shown as complete (OPEN-41).

The real ``OpenRouterChatModel`` reads a scripted provider stream over a mock transport, so the
whole path runs: ``finish_reason: length``, streaming, settlement and persistence. No provider call.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine
from test_m4_stream import (  # noqa: F401, F811  (make_rig is a fixture)
    FIN,
    Factory,
    MakeUser,
    _count,
    _daily,
    _events,
    _indexed,
    make_rig,
)
from test_m6_conversational import QueryProvider, _assistant, _mode

from knowserve_core.chat_openrouter import OpenRouterChatModel
from knowserve_core.models import AiUsageEvent, ChatCitation, ChatStreamLease, UsageCounter

pytestmark = [pytest.mark.m6, pytest.mark.chat, pytest.mark.api, pytest.mark.integration]

PARTIAL = "The limit is 500 EUR [S1], and above that you"
COST = 400  # micro-dollars each scripted call reports


def _stream(*deltas: dict[str, Any], finish: str) -> bytes:
    chunks: list[dict[str, Any]] = [{"choices": [{"delta": d}]} for d in deltas]
    chunks.append({"choices": [{"delta": {}, "finish_reason": finish}]})
    usage = {"prompt_tokens": 100, "completion_tokens": 700, "cost": COST / 1_000_000}
    chunks.append({"choices": [], "usage": usage})
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks)
    return (body + "data: [DONE]\n\n").encode()


def _search(arguments: str, finish: str) -> bytes:
    call = {
        "index": 0,
        "id": "c1",
        "function": {"name": "search_documents", "arguments": arguments},
    }
    return _stream({"tool_calls": [call]}, finish=finish)


def _model(*replies: bytes) -> tuple[OpenRouterChatModel, list[str]]:
    sent: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request.content.decode())
        return httpx.Response(200, content=replies[min(len(sent), len(replies)) - 1])

    model = OpenRouterChatModel(
        api_key="test-key", model="test/model", transport=httpx.MockTransport(handler)
    )
    return model, sent


async def _saved_as_truncated(engine: AsyncEngine, content: str) -> None:
    saved = await _assistant(engine)
    assert (saved.status, saved.failure_code) == ("failed", "ANSWER_TRUNCATED")
    assert saved.content == content
    assert await _count(engine, ChatCitation) == 0
    assert await _count(engine, ChatStreamLease) == 0
    async with engine.connect() as conn:
        outcomes = (await conn.execute(select(AiUsageEvent.outcome))).scalars().all()
    assert outcomes == ["failed"]


def _error_of(events: list[tuple[str, dict[str, Any]]]) -> str:
    names = [name for name, _ in events]
    assert names[-1] == "error" and names.count("error") == 1 and "done" not in names
    return str(events[-1][1]["code"])


async def test_open41_pipeline_cut_answer_fails_is_billed_and_stays_out_of_history(
    make_rig: Any,  # noqa: F811
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    await _indexed(session_factory, title="Expense policy")
    model, sent = _model(
        _stream({"content": PARTIAL}, finish="length"),
        _stream({"content": "Monthly [S1]."}, finish="stop"),
    )
    rig = await make_rig(model=model)
    session = await make_session(await make_user("registered"), department_id=FIN)

    events = _events((await rig.ask(session)).text)

    assert _error_of(events) == "ANSWER_TRUNCATED"
    assert "".join(d["text"] for n, d in events if n == "delta") == PARTIAL
    await _saved_as_truncated(engine, PARTIAL)
    assert await _daily(engine) == (1, COST)

    conversation = events[0][1]["conversation_id"]
    stored = await rig.client.get(f"/v1/conversations/{conversation}", cookies=session.cookies)
    answer = stored.json()["messages"][-1]
    assert (answer["status"], answer["failure_code"]) == ("failed", "ANSWER_TRUNCATED")
    await rig.ask(session, "And when?", conversation_id=conversation)
    assert "above that you" not in sent[-1]


async def test_open41_pipeline_cut_with_no_visible_text_refunds_the_question_and_bills_the_cost(
    make_rig: Any,  # noqa: F811
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    await _indexed(session_factory, title="Policy")
    model, _ = _model(_stream(finish="length"))
    rig = await make_rig(model=model)
    session = await make_session(await make_user("registered"), department_id=FIN)

    assert _error_of(_events((await rig.ask(session)).text)) == "ANSWER_TRUNCATED"

    await _saved_as_truncated(engine, "")
    assert await _daily(engine) == (0, COST)


@pytest.mark.parametrize(
    ("replies", "content", "searches"),
    [
        (
            [
                _search('{"query": "limit"}', "tool_calls"),
                _stream({"content": PARTIAL}, finish="length"),
            ],
            PARTIAL,
            1,
        ),
        ([_search('{"query": "lim', "length")], "", 0),
        ([_search('{"query": "limit"}', "length")], "", 0),
        ([_stream(finish="length")], "", 0),
    ],
    ids=["cut answer", "cut search arguments", "cut after a whole search request", "no text"],
)
async def test_open41_conversational_cut_output_fails_and_bills_every_call(
    make_rig: Any,  # noqa: F811
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
    replies: list[bytes],
    content: str,
    searches: int,
) -> None:
    await _indexed(session_factory, title="Expense policy")
    model, sent = _model(*replies)
    provider = QueryProvider()
    rig = await make_rig(model=model, provider=provider)
    await _mode(session_factory, "conversational_all")
    session = await make_session(await make_user("registered"), department_id=FIN)

    events = _events((await rig.ask(session, "What is the limit?")).text)

    assert _error_of(events) == "ANSWER_TRUNCATED"
    assert len(sent) == len(replies) and len(provider.texts) == searches
    await _saved_as_truncated(engine, content)
    billed = COST * len(replies)
    assert (await _daily(engine))[1] == billed
    async with engine.connect() as conn:
        spent = (
            await conn.execute(
                select(UsageCounter.count).where(UsageCounter.metric == "ai_cost_micro_usd")
            )
        ).scalar_one()
    assert spent == billed

"""M6-03 tests: the OpenRouter client with the ``search_documents`` tool (CHAT-16 revised, M6-AC04)
and the scripted tool-calling fake. Mock transport only: no network, no key, no paid call. The
exact tool-call format of each candidate model is checked in M6-07's first paid run."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from test_m4_chat_openrouter import KEY, _Body, _delta, _model, _sse

from knowserve_core.chat_contract import SEARCH_DOCUMENTS_PARAMETERS, SEARCH_DOCUMENTS_TOOL
from knowserve_core.chat_interfaces import (
    ChatDelta,
    ChatToolCalls,
    ChatUsage,
    PromptMessage,
    ToolCallRequest,
    ToolSpec,
)
from knowserve_core.chat_model import ScriptedToolChatModel, search_call
from knowserve_core.chat_openrouter import MAX_TOOL_ARGUMENT_CHARS, MAX_TOOL_CALLS

pytestmark = [pytest.mark.m6, pytest.mark.chat]

TOOL = ToolSpec(SEARCH_DOCUMENTS_TOOL, "Search the company documents.", SEARCH_DOCUMENTS_PARAMETERS)
USAGE = {"prompt_tokens": 50, "completion_tokens": 5, "cost": 0.00002}


def _tool_fragment(
    index: int, *, call_id: str | None = None, name: str | None = None, arguments: str | None = None
) -> dict[str, Any]:
    function: dict[str, Any] = {}
    if name is not None:
        function["name"] = name
    if arguments is not None:
        function["arguments"] = arguments
    fragment: dict[str, Any] = {"index": index, "function": function}
    if call_id is not None:
        fragment["id"] = call_id
        fragment["type"] = "function"
    return {"choices": [{"delta": {"tool_calls": [fragment]}, "finish_reason": None}]}


async def _items(events: list[dict[str, Any]], *, messages: Any = None) -> tuple[list[Any], Any]:
    model, seen = _model(lambda r: httpx.Response(200, stream=_Body(_sse(*events))))
    sent = messages or [PromptMessage("user", "question?")]
    items = [item async for item in model.stream(sent, max_tokens=700, tools=[TOOL])]
    return items, json.loads(seen[0].content)


async def test_m6_chat16_the_request_offers_exactly_the_one_tool_in_openai_format() -> None:
    _, body = await _items([_delta("a")])
    assert body["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "search_documents",
                "description": "Search the company documents.",
                "parameters": SEARCH_DOCUMENTS_PARAMETERS,
            },
        }
    ]
    # Everything else is the pipeline's request: fixed model, effort, cap, no temperature.
    assert body["model"] == "openai/gpt-6-luna" and body["reasoning_effort"] == "none"
    assert body["max_tokens"] == 700 and body["provider"] == {"allow_fallbacks": False}
    for forbidden in ("temperature", "tool_choice", "functions", "function_call"):
        assert forbidden not in body


async def test_m6_chat16_tool_calls_and_tool_results_are_sent_in_chat_completions_format() -> None:
    call = ToolCallRequest("call_7", "search_documents", '{"query": "leave"}')
    messages = [
        PromptMessage("system", "rules"),
        PromptMessage("user", "How much leave?"),
        PromptMessage("assistant", "", tool_calls=(call,)),
        PromptMessage("tool", "Search results ...", tool_call_id="call_7"),
    ]
    _, body = await _items([_delta("a")], messages=messages)
    assert body["messages"][2] == {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "call_7",
                "type": "function",
                "function": {"name": "search_documents", "arguments": '{"query": "leave"}'},
            }
        ],
    }
    assert body["messages"][3] == {
        "role": "tool",
        "content": "Search results ...",
        "tool_call_id": "call_7",
    }
    assert body["messages"][1] == {"role": "user", "content": "How much leave?"}


async def test_m6_chat16_streamed_tool_call_fragments_become_one_tool_calls_item_then_usage() -> (
    None
):
    events = [
        _tool_fragment(0, call_id="call_a", name="search_documents", arguments=""),
        _tool_fragment(0, arguments='{"que'),
        _tool_fragment(0, arguments='ry": "leave days"}'),
        {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
        {"choices": [], "usage": USAGE},
    ]
    items, _ = await _items(events)
    assert items == [
        ChatToolCalls((ToolCallRequest("call_a", "search_documents", '{"query": "leave days"}'),)),
        ChatUsage(prompt_tokens=50, completion_tokens=5, reasoning_tokens=0, cost_micro_usd=20),
    ]


async def test_m6_chat16_parallel_calls_are_kept_in_index_order() -> None:
    events = [
        _tool_fragment(1, call_id="call_b", name="other_tool", arguments="{}"),
        _tool_fragment(0, call_id="call_a", name="search_documents", arguments='{"query":"x"}'),
    ]
    items, _ = await _items(events)
    assert items == [
        ChatToolCalls(
            (
                ToolCallRequest("call_a", "search_documents", '{"query":"x"}'),
                ToolCallRequest("call_b", "other_tool", "{}"),
            )
        )
    ]


async def test_m6_chat16_a_call_without_id_gets_one_and_a_repeated_name_is_not_doubled() -> None:
    events = [
        _tool_fragment(0, name="search_documents", arguments='{"query":'),
        _tool_fragment(0, name="search_documents", arguments='"x"}'),
    ]
    items, _ = await _items(events)
    assert items == [
        ChatToolCalls((ToolCallRequest("call_0", "search_documents", '{"query":"x"}'),))
    ]


async def test_m6_chat16_oversized_arguments_become_empty_and_extra_calls_are_dropped() -> None:
    events = [_tool_fragment(0, call_id="c0", name="search_documents", arguments="{")]
    events += [
        _tool_fragment(0, arguments="x" * 1000) for _ in range(MAX_TOOL_ARGUMENT_CHARS // 1000 + 1)
    ]
    events += [
        _tool_fragment(i, call_id=f"c{i}", name="search_documents", arguments="{}")
        for i in range(1, MAX_TOOL_CALLS + 3)
    ]
    items, _ = await _items(events)
    (calls,) = items
    assert isinstance(calls, ChatToolCalls)
    assert len(calls.calls) == MAX_TOOL_CALLS
    assert calls.calls[0].arguments == ""  # parsed as malformed: no search


async def test_m6_chat16_text_streams_as_deltas_alongside_a_tool_call() -> None:
    events = [
        _delta("Let me look."),
        _tool_fragment(0, call_id="c", name="search_documents", arguments='{"query":"q"}'),
    ]
    items, _ = await _items(events)
    assert items[0] == ChatDelta("Let me look.")
    assert isinstance(items[1], ChatToolCalls)


async def test_m6_chat16_without_tools_the_pipeline_request_is_unchanged() -> None:
    model, seen = _model(lambda r: httpx.Response(200, stream=_Body(_sse(_delta("a")))))
    _ = [i async for i in model.stream([PromptMessage("user", "q")], max_tokens=700)]
    body = json.loads(seen[0].content)
    assert "tools" not in body
    assert body["messages"] == [{"role": "user", "content": "q"}]
    assert KEY not in json.dumps(body)


async def test_m6_scripted_fake_plays_one_round_per_call_and_records_the_tools() -> None:
    model = ScriptedToolChatModel([[search_call("leave")], ["The answer ", "[S1]."]])
    first = [
        i async for i in model.stream([PromptMessage("user", "q")], max_tokens=7, tools=[TOOL])
    ]
    second = [
        i async for i in model.stream([PromptMessage("user", "q")], max_tokens=7, tools=[TOOL])
    ]
    third = [i async for i in model.stream([PromptMessage("user", "q")], max_tokens=7)]
    assert isinstance(first[0], ChatToolCalls)
    assert json.loads(first[0].calls[0].arguments) == {"query": "leave"}
    assert [i.text for i in second if isinstance(i, ChatDelta)] == ["The answer ", "[S1]."]
    assert third[:2] == second[:2]  # past the script the last round repeats
    assert model.tools_seen == [(TOOL,), (TOOL,), ()]
    assert (model.calls, model.completed, model.cancelled) == (3, 3, 0)

"""M4-03b tests: the OpenRouter chat model against a mock transport (M4-AC34, CHAT-12, CHAT-16,
MON-02). No network and no key."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from knowserve_core.chat_interfaces import (
    ChatDelta,
    ChatModelError,
    ChatUsage,
    PromptMessage,
)
from knowserve_core.chat_model import FakeChatModel, build_chat_model
from knowserve_core.chat_openrouter import OpenRouterChatModel
from knowserve_core.settings import Settings

pytestmark = [pytest.mark.m4, pytest.mark.chat]

KEY = "sk-or-v1-SECRETSECRETSECRET"
MESSAGES = [PromptMessage("system", "rules PROMPT-TEXT"), PromptMessage("user", "question?")]


def _sse(*events: Any, done: bool = True) -> list[bytes]:
    lines = [b": OPENROUTER PROCESSING\n\n"]
    for event in events:
        lines.append(f"data: {json.dumps(event)}\n\n".encode())
    if done:
        lines.append(b"data: [DONE]\n\n")
    return lines


def _delta(text: str) -> dict[str, Any]:
    return {"choices": [{"delta": {"content": text}, "finish_reason": None}]}


class _Body(httpx.AsyncByteStream):
    def __init__(self, parts: list[bytes], *, hang: bool = False) -> None:
        self.parts = parts
        self.hang = hang
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for part in self.parts:
            yield part
        if self.hang:
            await asyncio.Event().wait()

    async def aclose(self) -> None:
        self.closed = True


def _model(
    handler: Any, *, effort: str = "none"
) -> tuple[OpenRouterChatModel, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    model = OpenRouterChatModel(
        api_key=KEY,
        model="openai/gpt-6-luna",
        reasoning_effort=effort,
        transport=httpx.MockTransport(wrapped),
    )
    return model, seen


async def _collect(model: OpenRouterChatModel) -> list[Any]:
    return [item async for item in model.stream(MESSAGES, max_tokens=700)]


async def test_m4_ac34_stream_order_deltas_then_one_usage() -> None:
    events = [
        _delta("Hel"),
        _delta("lo [S1]"),
        {"choices": [{"delta": {}, "finish_reason": "stop"}]},
        {
            "choices": [],
            "usage": {
                "prompt_tokens": 3600,
                "completion_tokens": 350,
                "completion_tokens_details": {"reasoning_tokens": 0},
                "cost": 0.000535,
            },
        },
    ]
    model, _ = _model(lambda r: httpx.Response(200, stream=_Body(_sse(*events))))
    items = await _collect(model)
    assert items == [
        ChatDelta("Hel"),
        ChatDelta("lo [S1]"),
        ChatUsage(3600, 350, 0, 535),
    ]


async def test_m4_ac34_usage_without_cost_gives_none_and_reasoning_tokens_count() -> None:
    usage = {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "completion_tokens_details": {"reasoning_tokens": 2},
    }
    model, _ = _model(
        lambda r: httpx.Response(200, stream=_Body(_sse(_delta("a"), {"usage": usage})))
    )
    items = await _collect(model)
    assert items[-1] == ChatUsage(10, 5, 2, None)


async def test_m4_ac34_no_usage_in_the_stream_yields_deltas_only() -> None:
    model, _ = _model(lambda r: httpx.Response(200, stream=_Body(_sse(_delta("a")))))
    assert await _collect(model) == [ChatDelta("a")]


async def test_m4_ac34_request_body_has_effort_cap_no_tools_no_temperature() -> None:
    model, seen = _model(lambda r: httpx.Response(200, stream=_Body(_sse(_delta("a")))))
    await _collect(model)
    body = json.loads(seen[0].content)
    assert body["model"] == "openai/gpt-6-luna"
    assert body["reasoning_effort"] == "none"
    assert body["max_tokens"] == 700
    assert body["stream"] is True
    assert body["provider"] == {"allow_fallbacks": False}
    for forbidden in ("temperature", "tools", "tool_choice", "functions", "function_call"):
        assert forbidden not in body
    assert body["messages"][0] == {"role": "system", "content": "rules PROMPT-TEXT"}
    assert str(seen[0].url) == "https://openrouter.ai/api/v1/chat/completions"
    assert seen[0].headers["authorization"] == f"Bearer {KEY}"


async def test_m4_ac34_a_different_configured_effort_reaches_the_body() -> None:
    model, seen = _model(
        lambda r: httpx.Response(200, stream=_Body(_sse(_delta("a")))), effort="low"
    )
    await _collect(model)
    assert json.loads(seen[0].content)["reasoning_effort"] == "low"


async def test_chat12_closing_the_iterator_closes_the_upstream_response() -> None:
    body = _Body(_sse(_delta("one"), _delta("two"), done=False), hang=True)
    model, _ = _model(lambda r: httpx.Response(200, stream=body))
    stream = model.stream(MESSAGES, max_tokens=700)
    assert await anext(stream) == ChatDelta("one")
    await stream.aclose()  # type: ignore[attr-defined]
    assert body.closed


async def test_chat12_cancelling_the_consumer_closes_the_upstream_response() -> None:
    body = _Body(_sse(_delta("one"), done=False), hang=True)
    model, _ = _model(lambda r: httpx.Response(200, stream=body))
    got: list[Any] = []

    async def consume() -> None:
        async for item in model.stream(MESSAGES, max_tokens=700):
            got.append(item)

    task = asyncio.create_task(consume())
    for _ in range(100):
        await asyncio.sleep(0.01)
        if got:
            break
    assert got == [ChatDelta("one")]
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert body.closed


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (400, "provider_client_error"),
        (401, "provider_auth"),
        (402, "provider_payment"),
        (403, "provider_auth"),
        (404, "provider_client_error"),
        (429, "provider_rate_limited"),
        (500, "provider_server_error"),
        (503, "provider_server_error"),
    ],
)
async def test_m4_ac34_http_errors_map_to_chat_model_error_without_text(
    status: int, kind: str
) -> None:
    model, _ = _model(
        lambda r: httpx.Response(status, json={"error": {"message": "echo PROMPT-TEXT question?"}})
    )
    with pytest.raises(ChatModelError) as caught:
        await _collect(model)
    assert caught.value.kind == kind
    assert caught.value.status == status
    assert "PROMPT-TEXT" not in str(caught.value) and "question?" not in str(caught.value)


async def test_m4_ac34_a_timeout_maps_to_provider_timeout() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    model, _ = _model(boom)
    with pytest.raises(ChatModelError) as caught:
        await _collect(model)
    assert caught.value.kind == "provider_timeout"
    assert caught.value.status is None


async def test_m4_ac34_a_connection_failure_maps_to_provider_unreachable() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    model, _ = _model(boom)
    with pytest.raises(ChatModelError) as caught:
        await _collect(model)
    assert caught.value.kind == "provider_unreachable"


async def test_m4_ac34_a_mid_stream_error_chunk_after_deltas_raises() -> None:
    events = [_delta("partial"), {"error": {"code": 500, "message": "echo PROMPT-TEXT"}}]
    model, _ = _model(lambda r: httpx.Response(200, stream=_Body(_sse(*events))))
    seen: list[Any] = []
    with pytest.raises(ChatModelError) as caught:
        async for item in model.stream(MESSAGES, max_tokens=700):
            seen.append(item)
    assert seen == [ChatDelta("partial")]
    assert caught.value.kind == "provider_stream_error"
    assert "PROMPT-TEXT" not in str(caught.value)


async def test_m4_ac34_finish_reason_error_raises() -> None:
    chunk = {"choices": [{"delta": {"content": ""}, "finish_reason": "error"}]}
    model, _ = _model(lambda r: httpx.Response(200, stream=_Body(_sse(chunk))))
    with pytest.raises(ChatModelError) as caught:
        await _collect(model)
    assert caught.value.kind == "provider_stream_error"


async def test_m4_ac34_malformed_json_in_the_stream_raises_bad_stream() -> None:
    model, _ = _model(lambda r: httpx.Response(200, stream=_Body([b"data: {not json\n\n"])))
    with pytest.raises(ChatModelError) as caught:
        await _collect(model)
    assert caught.value.kind == "provider_bad_stream"


async def test_sec18_no_key_or_prompt_text_in_any_log(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    ok, _ = _model(lambda r: httpx.Response(200, stream=_Body(_sse(_delta("a")))))
    await _collect(ok)
    bad, _ = _model(lambda r: httpx.Response(401, json={"error": {"message": "bad key"}}))
    with pytest.raises(ChatModelError):
        await _collect(bad)
    text = "\n".join(
        f"{r.getMessage()} {r.args!r} {r.__dict__.get('exc_text')}" for r in caplog.records
    )
    assert KEY not in text
    assert "SECRETSECRET" not in text
    assert "PROMPT-TEXT" not in text
    assert "kind=provider_auth" in text


def test_sec18_repr_does_not_show_the_key() -> None:
    model = OpenRouterChatModel(api_key=KEY, model="openai/gpt-6-luna")
    assert KEY not in repr(model)


def test_m4_ac34_an_empty_key_is_refused() -> None:
    with pytest.raises(ValueError):
        OpenRouterChatModel(api_key="", model="openai/gpt-6-luna")


def _settings(**overrides: Any) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        **overrides,
    )


def test_m4_ac25_build_chat_model_builds_openrouter_with_a_key() -> None:
    model = build_chat_model(
        _settings(llm_provider="openrouter", openrouter_api_key=SecretStr(KEY))
    )
    assert isinstance(model, OpenRouterChatModel)


def test_m4_ac25_build_chat_model_requires_the_key_for_openrouter() -> None:
    with pytest.raises(RuntimeError, match="KS_OPENROUTER_API_KEY"):
        build_chat_model(_settings(llm_provider="openrouter"))


def test_m4_ac25_build_chat_model_still_builds_the_fake_outside_production() -> None:
    assert isinstance(build_chat_model(_settings(llm_provider="fake")), FakeChatModel)


def test_m4_ex3_r4_model_text_loses_nul_and_lone_surrogates() -> None:
    """PostgreSQL text cannot hold NUL or a lone surrogate, and the failed save would quote the
    answer in the driver error. Valid text, Hebrew included, is unchanged."""
    from knowserve_core.chat_openrouter import clean_model_text

    assert clean_model_text("a\x00b") == "ab"
    assert clean_model_text("x\ud800y") == "x?y"
    assert clean_model_text("\u05e9\u05dc\u05d5\u05dd [S1]") == "\u05e9\u05dc\u05d5\u05dd [S1]"
    assert clean_model_text("\x00") == ""


async def test_open41_a_length_stop_yields_text_and_usage_then_raises() -> None:
    usage = {"prompt_tokens": 10, "completion_tokens": 700, "cost": 0.0004}
    events = [
        _delta("Half an ans"),
        {"choices": [{"delta": {}, "finish_reason": "length"}]},
        {"choices": [], "usage": usage},
    ]
    model, _ = _model(lambda r: httpx.Response(200, stream=_Body(_sse(*events))))
    items: list[Any] = []
    with pytest.raises(ChatModelError) as raised:
        async for item in model.stream(MESSAGES, max_tokens=700):
            items.append(item)
    assert raised.value.kind == "provider_length_limit"
    assert items == [ChatDelta("Half an ans"), ChatUsage(10, 700, 0, 400)]

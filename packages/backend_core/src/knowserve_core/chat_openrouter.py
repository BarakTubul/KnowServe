"""The OpenRouter chat model (M4-03b; ADR 0013, plan 12.3, F17).

A thin httpx streaming client for the OpenRouter chat completions API behind the ``ChatModel``
protocol. It sends no temperature, and a fixed model and reasoning effort from configuration. The
pipeline passes no tools, so its request carries none. The conversational design (M6-03, CHAT-16)
passes the one ``search_documents`` tool in the OpenAI chat-completions ``tools`` format; the
streamed ``tool_calls`` fragments are joined by index and yielded as one ``ChatToolCalls`` before
the usage. The exact tool-call format per candidate model is checked in M6-07's first paid run.
Closing the iterator or cancelling the consuming task closes the response, which closes the
upstream connection (CHAT-12). The first-token and total timeouts belong
to the caller. Errors carry a class name and a status, never prompt or answer text. The API key
travels only in the Authorization header and is never logged.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Sequence
from typing import Any

import httpx

from .chat_interfaces import (
    ChatDelta,
    ChatModelError,
    ChatStreamItem,
    ChatToolCalls,
    ChatUsage,
    PromptMessage,
    ToolCallRequest,
    ToolSpec,
)

logger = logging.getLogger("knowserve.chat_openrouter")

# Safety bounds only. The caller's first-token and total timeouts are the real limits.
_TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=10.0, pool=10.0)

# Bounds on what a stream may ask for: more calls than this, or longer arguments, are a broken or
# hostile stream. A call over the argument bound keeps an empty argument text, which the caller
# parses as malformed (no search).
MAX_TOOL_CALLS = 8
MAX_TOOL_ARGUMENT_CHARS = 8000


def _error_for_status(status: int) -> ChatModelError:
    if status in (401, 403):
        return ChatModelError("provider_auth", status)
    if status == 402:
        return ChatModelError("provider_payment", status)
    if status == 429:
        return ChatModelError("provider_rate_limited", status)
    if 400 <= status < 500:
        return ChatModelError("provider_client_error", status)
    return ChatModelError("provider_server_error", status)


def _int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def parse_usage(raw: dict[str, Any]) -> ChatUsage:
    """A usage object as OpenRouter reports it. The cost is dollars in the response and becomes
    micro-dollars. A missing or invalid cost is ``None`` (the caller falls back to price keys)."""
    details = raw.get("completion_tokens_details")
    reasoning = _int(details.get("reasoning_tokens")) if isinstance(details, dict) else 0
    cost = raw.get("cost")
    cost_micro: int | None = None
    if isinstance(cost, int | float) and not isinstance(cost, bool) and cost >= 0:
        cost_micro = round(float(cost) * 1_000_000)
    return ChatUsage(
        prompt_tokens=_int(raw.get("prompt_tokens")),
        completion_tokens=_int(raw.get("completion_tokens")),
        reasoning_tokens=reasoning,
        cost_micro_usd=cost_micro,
    )


class OpenRouterChatModel:
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str = "https://openrouter.ai/api/v1",
        reasoning_effort: str = "none",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("an OpenRouter API key is required")
        self._api_key = api_key
        self._model = model
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._effort = reasoning_effort
        self._transport = transport

    def __repr__(self) -> str:  # never show the key
        return f"OpenRouterChatModel(model={self._model!r})"

    def request_body(
        self,
        messages: Sequence[PromptMessage],
        max_tokens: int,
        tools: Sequence[ToolSpec] = (),
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": [_message(m) for m in messages],
            "stream": True,
            "stream_options": {"include_usage": True},
            "max_tokens": max_tokens,
            "reasoning_effort": self._effort,
            "provider": {"allow_fallbacks": False},
        }
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in tools
            ]
        return body

    def stream(
        self,
        messages: Sequence[PromptMessage],
        *,
        max_tokens: int,
        tools: Sequence[ToolSpec] = (),
    ) -> AsyncIterator[ChatStreamItem]:
        return self._run(self.request_body(messages, max_tokens, tools))

    async def _run(self, body: dict[str, Any]) -> AsyncIterator[ChatStreamItem]:
        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}
        usage: ChatUsage | None = None
        calls = _ToolCallCollector()
        truncated = False
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT, transport=self._transport) as client:
                async with client.stream("POST", self._url, json=body, headers=headers) as resp:
                    if resp.status_code != 200:
                        raise _error_for_status(resp.status_code)
                    async for line in resp.aiter_lines():
                        data = _data_of(line)
                        if data is None:
                            continue
                        if data == "[DONE]":
                            break
                        chunk = _load(data)
                        if "error" in chunk:
                            raise ChatModelError("provider_stream_error")
                        raw_usage = chunk.get("usage")
                        if isinstance(raw_usage, dict):
                            usage = parse_usage(raw_usage)
                        for choice in chunk.get("choices") or ():
                            if not isinstance(choice, dict):
                                continue
                            if choice.get("finish_reason") == "error":
                                raise ChatModelError("provider_stream_error")
                            if choice.get("finish_reason") == "length":
                                truncated = True
                            delta = choice.get("delta")
                            if isinstance(delta, dict):
                                calls.add(delta.get("tool_calls"))
                            text = delta.get("content") if isinstance(delta, dict) else None
                            if isinstance(text, str):
                                text = clean_model_text(text)
                            if isinstance(text, str) and text:
                                yield ChatDelta(text)
        except ChatModelError as exc:
            logger.warning("chat model failed kind=%s status=%s", exc.kind, exc.status)
            raise
        except httpx.TimeoutException as exc:
            logger.warning("chat model failed kind=provider_timeout")
            raise ChatModelError("provider_timeout") from exc
        except httpx.HTTPError as exc:
            logger.warning("chat model failed kind=provider_unreachable")
            raise ChatModelError("provider_unreachable") from exc
        requested = calls.result()
        if requested:
            yield ChatToolCalls(requested)
        if usage is not None:
            yield usage
        if truncated:
            # Raised last, so the caller already holds the text and the usage it must bill.
            raise ChatModelError("provider_length_limit")


def _message(message: PromptMessage) -> dict[str, Any]:
    """One prompt message in the chat-completions format. Only an assistant message that asked
    for tools carries ``tool_calls``, and only a ``tool`` message carries ``tool_call_id``."""
    out: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_calls:
        out["content"] = message.content or None
        out["tool_calls"] = [
            {
                "id": call.call_id,
                "type": "function",
                "function": {"name": call.name, "arguments": call.arguments},
            }
            for call in message.tool_calls
        ]
    if message.tool_call_id is not None:
        out["tool_call_id"] = message.tool_call_id
    return out


class _ToolCallCollector:
    """Joins the streamed ``tool_calls`` fragments by their ``index``: the first fragment of a call
    carries its id and name, the following ones pieces of the JSON argument text."""

    def __init__(self) -> None:
        self._calls: dict[int, dict[str, str]] = {}
        self._too_long: set[int] = set()

    def add(self, fragments: object) -> None:
        if not isinstance(fragments, list):
            return
        for position, fragment in enumerate(fragments):
            if not isinstance(fragment, dict):
                continue
            index = fragment.get("index", position)
            if not isinstance(index, int) or isinstance(index, bool) or index < 0:
                continue
            if index not in self._calls:
                if len(self._calls) >= MAX_TOOL_CALLS:
                    continue
                self._calls[index] = {"id": "", "name": "", "arguments": ""}
            call = self._calls[index]
            call_id = fragment.get("id")
            if isinstance(call_id, str) and call_id and not call["id"]:
                call["id"] = call_id[:200]
            function = fragment.get("function")
            if not isinstance(function, dict):
                continue
            name = function.get("name")
            if isinstance(name, str) and name and not call["name"]:
                call["name"] = name[:200]
            piece = function.get("arguments")
            if isinstance(piece, str) and index not in self._too_long:
                call["arguments"] += piece
                if len(call["arguments"]) > MAX_TOOL_ARGUMENT_CHARS:
                    call["arguments"] = ""
                    self._too_long.add(index)

    def result(self) -> tuple[ToolCallRequest, ...]:
        return tuple(
            ToolCallRequest(
                call_id=call["id"] or f"call_{index}",
                name=call["name"],
                arguments=call["arguments"],
            )
            for index, call in sorted(self._calls.items())
        )


def _data_of(line: str) -> str | None:
    """The payload of an SSE ``data:`` line. Comments (``: OPENROUTER PROCESSING``), blank lines
    and other fields give ``None``."""
    if not line.startswith("data:"):
        return None
    return line[5:].strip() or None


def clean_model_text(text: str) -> str:
    """Drop what PostgreSQL text cannot store: NUL and lone UTF-16 surrogates (valid in JSON,
    invalid in UTF-8). Left in, they make the message save fail."""
    text = text.replace("\x00", "")
    if any("\ud800" <= ch <= "\udfff" for ch in text):
        text = text.encode("utf-8", "replace").decode("utf-8")  # each lone surrogate becomes "?"
    return text


def _load(data: str) -> dict[str, Any]:
    try:
        value = json.loads(data)
    except ValueError as exc:
        raise ChatModelError("provider_bad_stream") from exc
    if not isinstance(value, dict):
        raise ChatModelError("provider_bad_stream")
    return value

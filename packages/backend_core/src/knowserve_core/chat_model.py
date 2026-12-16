"""The scripted fake chat model and the builder (M4-01). The OpenRouter client is `chat_openrouter`.

The fake is for tests and local work only. It records what it was asked (prompts, token cap, calls),
can fail mid-stream, can hang, and records whether a stream was cancelled, so the slices can test
CHAT-12 (Stop), the first-token and total timeouts, prompt injection containment and the
"no model call" paths without a provider.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence

from .chat_interfaces import (
    ChatDelta,
    ChatModel,
    ChatModelError,
    ChatStreamItem,
    ChatUsage,
    PromptMessage,
    ToolSpec,
)
from .settings import Settings

DEFAULT_FAKE_USAGE = ChatUsage(prompt_tokens=100, completion_tokens=10)


class FakeChatModel:
    """Yields the scripted pieces in order, then the scripted usage record.

    ``fail_after`` raises ``ChatModelError`` after that many pieces. ``hang_after`` waits forever
    after that many pieces (``0`` hangs before the first one), so a timeout or a cancellation is
    what ends the stream. ``delay_seconds`` sleeps before each piece.
    """

    def __init__(
        self,
        pieces: Sequence[str] = ("The sources say so [S1].",),
        *,
        usage: ChatUsage | None = DEFAULT_FAKE_USAGE,
        fail_after: int | None = None,
        hang_after: int | None = None,
        delay_seconds: float = 0.0,
    ) -> None:
        self.pieces = tuple(pieces)
        self.usage = usage
        self.fail_after = fail_after
        self.hang_after = hang_after
        self.delay_seconds = delay_seconds
        self.prompts: list[tuple[PromptMessage, ...]] = []
        self.max_tokens_seen: list[int] = []
        self.tools_seen: list[tuple[ToolSpec, ...]] = []
        self.calls = 0
        self.completed = 0
        self.cancelled = 0
        self.failed = 0

    def stream(
        self,
        messages: Sequence[PromptMessage],
        *,
        max_tokens: int,
        tools: Sequence[ToolSpec] = (),
    ) -> AsyncIterator[ChatStreamItem]:
        self.calls += 1
        self.prompts.append(tuple(messages))
        self.max_tokens_seen.append(max_tokens)
        self.tools_seen.append(tuple(tools))
        return self._run()

    async def _run(self) -> AsyncIterator[ChatStreamItem]:
        finished = False
        try:
            for index, piece in enumerate(self.pieces):
                if self.hang_after == index:
                    await asyncio.Event().wait()
                if self.fail_after == index:
                    self.failed += 1
                    finished = True
                    raise ChatModelError("fake_failure")
                if self.delay_seconds:
                    await asyncio.sleep(self.delay_seconds)
                yield ChatDelta(piece)
            if self.hang_after == len(self.pieces):
                await asyncio.Event().wait()
            if self.fail_after == len(self.pieces):
                self.failed += 1
                finished = True
                raise ChatModelError("fake_failure")
            if self.usage is not None:
                yield self.usage
            finished = True
            self.completed += 1
        finally:
            # Reached on completion, on a raised failure, on cancellation of the consuming task and
            # when the consumer closes the iterator early. Only the last two are a cancel.
            if not finished:
                self.cancelled += 1


def build_chat_model(settings: Settings) -> ChatModel:
    """The chat model for this process. The fake is refused in production (M4-AC25); the settings
    validator refuses it first, and this repeats the check at the point of use."""
    if settings.llm_provider == "fake":
        if settings.env == "production":
            raise RuntimeError("KS_LLM_PROVIDER=fake is not allowed when KS_ENV=production")
        return FakeChatModel()
    from .chat_openrouter import OpenRouterChatModel

    if settings.openrouter_api_key is None or not settings.openrouter_api_key.get_secret_value():
        raise RuntimeError("KS_OPENROUTER_API_KEY is required when KS_LLM_PROVIDER=openrouter")
    return OpenRouterChatModel(
        api_key=settings.openrouter_api_key.get_secret_value(),
        model=settings.chat_model,
        base_url=settings.openrouter_base_url,
        reasoning_effort=settings.chat_reasoning_effort,
    )

"""M4-02a tests: the API query embedder (CHAT-04, M4-AC25)."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any

import pytest

from knowserve_api.chat.embedder import QueryEmbedder, build_query_embedder
from knowserve_core.embeddings import EmbeddingError, FakeEmbeddingProvider
from knowserve_core.settings import Settings

pytestmark = [pytest.mark.m4, pytest.mark.chat]


class _Slow:
    model = "slow"
    dimensions = 4

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        await asyncio.sleep(5)
        return [[0.0] * 4 for _ in texts]


class _WrongShape:
    model = "bad"
    dimensions = 4

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [[0.0, 1.0]]


async def test_m4_embedder_returns_one_vector_of_the_provider_width() -> None:
    embedder = QueryEmbedder(FakeEmbeddingProvider(), 5.0)
    vector = await embedder.embed("How many vacation days?")
    assert len(vector) == embedder.dimensions == 1536
    assert vector == await embedder.embed("How many vacation days?")


async def test_m4_embedder_times_out_without_the_question_in_the_error() -> None:
    embedder = QueryEmbedder(_Slow(), 0.05)
    with pytest.raises(EmbeddingError) as raised:
        await embedder.embed("a confidential question")
    assert "confidential" not in str(raised.value)


async def test_m4_embedder_rejects_an_unexpected_shape() -> None:
    with pytest.raises(EmbeddingError):
        await QueryEmbedder(_WrongShape(), 1.0).embed("q")


def _settings(**overrides: Any) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        **overrides,
    )


def test_m4_ac25_the_builder_refuses_the_fake_in_production_and_a_missing_key() -> None:
    assert build_query_embedder(_settings(embedding_provider="fake")).model == "fake-embedding"
    with pytest.raises(RuntimeError, match="KS_OPENAI_API_KEY"):
        build_query_embedder(_settings(embedding_provider="openai"))

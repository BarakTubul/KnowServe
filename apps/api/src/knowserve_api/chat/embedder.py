"""The query embedder of the chat route (M4-02a, CHAT-04).

The API embeds one question per request with the same provider the Worker used for the documents
(``KS_EMBEDDING_*``). The call is bounded by ``KS_EMBEDDING_TIMEOUT_SECONDS``. Any failure becomes
``EmbeddingError`` with no question text in it, and the stream route turns it into the
``RETRIEVAL_FAILED`` event and a refund.
"""

from __future__ import annotations

import asyncio

from knowserve_core.embeddings import EmbeddingError, EmbeddingProvider, build_embedding_provider
from knowserve_core.settings import Settings


class QueryEmbedder:
    def __init__(self, provider: EmbeddingProvider, timeout_seconds: float) -> None:
        self._provider = provider
        self._timeout = timeout_seconds

    @property
    def model(self) -> str:
        return self._provider.model

    @property
    def dimensions(self) -> int:
        return self._provider.dimensions

    async def embed(self, question: str) -> list[float]:
        return (await self.embed_many([question]))[0]

    async def embed_many(self, questions: list[str]) -> list[list[float]]:
        """Several queries in one provider request, in order."""
        try:
            vectors = await asyncio.wait_for(self._provider.embed(questions), self._timeout)
        except TimeoutError:
            raise EmbeddingError("query embedding timed out") from None
        if len(vectors) != len(questions) or any(
            len(v) != self._provider.dimensions for v in vectors
        ):
            raise EmbeddingError("query embedding has an unexpected shape")
        return vectors


def build_query_embedder(settings: Settings) -> QueryEmbedder:
    key = settings.openai_api_key.get_secret_value() if settings.openai_api_key else None
    provider = build_embedding_provider(
        settings.embedding_provider,
        settings.env,
        model=settings.embedding_model,
        dimensions=settings.embedding_dimensions,
        api_key=key,
        batch_size=settings.embedding_batch_size,
        timeout_seconds=settings.embedding_timeout_seconds,
    )
    return QueryEmbedder(provider, settings.embedding_timeout_seconds)

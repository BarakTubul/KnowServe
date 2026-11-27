"""An offline stand-in embedder for exercising the benchmark pipeline (M4-06c).

``FakeEmbeddingProvider`` gives hash vectors with near-zero similarity between any two texts, so a
run with it retrieves nothing. This one hashes words onto the axes of a unit vector (a hashed bag of
words), so related texts share similarity and the sweep, the metrics and the report show non-trivial
numbers in tests and dry runs. It is lexical and crude. Its numbers say nothing about
``text-embedding-3-small`` and are never a baseline.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence

from knowserve_core.embeddings import FakeEmbeddingProvider
from knowserve_core.ingestion_contract import EMBEDDING_DIMENSIONS

_WORD = re.compile(r"[a-z0-9]+")
_STOP = frozenset("the a an of to in is are for and or on at by with be as it this that".split())


class LexicalFakeEmbeddingProvider(FakeEmbeddingProvider):
    model = "fake-lexical"

    def __init__(self, dimensions: int = EMBEDDING_DIMENSIONS) -> None:
        super().__init__(dimensions)

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        for word in _WORD.findall(text.lower()):
            if word in _STOP:
                continue
            axis = int.from_bytes(hashlib.sha256(word.encode()).digest()[:4], "big")
            vector[axis % self.dimensions] += 1.0
        norm = math.sqrt(sum(v * v for v in vector))
        if norm == 0.0:
            return super()._vector(text)
        return [v / norm for v in vector]


def provider_names() -> Sequence[str]:
    return ("fake", "fake-lexical", "openai")

"""Merging the results of one search run in two languages (conversational design only).

Each list already passed the authorized retriever with the same scope and threshold, best first.
The original query's results are all kept, in order, so the translation can never push one out.
The translated query adds at most ``TRANSLATED_EXTRA`` passages that are not already there.

Scores of a Hebrew and an English query are not comparable, so the two lists are not ranked
against each other (development runs, 2026-12-24: every merge into ``top_k`` places lost a needed
passage).
"""

from __future__ import annotations

from collections.abc import Sequence

from knowserve_core.chat_interfaces import RetrievedChunk

TRANSLATED_EXTRA = 2


def merge_bilingual(
    original: Sequence[RetrievedChunk], translated: Sequence[RetrievedChunk]
) -> list[RetrievedChunk]:
    seen = {c.chunk_id for c in original}
    extra = [c for c in translated if c.chunk_id not in seen]
    return [*original, *extra[:TRANSLATED_EXTRA]]

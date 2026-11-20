"""Metric functions (M4-06a, EVAL-02, EVAL-04). Pure, no database.

References are strings chosen by the caller and stable across re-chunking: a document key
(``fin-travel``) for document level, ``fin-travel#2`` (key and page) for page level.

Definitions, fixed here so layer B reuses them:

- ``recall_at_k``: relevant references found in the first k results, divided by the number of
  relevant references. ``None`` when nothing is relevant (an unanswerable question has no recall).
- ``precision_at_k``: relevant results among the first k, divided by the number of results in those
  k. The retrieval threshold can return fewer than k, and dividing by k would score a strict
  threshold as imprecise. No results gives 0.0.
- ``mrr``: 1 / rank of the first relevant result, 0.0 when none is relevant. Duplicates of one
  reference (several chunks of a page) count as separate ranks, as retrieved.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence


def recall_at_k(relevant: Collection[str], retrieved: Sequence[str], k: int) -> float | None:
    if k < 1:
        raise ValueError("k must be at least 1")
    wanted = set(relevant)
    if not wanted:
        return None
    return len(wanted & set(retrieved[:k])) / len(wanted)


def precision_at_k(relevant: Collection[str], retrieved: Sequence[str], k: int) -> float:
    if k < 1:
        raise ValueError("k must be at least 1")
    top = retrieved[:k]
    if not top:
        return 0.0
    wanted = set(relevant)
    return sum(1 for ref in top if ref in wanted) / len(top)


def reciprocal_rank(relevant: Collection[str], retrieved: Sequence[str]) -> float:
    wanted = set(relevant)
    for rank, ref in enumerate(retrieved, start=1):
        if ref in wanted:
            return 1.0 / rank
    return 0.0


def mean(values: Iterable[float | None]) -> float | None:
    """Mean of the defined values; ``None`` when there are none."""
    defined = [v for v in values if v is not None]
    return sum(defined) / len(defined) if defined else None


def unanswerable_with_chunks_share(retrieved_counts: Sequence[int]) -> float | None:
    """Of the unanswerable questions, the share that still returned at least one chunk.

    ``retrieved_counts`` holds the number of chunks returned for each unanswerable question. Lower
    is better. ``None`` when the set has no unanswerable question."""
    if not retrieved_counts:
        return None
    return sum(1 for n in retrieved_counts if n > 0) / len(retrieved_counts)


def citation_validity(cited: Sequence[str], valid: Collection[str]) -> float | None:
    """Share of citations that point at something the answer was allowed to cite (a chunk or a page
    that was retrieved for this turn and is permitted). ``None`` when nothing was cited. This is the
    deterministic existence-and-authorization check (EVAL-04), not a claim that the text supports
    the answer."""
    if not cited:
        return None
    ok = set(valid)
    return sum(1 for ref in cited if ref in ok) / len(cited)


def leaked_citations(cited: Iterable[str], forbidden: Collection[str]) -> list[str]:
    """Cited references that belong to a forbidden document, in citation order, without repeats."""
    seen: list[str] = []
    bad = set(forbidden)
    for ref in cited:
        if ref in bad and ref not in seen:
            seen.append(ref)
    return seen

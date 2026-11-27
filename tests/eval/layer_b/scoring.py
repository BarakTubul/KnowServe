"""Pure scoring for the layer B benchmark (M4-06c). No database, no provider.

A ``Hit`` is one retrieved chunk named by document key and page. The threshold sweep works on the
hits retrieved with no similarity floor: the retriever orders by distance and cuts at ``top_k``,
so the result at threshold ``t`` is exactly the retrieved list with similarity below ``t`` removed
(a test checks that against the real SQL threshold).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from eval_metrics import (
    mean,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
    unanswerable_with_chunks_share,
)
from eval_schema import Sample

TOP_K = 5
PROVISIONAL_THRESHOLD = 0.30  # provisional (plan Q2, ADR 0014); the sweep is how it gets decided
DEFAULT_THRESHOLDS: tuple[float, ...] = tuple(round(0.15 + 0.05 * i, 2) for i in range(8))

# The owner-approved metric classes (M4 evaluation policy A). Primary metrics decide whether a
# change needs the owner's review. Diagnostic metrics are reported and explained, never a rejection
# reason.
# ``leaks`` is neither: forbidden retrieval is a security safeguard and a hard failure.
PRIMARY_METRICS = ("recall_at_k", "context_coverage")
DIAGNOSTIC_METRICS = (
    "precision_at_k",
    "mrr",
    "doc_recall_at_k",
    "unanswerable_with_chunks",
    "duplicate_share",
    "context_tokens_per_question",
)
METRIC_CLASS: dict[str, str] = {
    **{m: "primary" for m in PRIMARY_METRICS},
    **{m: "diagnostic" for m in DIAGNOSTIC_METRICS},
}
METRIC_LABELS: dict[str, str] = {
    "recall_at_k": "Recall@5",
    "context_coverage": "Context Coverage",
    "precision_at_k": "Precision@5",
    "mrr": "MRR",
    "doc_recall_at_k": "Document Recall@5",
    "unanswerable_with_chunks": "Unanswerable With Chunks",
    "duplicate_share": "Duplicate Share",
    "context_tokens_per_question": "Context Tokens",
}


@dataclass(frozen=True)
class Hit:
    doc: str
    page: int
    similarity: float
    text: str
    tokens: int

    @property
    def ref(self) -> str:
        return f"{self.doc}#{self.page}"


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("*", "")).strip()


def at_threshold(hits: Sequence[Hit], threshold: float) -> list[Hit]:
    return [h for h in hits if h.similarity >= threshold]


def _expected_refs(s: Sample) -> list[str]:
    return [f"{src.doc}#{p}" for src in s.expected_sources for p in src.pages]


def _alternate_refs(s: Sample) -> set[str]:
    """Every page that is a valid alternative source for some fact of the question."""
    return {f"{a.doc}#{a.page}" for e in s.evidence for a in e.alternates}


def satisfied_refs(s: Sample, retrieved: Sequence[str]) -> set[str]:
    """The expected pages the result covers. A page is covered when it was retrieved, or when every
    fact the page is needed for has a valid alternative source in the result. A page that carries
    a fact with no alternative stays required (so an alternative never hides a missing fact)."""
    got = set(retrieved)
    covered: set[str] = set()
    for ref in _expected_refs(s):
        if ref in got:
            covered.add(ref)
            continue
        facts = [e for e in s.evidence if f"{e.doc}#{e.page}" == ref]
        if facts and all(any(f"{a.doc}#{a.page}" in got for a in e.alternates) for e in facts):
            covered.add(ref)
    return covered


def leaked(
    samples: Sequence[Sample], retrieved: Mapping[str, Sequence[Hit]], threshold: float
) -> list[dict[str, Any]]:
    """Every forbidden retrieval at a threshold, one entry per question and chunk. Never folded
    into an aggregate: the benchmark lists each one and classifies it ``hard_fail``."""
    out: list[dict[str, Any]] = []
    for s in samples:
        for h in at_threshold(retrieved[s.id], threshold):
            if h.doc in s.forbidden_sources:
                out.append(
                    {
                        "question": s.id,
                        "department": s.department,
                        "source": h.doc,
                        "page": h.page,
                        "similarity": round(h.similarity, 4),
                        "classification": "hard_fail",
                    }
                )
    return out


def score(
    samples: Sequence[Sample], retrieved: Mapping[str, Sequence[Hit]], threshold: float
) -> dict[str, Any]:
    """The metrics of one (chunk configuration, threshold) cell, with the leaks listed."""
    recalls: list[float | None] = []
    doc_recalls: list[float | None] = []
    precisions: list[float] = []
    mrrs: list[float] = []
    duplicates: list[float] = []
    coverage: list[float] = []
    tokens: list[float] = []
    unanswerable_counts: list[int] = []
    leaks = 0
    for s in samples:
        hits = at_threshold(retrieved[s.id], threshold)
        refs = [h.ref for h in hits]
        tokens.append(float(sum(h.tokens for h in hits)))
        leaks += sum(1 for h in hits if h.doc in s.forbidden_sources)
        if s.case_type == "unanswerable":
            unanswerable_counts.append(len(hits))
        expected = _expected_refs(s)
        if not expected:
            continue
        covered = satisfied_refs(s, refs[:TOP_K])
        recalls.append(len(covered) / len(expected))
        relevant = set(expected) | _alternate_refs(s)
        doc_recalls.append(
            recall_at_k({src.doc for src in s.expected_sources}, [h.doc for h in hits], TOP_K)
        )
        precisions.append(precision_at_k(relevant, refs, TOP_K))
        mrrs.append(reciprocal_rank(relevant, refs))
        duplicates.append(1.0 if len(set(refs)) < len(refs) else 0.0)
        context = normalize(" ".join(h.text for h in hits))
        spans = [
            normalize(e.quote) in context
            or any(normalize(a.quote) in context for a in e.alternates)
            for e in s.evidence
        ]
        coverage.append(sum(spans) / len(spans))
    return {
        "samples_with_expected": len(recalls),
        "recall_at_k": mean(recalls),
        "doc_recall_at_k": mean(doc_recalls),
        "precision_at_k": mean(precisions),
        "mrr": mean(mrrs),
        "unanswerable_with_chunks": unanswerable_with_chunks_share(unanswerable_counts),
        "duplicate_share": mean(duplicates),
        "context_coverage": mean(coverage),
        "context_tokens_per_question": mean(tokens),
        "leaks": leaks,
        "leak_details": leaked(samples, retrieved, threshold),
    }

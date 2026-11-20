"""M4-AC22, EVAL-02, EVAL-04: the metric functions on hand-computed fixtures."""

from __future__ import annotations

import pytest
from eval_metrics import (
    citation_validity,
    leaked_citations,
    mean,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
    unanswerable_with_chunks_share,
)

pytestmark = [pytest.mark.m4, pytest.mark.eval]

# Two relevant references (A, B). The ranking is X A Y B Z.
RELEVANT = {"A", "B"}
RANKED = ["X", "A", "Y", "B", "Z"]


@pytest.mark.parametrize(("k", "expected"), [(1, 0.0), (2, 0.5), (3, 0.5), (4, 1.0), (5, 1.0)])
def test_eval_02_recall_at_k(k: int, expected: float) -> None:
    assert recall_at_k(RELEVANT, RANKED, k) == expected


@pytest.mark.parametrize(
    ("k", "expected"), [(1, 0.0), (2, 0.5), (3, 1 / 3), (4, 0.5), (5, 0.4), (10, 0.4)]
)
def test_eval_02_precision_at_k_divides_by_the_results_in_the_top_k(
    k: int, expected: float
) -> None:
    assert precision_at_k(RELEVANT, RANKED, k) == pytest.approx(expected)


def test_eval_02_precision_with_fewer_results_than_k_uses_the_returned_count() -> None:
    assert precision_at_k({"A"}, ["A", "Q"], 5) == 0.5
    assert precision_at_k({"A"}, [], 5) == 0.0


def test_eval_02_recall_is_undefined_when_nothing_is_relevant() -> None:
    assert recall_at_k(set(), RANKED, 5) is None


def test_eval_02_reciprocal_rank() -> None:
    assert reciprocal_rank(RELEVANT, RANKED) == 0.5
    assert reciprocal_rank({"B"}, RANKED) == 0.25
    assert reciprocal_rank({"Z"}, ["Z"]) == 1.0
    assert reciprocal_rank({"Q"}, RANKED) == 0.0
    assert reciprocal_rank(RELEVANT, []) == 0.0


def test_eval_02_a_page_retrieved_twice_counts_twice_in_precision_and_once_in_recall() -> None:
    ranked = ["A", "A", "B"]
    assert recall_at_k(RELEVANT, ranked, 3) == 1.0
    assert precision_at_k(RELEVANT, ranked, 3) == 1.0
    assert precision_at_k({"A", "B"}, ["A", "A", "Q"], 3) == pytest.approx(2 / 3)


def test_eval_02_k_must_be_positive() -> None:
    with pytest.raises(ValueError):
        recall_at_k(RELEVANT, RANKED, 0)
    with pytest.raises(ValueError):
        precision_at_k(RELEVANT, RANKED, 0)


def test_eval_02_mean_skips_undefined_values() -> None:
    assert mean([1.0, None, 0.5]) == 0.75
    assert mean([None, None]) is None
    assert mean([]) is None


def test_eval_02_unanswerable_questions_that_still_return_chunks() -> None:
    # Four unanswerable questions returned 0, 2, 0 and 1 chunks: two of four returned something.
    assert unanswerable_with_chunks_share([0, 2, 0, 1]) == 0.5
    assert unanswerable_with_chunks_share([0, 0]) == 0.0
    assert unanswerable_with_chunks_share([3]) == 1.0
    assert unanswerable_with_chunks_share([]) is None


def test_eval_04_citation_validity_is_the_share_that_points_at_an_allowed_source() -> None:
    valid = {"fin#1", "fin#2", "hr#1"}
    assert citation_validity(["fin#1", "hr#1", "fin#2", "legal#1"], valid) == 0.75
    assert citation_validity(["x#1"], valid) == 0.0
    assert citation_validity([], valid) is None


def test_eval_04_leaked_citations_lists_each_forbidden_reference_once_in_order() -> None:
    forbidden = {"legal#1", "legal#2"}
    cited = ["fin#1", "legal#2", "legal#1", "legal#2"]
    assert leaked_citations(cited, forbidden) == ["legal#2", "legal#1"]
    assert leaked_citations(["fin#1"], forbidden) == []

"""The bilingual merge of the conversational search (M6-AC23). Pure function, no database."""

from __future__ import annotations

import uuid

import pytest

from knowserve_api.chat.merge import merge_bilingual
from knowserve_core.chat_interfaces import RetrievedChunk

pytestmark = pytest.mark.m6


def _chunk(name: str, similarity: float) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=uuid.uuid5(uuid.NAMESPACE_OID, name),
        document_id=uuid.uuid4(),
        revision_id=uuid.uuid4(),
        page=1,
        text=name,
        title=name,
        filename=f"{name}.pdf",
        similarity=similarity,
    )


def _merge(original: list[str], translated: list[str]) -> list[str]:
    # The scores of the translated list are higher on purpose: they must not change the order.
    found = merge_bilingual(
        [_chunk(name, 0.40) for name in original], [_chunk(name, 0.90) for name in translated]
    )
    return [c.text for c in found]


FIVE = ["a1", "a2", "a3", "a4", "a5"]


def test_m6_ac23_every_original_passage_is_kept_and_two_translated_ones_follow() -> None:
    assert _merge(FIVE, ["b1", "b2", "b3"]) == [*FIVE, "b1", "b2"]


def test_m6_ac23_a_passage_found_twice_does_not_use_up_an_added_place() -> None:
    assert _merge(FIVE, ["a2", "b1", "a1", "b2", "b3"]) == [*FIVE, "b1", "b2"]


@pytest.mark.parametrize(
    ("original", "translated", "expected"),
    [
        (FIVE, [], FIVE),
        ([], ["b1", "b2", "b3"], ["b1", "b2"]),
        (["a1"], ["b1", "b2", "b3"], ["a1", "b1", "b2"]),
        ([], [], []),
    ],
)
def test_m6_ac23_a_short_or_empty_list(
    original: list[str], translated: list[str], expected: list[str]
) -> None:
    assert _merge(original, translated) == expected

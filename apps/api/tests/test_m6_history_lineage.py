"""The history filter with answer lineage (OPEN-37 point 2, migration 0009). Pure unit tests."""

from __future__ import annotations

import uuid

from knowserve_api.chat.prompt import NOT_FOUND_EN, HistoryMessage, select_history

D1, D2 = uuid.uuid4(), uuid.uuid4()
R1, R2, R1_OLD = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def _keep(msg: HistoryMessage, *, visible: set[uuid.UUID], current: set[uuid.UUID]) -> bool:
    return select_history(
        [msg], limit=10, visible_document_ids=visible, current_revision_ids=current
    ) == [msg]


def test_pipeline_uncited_answer_still_needs_the_not_found_text() -> None:
    assert not _keep(HistoryMessage("assistant", "free text"), visible={D1}, current={R1})
    assert _keep(HistoryMessage("assistant", NOT_FOUND_EN), visible={D1}, current={R1})


def test_conversational_uncited_answer_with_empty_context_stays() -> None:
    msg = HistoryMessage("assistant", "Hello!", context_document_ids=(), context_revision_ids=())
    assert _keep(msg, visible=set(), current=set())


def test_conversational_uncited_answer_follows_its_context() -> None:
    msg = HistoryMessage(
        "assistant", "simpler", context_document_ids=(D1, D2), context_revision_ids=(R1, R2)
    )
    assert _keep(msg, visible={D1, D2}, current={R1, R2})
    assert not _keep(msg, visible={D1}, current={R1, R2})  # D2 revoked
    assert not _keep(msg, visible={D1, D2}, current={R1})  # D2 replaced


def test_a_cited_answer_also_needs_its_context() -> None:
    msg = HistoryMessage(
        "assistant",
        "answer [S1]",
        cited_document_ids=(D1,),
        cited_revision_ids=(R1,),
        context_document_ids=(D1, D2),
        context_revision_ids=(R1, R2),
    )
    assert _keep(msg, visible={D1, D2}, current={R1, R2})
    assert not _keep(msg, visible={D1}, current={R1, R2})


def test_a_context_on_a_replaced_revision_is_dropped() -> None:
    msg = HistoryMessage(
        "assistant", "rework", context_document_ids=(D1,), context_revision_ids=(R1_OLD,)
    )
    assert not _keep(msg, visible={D1}, current={R1})


def test_a_revoked_citation_is_dropped_even_without_revision_ids() -> None:
    """Regression: documents and revisions are checked separately, so a message whose revision
    ids are missing cannot pass the document check vacuously."""
    msg = HistoryMessage("assistant", "answer [S1]", cited_document_ids=(D1,))
    assert not _keep(msg, visible=set(), current=set())

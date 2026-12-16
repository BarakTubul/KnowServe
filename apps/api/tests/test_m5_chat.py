"""M5-05: chat across the document lifecycle (M5-AC12, M5-AC13, M5-AC14; CHAT-13, CHAT-15, F6).

Real ``create_app``, the real stream and store, PostgreSQL. A replacement is promoted the way the
Worker does it (M5-02): a new ready revision becomes current and the old one gets ``superseded_at``.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from test_m4_stream import (  # noqa: F401  (make_rig is a fixture)
    FIN,
    MODEL,
    _count,
    _events,
    _indexed,
    _until,
    make_rig,
    vector,
)

from knowserve_core.chat_model import FakeChatModel
from knowserve_core.ingestion_contract import EMBEDDING_DIMENSIONS, build_index_identity
from knowserve_core.models import (
    ChatCitation,
    ChatMessage,
    ChatStreamLease,
    Document,
    DocumentChunk,
    DocumentRevision,
)

pytestmark = [pytest.mark.m5, pytest.mark.chat, pytest.mark.api, pytest.mark.integration]

Factory = async_sessionmaker[AsyncSession]
ANSWER = "Claims are paid monthly [S1]."


async def _promote(factory: Factory, document_id: uuid.UUID, *, chunk_text: str) -> uuid.UUID:
    """Promote a new ready revision with one indexed chunk, as the Worker's publish does."""
    async with factory() as s, s.begin():
        old = await s.scalar(select(Document.current_revision_id).where(Document.id == document_id))
        new = DocumentRevision(
            id=uuid.uuid4(),
            document_id=document_id,
            storage_key=f"documents/{document_id}/{uuid.uuid4()}.pdf",
            status="ready",
            page_count=1,
            ready_at=datetime.now(UTC),
            size_bytes=1024,
            content_type="application/pdf",
            embedding_model=MODEL,
            index_identity=build_index_identity(MODEL, EMBEDDING_DIMENSIONS, 512, 64),
        )
        s.add(new)
        await s.flush()
        s.add(
            DocumentChunk(
                id=uuid.uuid4(),
                document_id=document_id,
                revision_id=new.id,
                page=1,
                ordinal=0,
                text=chunk_text,
                token_count=10,
                embedding=vector(0.9),
            )
        )
        await s.execute(
            update(Document).where(Document.id == document_id).values(current_revision_id=new.id)
        )
        await s.execute(
            text("UPDATE document_revisions SET superseded_at = now() WHERE id = :r"), {"r": old}
        )
    return new.id


def _history_text(prompt: tuple[Any, ...]) -> str:
    """Everything sent to the model except the system prompt and this turn's sources."""
    return "\n".join(m.content for m in prompt[1:])


async def _conversation(rig: Any, session: Any, conversation_id: str) -> dict[str, Any]:
    response = await rig.client.get(f"/v1/conversations/{conversation_id}", cookies=session.cookies)
    assert response.status_code == 200
    return response.json()


async def test_m5_ac13_history_marks_a_citation_of_a_replaced_version_as_earlier_version(
    make_rig: Any,  # noqa: F811
    make_user: Any,
    make_session: Any,
    session_factory: Factory,  # noqa: F811
) -> None:
    doc = await _indexed(session_factory, title="Expense policy", page=4)
    rig = await make_rig(model=FakeChatModel([ANSWER]))
    session = await make_session(await make_user("registered"), department_id=FIN)
    first = _events((await rig.ask(session)).text)
    cid = first[0][1]["conversation_id"]

    def citation(body: dict[str, Any]) -> dict[str, Any]:
        return body["messages"][1]["citations"][0]

    before = citation(await _conversation(rig, session, cid))
    assert before == {
        "label": "S1",
        "available": True,
        "earlier_version": False,
        "document_id": str(doc.id),
        "page": 4,
        "title": "Expense policy",
    }

    await _promote(session_factory, doc.id, chunk_text="New expense rules")
    body = await _conversation(rig, session, cid)
    assert body["messages"][1]["content"] == ANSWER  # the saved text is unchanged
    assert citation(body) == {
        "label": "S1",
        "available": True,
        "earlier_version": True,
        "document_id": str(doc.id),  # the link opens the current document
        "page": None,  # the old page may say something else now
        "title": "Expense policy",
    }

    # Rolling back to the cited revision makes the citation current again.
    async with session_factory() as s, s.begin():
        cited = await s.scalar(select(ChatCitation.revision_id))
        await s.execute(
            update(Document).where(Document.id == doc.id).values(current_revision_id=cited)
        )
    assert citation(await _conversation(rig, session, cid)) == before

    # A deleted document stays unavailable, not "earlier version" (M4-AC15 rule kept).
    await _promote(session_factory, doc.id, chunk_text="Third version")
    async with session_factory() as s, s.begin():
        await s.execute(
            text("UPDATE documents SET deleted_at = now() WHERE id = :d"), {"d": doc.id}
        )
    gone = citation(await _conversation(rig, session, cid))
    assert gone["available"] is False and gone["earlier_version"] is False
    assert gone["document_id"] is None and gone["title"] is None and gone["page"] is None


async def test_m5_ac14_an_answer_citing_a_replaced_version_is_not_sent_back_as_history(
    make_rig: Any,  # noqa: F811
    make_user: Any,
    make_session: Any,
    session_factory: Factory,  # noqa: F811
) -> None:
    doc = await _indexed(session_factory, title="Expense policy", chunk_text="Old rules")
    model = FakeChatModel([ANSWER])
    rig = await make_rig(model=model)
    session = await make_session(await make_user("registered"), department_id=FIN)
    first = _events((await rig.ask(session, "When are claims paid?")).text)
    cid = first[0][1]["conversation_id"]

    # Control: while the cited revision is current, the earlier answer is history context.
    await rig.ask(session, "And for travel?", conversation_id=cid)
    assert "Claims are paid monthly" in _history_text(model.prompts[-1])

    await _promote(session_factory, doc.id, chunk_text="New rules")
    third = _events((await rig.ask(session, "Anything else?", conversation_id=cid)).text)
    assert third[-1][0] == "done"
    sent = _history_text(model.prompts[-1])
    assert "When are claims paid?" in sent and "And for travel?" in sent  # questions stay
    assert "Claims are paid monthly" not in sent  # both earlier answers cite the old revision
    assert model.calls == 3


async def test_m5_ac12_deleting_the_document_mid_answer_ends_with_source_access_changed(
    make_rig: Any,  # noqa: F811
    make_user: Any,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    doc = await _indexed(session_factory, title="Policy")
    model = FakeChatModel(["w "] * 20, delay_seconds=0.3)
    rig = await make_rig(
        model=model,
        chat_revalidate_seconds=1,
        chat_max_stream_seconds=30,
        chat_first_token_timeout_seconds=5,
        chat_keepalive_seconds=5,
    )
    session = await make_session(await make_user("registered"), department_id=FIN)
    task = asyncio.ensure_future(rig.ask(session))
    await _until(lambda: model.calls == 1)  # retrieved and generating
    async with session_factory() as s, s.begin():
        await s.execute(
            text("UPDATE documents SET deleted_at = now() WHERE id = :d"), {"d": doc.id}
        )
    events = _events((await asyncio.wait_for(task, 10)).text)
    assert events[-1][0] == "error"
    assert events[-1][1]["code"] == "SOURCE_ACCESS_CHANGED"
    assert "done" not in [n for n, _ in events]
    assert model.cancelled == 1
    async with engine.connect() as conn:
        saved = (
            await conn.execute(
                select(ChatMessage.status, ChatMessage.failure_code).where(
                    ChatMessage.role == "assistant"
                )
            )
        ).one()
    assert tuple(saved) == ("failed", "SOURCE_ACCESS_CHANGED")
    assert await _count(engine, ChatCitation) == 0
    assert await _count(engine, ChatStreamLease) == 0


async def test_m5_ac12_a_replacement_promoted_mid_answer_does_not_break_it(
    make_rig: Any,  # noqa: F811
    make_user: Any,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    doc = await _indexed(session_factory, title="Policy", page=2)
    retrieved_revision = doc.current_revision_id
    model = FakeChatModel(["Paid ", "monthly ", "[S1]."], delay_seconds=0.6)
    rig = await make_rig(
        model=model,
        chat_revalidate_seconds=1,
        chat_max_stream_seconds=30,
        chat_first_token_timeout_seconds=5,
        chat_keepalive_seconds=5,
    )
    session = await make_session(await make_user("registered"), department_id=FIN)
    task = asyncio.ensure_future(rig.ask(session))
    await _until(lambda: model.calls == 1)
    new_revision = await _promote(session_factory, doc.id, chunk_text="Replacement text")
    events = _events((await asyncio.wait_for(task, 15)).text)
    assert events[-1][0] == "done", events[-1]
    assert model.cancelled == 0 and model.completed == 1
    done = events[-1][1]
    assert done["text"] == "Paid monthly [S1]."
    assert [(c["document_id"], c["page"]) for c in done["citations"]] == [(str(doc.id), 2)]
    async with engine.connect() as conn:
        saved = (
            await conn.execute(select(ChatCitation.document_id, ChatCitation.revision_id))
        ).one()
        status = await conn.scalar(
            select(ChatMessage.status).where(ChatMessage.role == "assistant")
        )
    # Saved against the revision that was retrieved, not the one promoted during the answer.
    assert status == "done"
    assert tuple(saved) == (doc.id, retrieved_revision)
    assert saved.revision_id != new_revision
    assert await _count(engine, ChatStreamLease) == 0
    # Read back, the citation is now an earlier version.
    cid = events[0][1]["conversation_id"]
    cite = (await _conversation(rig, session, cid))["messages"][1]["citations"][0]
    assert cite["earlier_version"] is True and cite["page"] is None

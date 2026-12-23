"""The PostgreSQL conversation store (M4-04a; CHAT-02, CHAT-13, CHAT-14, SEC-09, SEC-10).

Every method works in its own short transaction, so a waiting stream holds no connection (plan
7.1). Every read of a conversation filters by ``user_id`` and ``department_id`` taken from the
session, so an unknown, foreign, other-department or Demo-foreign id is the same
``CONVERSATION_NOT_FOUND`` (M4-AC04). Citation rows hold plain ids (ADR 0011); availability is
computed at read time with one query joined to ``visible_documents`` (F12, M4-AC15).

``finish_message`` is the shielded final save of F15: it runs in its own task with its own session,
so cancelling the request task cannot leave an answer ``streaming``. A ``streaming`` message older
than ``stale_after`` counts as failed and is repaired on read.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Sequence
from datetime import timedelta

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from knowserve_core.chat_contract import (
    CONVERSATION_TITLE_MAX_CHARS,
    MessageStatus,
    conversation_not_found,
)
from knowserve_core.chat_interfaces import StoredCitation
from knowserve_core.clock import Clock, SystemClock
from knowserve_core.documents_access import visible_documents
from knowserve_core.models import ChatCitation, ChatMessage, Conversation, Document
from knowserve_core.settings import Settings

from ..documents.router import decode_cursor, encode_cursor
from .schemas import (
    ConversationCitationOut,
    ConversationDetail,
    ConversationListResponse,
    ConversationMessageOut,
    ConversationOut,
)

# A stream that died without its final save is reported with the generic generation failure.
STALE_FAILURE_CODE = "GENERATION_FAILED"
_FALLBACK_TITLE = "Conversation"


def title_from_question(question: str) -> str:
    """The title of a new conversation: the first message, whitespace collapsed, cut to the limit.
    No model call (CHAT-14)."""
    title = " ".join(question.split())[:CONVERSATION_TITLE_MAX_CHARS].strip()
    return title or _FALLBACK_TITLE


def _like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def stale_after_for(settings: Settings) -> timedelta:
    """The total stream cap plus the lease grace (plan F15)."""
    return timedelta(seconds=settings.chat_max_stream_seconds + settings.chat_lease_grace_seconds)


def _out(row: Conversation) -> ConversationOut:
    return ConversationOut(
        id=row.id, title=row.title, created_at=row.created_at, updated_at=row.updated_at
    )


class PostgresChatStore:
    def __init__(
        self,
        *,
        stale_after: timedelta,
        clock: Clock | None = None,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self._stale_after = stale_after
        self._clock: Clock = clock or SystemClock()
        self._factory = session_factory
        # Strong references: a shielded task nobody awaits any more must not be garbage collected.
        self._background: set[asyncio.Task[None]] = set()

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        clock: Clock,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> PostgresChatStore:
        return cls(
            stale_after=stale_after_for(settings), clock=clock, session_factory=session_factory
        )

    # --- writes of the stream route ---------------------------------------------------------

    async def create_exchange(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        department_id: uuid.UUID,
        conversation_id: uuid.UUID | None,
        question: str,
        model: str,
    ) -> tuple[uuid.UUID, uuid.UUID]:
        now = self._clock.now()
        try:
            if conversation_id is None:
                conversation = Conversation(
                    user_id=user_id,
                    department_id=department_id,
                    title=title_from_question(question),
                    created_at=now,
                    updated_at=now,
                )
                session.add(conversation)
                await session.flush()
                next_seq = 1
            else:
                # The row lock serializes two exchanges of one conversation, so ``seq`` is unique.
                found = await session.scalar(
                    select(Conversation)
                    .where(
                        Conversation.id == conversation_id,
                        Conversation.user_id == user_id,
                        Conversation.department_id == department_id,
                    )
                    .with_for_update()
                )
                if found is None:
                    raise conversation_not_found()
                conversation = found
                last = await session.scalar(
                    select(func.max(ChatMessage.seq)).where(
                        ChatMessage.conversation_id == conversation.id
                    )
                )
                next_seq = (last or 0) + 1
                conversation.updated_at = now
            session.add(
                ChatMessage(
                    conversation_id=conversation.id,
                    seq=next_seq,
                    role="user",
                    content=question,
                    status="done",
                    created_at=now,
                    completed_at=now,
                )
            )
            assistant = ChatMessage(
                conversation_id=conversation.id,
                seq=next_seq + 1,
                role="assistant",
                content="",
                status="streaming",
                model=model,
                created_at=now,
            )
            session.add(assistant)
            await session.flush()
            conversation_pk, message_pk = conversation.id, assistant.id
            await session.commit()
        except BaseException:
            await session.rollback()
            raise
        return conversation_pk, message_pk

    async def finish_message(
        self,
        session: AsyncSession,
        *,
        message_id: uuid.UUID,
        status: MessageStatus,
        content: str,
        failure_code: str | None,
        citations: Sequence[StoredCitation],
        context: Sequence[tuple[uuid.UUID, uuid.UUID]] | None = None,
    ) -> None:
        """The shielded final save (F15). The work runs in its own task with its own session, so
        cancelling the caller cannot interrupt it (the caller still gets ``CancelledError``). The
        ``session`` argument is accepted for the protocol and only used to find the engine when no
        session factory was given. Idempotent: only a ``streaming`` message is changed, so a second
        call, or a call after the stale repair, does nothing."""
        factory = self._own_factory(session)
        task = asyncio.ensure_future(
            self._finish(
                factory,
                message_id,
                status,
                content,
                failure_code,
                tuple(citations),
                None if context is None else tuple(context),
            )
        )
        self._background.add(task)
        task.add_done_callback(self._background.discard)
        await asyncio.shield(task)

    async def wait_idle(self) -> None:
        """Wait for shielded saves still running (shutdown and tests)."""
        while self._background:
            await asyncio.gather(*list(self._background), return_exceptions=True)

    def _own_factory(self, session: AsyncSession) -> async_sessionmaker[AsyncSession]:
        if self._factory is not None:
            return self._factory
        bind = session.bind
        if not isinstance(bind, AsyncEngine):
            raise RuntimeError("the chat store needs a session factory")
        return async_sessionmaker(bind, expire_on_commit=False)

    async def _finish(
        self,
        factory: async_sessionmaker[AsyncSession],
        message_id: uuid.UUID,
        status: MessageStatus,
        content: str,
        failure_code: str | None,
        citations: tuple[StoredCitation, ...],
        context: tuple[tuple[uuid.UUID, uuid.UUID], ...] | None = None,
    ) -> None:
        now = self._clock.now()
        values: dict[str, object] = {
            "status": status,
            "content": content,
            "failure_code": failure_code,
            "completed_at": now,
        }
        if context is not None:
            values["context_document_ids"] = [d for d, _ in context]
            values["context_revision_ids"] = [r for _, r in context]
        async with factory() as own, own.begin():
            conversation_id = await own.scalar(
                update(ChatMessage)
                .where(ChatMessage.id == message_id, ChatMessage.status == "streaming")
                .values(**values)
                .returning(ChatMessage.conversation_id)
            )
            if conversation_id is None:
                return  # already finished or repaired: idempotent
            for item in citations:
                own.add(
                    ChatCitation(
                        message_id=message_id,
                        ordinal=item.ordinal,
                        document_id=item.document_id,
                        revision_id=item.revision_id,
                        chunk_id=item.chunk_id,
                        page=item.page,
                    )
                )
            await own.execute(
                update(Conversation)
                .where(Conversation.id == conversation_id)
                .values(updated_at=now)
            )

    async def repair_stale_streaming(
        self, session: AsyncSession, *, conversation_id: uuid.UUID | None = None
    ) -> int:
        """Mark ``streaming`` messages older than ``stale_after`` as failed. Returns the count."""
        now = self._clock.now()
        stmt = (
            update(ChatMessage)
            .where(
                ChatMessage.status == "streaming",
                ChatMessage.created_at < now - self._stale_after,
            )
            .values(status="failed", failure_code=STALE_FAILURE_CODE, completed_at=now)
        )
        if conversation_id is not None:
            stmt = stmt.where(ChatMessage.conversation_id == conversation_id)
        result = await session.execute(stmt)
        count: int = result.rowcount  # type: ignore[attr-defined]
        await session.commit()
        return count

    # --- reads and edits of the conversation routes -----------------------------------------

    async def list_conversations(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        department_id: uuid.UUID,
        q: str | None,
        cursor: str | None,
        limit: int,
    ) -> ConversationListResponse:
        position = decode_cursor(cursor) if cursor else None
        stmt = select(Conversation).where(
            Conversation.user_id == user_id, Conversation.department_id == department_id
        )
        if q and q.strip():
            stmt = stmt.where(Conversation.title.ilike(f"%{_like_escape(q.strip())}%", escape="\\"))
        if position is not None:
            last_at, last_id = position
            stmt = stmt.where(
                or_(
                    Conversation.updated_at < last_at,
                    and_(Conversation.updated_at == last_at, Conversation.id < last_id),
                )
            )
        stmt = stmt.order_by(Conversation.updated_at.desc(), Conversation.id.desc()).limit(
            limit + 1
        )
        rows = list((await session.scalars(stmt)).all())
        has_more = len(rows) > limit
        page = rows[:limit]
        next_cursor = encode_cursor(page[-1].updated_at, page[-1].id) if has_more else None
        return ConversationListResponse(
            items=[_out(r) for r in page], next_cursor=next_cursor, has_more=has_more
        )

    async def get_conversation(
        self,
        session: AsyncSession,
        *,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
        department_id: uuid.UUID,
    ) -> ConversationDetail:
        conversation = await session.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
                Conversation.department_id == department_id,
            )
        )
        if conversation is None:
            raise conversation_not_found()
        await self.repair_stale_streaming(session, conversation_id=conversation_id)
        header = _out(conversation)
        messages = list(
            (
                await session.scalars(
                    select(ChatMessage)
                    .where(ChatMessage.conversation_id == conversation_id)
                    .order_by(ChatMessage.seq)
                )
            ).all()
        )
        # One query re-checks every citation against the department's current access (F12). A
        # citation whose document is gone, deleted, not ready or no longer shared has no match in
        # ``visible_documents`` and comes back with every detail null. A citation of a revision
        # that is no longer the document's current one (replaced or rolled back) comes back as
        # ``earlier_version``: the current document's link and title, no page (M5-AC13, CHAT-15).
        visible_sq = (
            visible_documents(department_id)
            .with_only_columns(
                Document.id,
                Document.title,
                Document.current_revision_id,
                maintain_column_froms=True,
            )
            .subquery()
        )
        citation_rows = (
            await session.execute(
                select(
                    ChatCitation.message_id,
                    ChatCitation.ordinal,
                    ChatCitation.page,
                    ChatCitation.revision_id,
                    visible_sq.c.id,
                    visible_sq.c.title,
                    visible_sq.c.current_revision_id,
                )
                .join(ChatMessage, ChatMessage.id == ChatCitation.message_id)
                .outerjoin(visible_sq, visible_sq.c.id == ChatCitation.document_id)
                .where(ChatMessage.conversation_id == conversation_id)
                .order_by(ChatCitation.message_id, ChatCitation.ordinal)
            )
        ).all()
        by_message: dict[uuid.UUID, list[ConversationCitationOut]] = {}
        for message_id, ordinal, page, cited_revision, document_id, title, current in citation_rows:
            if document_id is None:
                item = ConversationCitationOut(label=f"S{ordinal}", available=False)
            elif cited_revision != current:
                item = ConversationCitationOut(
                    label=f"S{ordinal}",
                    available=True,
                    earlier_version=True,
                    document_id=document_id,
                    title=title,
                )
            else:
                item = ConversationCitationOut(
                    label=f"S{ordinal}",
                    available=True,
                    document_id=document_id,
                    page=page,
                    title=title,
                )
            by_message.setdefault(message_id, []).append(item)
        return ConversationDetail(
            **header.model_dump(),
            messages=[
                ConversationMessageOut(
                    id=m.id,
                    role=m.role,  # type: ignore[arg-type]
                    content=m.content,
                    status=m.status,  # type: ignore[arg-type]
                    failure_code=m.failure_code,
                    created_at=m.created_at,
                    completed_at=m.completed_at,
                    citations=by_message.get(m.id, []),
                )
                for m in messages
            ],
        )

    async def rename(
        self,
        session: AsyncSession,
        *,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
        department_id: uuid.UUID,
        title: str,
    ) -> ConversationOut:
        """Rename does not count as activity: ``updated_at`` and the list order stay as they are."""
        row = (
            await session.execute(
                update(Conversation)
                .where(
                    Conversation.id == conversation_id,
                    Conversation.user_id == user_id,
                    Conversation.department_id == department_id,
                )
                .values(title=title)
                .returning(Conversation.id, Conversation.created_at, Conversation.updated_at)
            )
        ).first()
        if row is None:
            raise conversation_not_found()
        await session.commit()
        return ConversationOut(
            id=row.id, title=title, created_at=row.created_at, updated_at=row.updated_at
        )

    async def request_stop(
        self,
        session: AsyncSession,
        *,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
        department_id: uuid.UUID,
    ) -> None:
        """Marks the streaming answer of a conversation as stopped by its owner (0006).

        The stream polls the mark and ends the model call like a disconnect, on whichever instance
        runs it. Idempotent: nothing streaming (already finished, or a repeated Stop) is still a
        success. A foreign, other-department or unknown conversation is the uniform 404.
        """
        owned = await session.scalar(
            select(Conversation.id).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
                Conversation.department_id == department_id,
            )
        )
        if owned is None:
            raise conversation_not_found()
        await session.execute(
            update(ChatMessage)
            .where(
                ChatMessage.conversation_id == conversation_id,
                ChatMessage.role == "assistant",
                ChatMessage.status == "streaming",
                ChatMessage.stop_requested_at.is_(None),
            )
            .values(stop_requested_at=func.now())
        )
        await session.commit()

    async def stop_requested(self, session: AsyncSession, message_id: uuid.UUID) -> bool:
        """True once a Stop was requested for this answer (0006)."""
        marked = await session.scalar(
            select(ChatMessage.stop_requested_at).where(ChatMessage.id == message_id)
        )
        return marked is not None

    async def delete(
        self,
        session: AsyncSession,
        *,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
        department_id: uuid.UUID,
    ) -> None:
        """Deletes the conversation; its messages and citations go with it (foreign key cascade)."""
        removed = await session.scalar(
            delete(Conversation)
            .where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
                Conversation.department_id == department_id,
            )
            .returning(Conversation.id)
        )
        if removed is None:
            raise conversation_not_found()
        await session.commit()

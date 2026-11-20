"""Chat and conversation routes: the M4-01 contract stubs (docs/contracts/chat-api.md).

Every route already has its authorization in place, so the security tests can run before the slices
land (M4-AC23). The conversation routes are implemented (M4-04a). The stream route is still a stub:
after the checks below it answers 501 ``NOT_IMPLEMENTED`` and M4-03c replaces that line.

Checks run in this order, and the first failure wins:

- POST /v1/chat/stream (M4-03c): session 401, Origin and CSRF 403, body 422, department 409
- GET /v1/chat/status (M4-04b, implemented): session 401
- GET /v1/conversations (M4-04a): session 401, department 409
- GET /v1/conversations/{id} (M4-04a): session 401, department 409, uniform 404
- PATCH /v1/conversations/{id} (M4-04a): session 401, Origin and CSRF 403, department 409,
  uniform 404, body 422
- DELETE /v1/conversations/{id} (M4-04a): session 401, Origin and CSRF 403, department 409,
  uniform 404

The Admin setting routes are in ``admin/ai_chat.py``.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from knowserve_core.clock import Clock
from knowserve_core.identity import Identity
from knowserve_core.settings import Settings

from ..auth.deps import (
    get_clock,
    get_db,
    get_identity,
    get_settings_dep,
    require_active_department,
    require_csrf,
)
from ..schemas import error_responses, not_implemented
from .deps import ConversationId
from .schemas import (
    ChatStatusResponse,
    ChatStreamRequest,
    ConversationDetail,
    ConversationListResponse,
    ConversationOut,
    ConversationRenameRequest,
)
from .status import compute_chat_status
from .store import PostgresChatStore

router = APIRouter(tags=["chat"])


def get_chat_store(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings_dep)],
    clock: Annotated[Clock, Depends(get_clock)],
) -> PostgresChatStore:
    return PostgresChatStore.from_settings(settings, clock, request.app.state.session_factory)


ChatStoreDep = Annotated[PostgresChatStore, Depends(get_chat_store)]

_STREAM_RESPONSE: dict[int | str, dict[str, Any]] = {
    200: {
        "description": (
            "Server-sent events. In order: `searching` (conversation_id, message_id), `generating` "
            "(sources), `delta` (text, repeated), then exactly one `done` (message_id, text, "
            "citations, usage_available) or one `error` (code, message). A comment line is a "
            "keepalive. The schemas are in docs/contracts/chat-api.md. A refusal before the stream "
            "opens (401, 403, 409, 422, 429, 503) is the normal JSON error envelope."
        ),
        "content": {"text/event-stream": {"schema": {"type": "string"}}},
    },
    **error_responses(401, 403, 409, 422, 429, 503),
}


async def _department_checked(
    identity: Annotated[Identity, Depends(get_identity)],
) -> Identity:
    return await require_active_department(identity)


async def _department_checked_csrf(
    identity: Annotated[Identity, Depends(require_csrf)],
) -> Identity:
    return await require_active_department(identity)


@router.post("/v1/chat/stream", responses=_STREAM_RESPONSE)
async def chat_stream(
    body: ChatStreamRequest, identity: Annotated[Identity, Depends(require_csrf)]
) -> None:
    """Ask a question in the active department and stream the cited answer (CHAT-01 to CHAT-12)."""
    await require_active_department(identity)
    raise not_implemented()


@router.get(
    "/v1/chat/status", response_model=ChatStatusResponse, responses=error_responses(401, 503)
)
async def chat_status(
    identity: Annotated[Identity, Depends(get_identity)],
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    clock: Annotated[Clock, Depends(get_clock)],
) -> ChatStatusResponse:
    """Whether the caller may ask now, and why not. Reads only, consumes nothing (CHAT-17)."""
    return await compute_chat_status(db, settings, clock, identity)


@router.get(
    "/v1/conversations",
    response_model=ConversationListResponse,
    responses=error_responses(401, 409, 422),
)
async def list_conversations(
    identity: Annotated[Identity, Depends(_department_checked)],
    db: Annotated[AsyncSession, Depends(get_db)],
    store: ChatStoreDep,
    q: Annotated[str | None, Query(max_length=200, description="Title search")] = None,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> ConversationListResponse:
    """The caller's conversations in the active department, newest first (CHAT-14)."""
    assert identity.active_department_id is not None
    return await store.list_conversations(
        db,
        user_id=identity.user_id,
        department_id=identity.active_department_id,
        q=q,
        cursor=cursor,
        limit=limit,
    )


@router.get(
    "/v1/conversations/{conversation_id}",
    response_model=ConversationDetail,
    responses=error_responses(401, 404, 409),
)
async def get_conversation(
    identity: Annotated[Identity, Depends(_department_checked)],
    conversation_id: ConversationId,
    db: Annotated[AsyncSession, Depends(get_db)],
    store: ChatStoreDep,
) -> ConversationDetail:
    """Messages with citations re-checked against current access (CHAT-13, M4-AC15)."""
    assert identity.active_department_id is not None
    return await store.get_conversation(
        db,
        conversation_id=conversation_id,
        user_id=identity.user_id,
        department_id=identity.active_department_id,
    )


@router.patch(
    "/v1/conversations/{conversation_id}",
    response_model=ConversationOut,
    responses=error_responses(401, 403, 404, 409, 422),
)
async def rename_conversation(
    identity: Annotated[Identity, Depends(_department_checked_csrf)],
    conversation_id: ConversationId,
    body: ConversationRenameRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    store: ChatStoreDep,
) -> ConversationOut:
    assert identity.active_department_id is not None
    return await store.rename(
        db,
        conversation_id=conversation_id,
        user_id=identity.user_id,
        department_id=identity.active_department_id,
        title=body.title,
    )


@router.delete(
    "/v1/conversations/{conversation_id}",
    status_code=204,
    responses=error_responses(401, 403, 404, 409),
)
async def delete_conversation(
    identity: Annotated[Identity, Depends(_department_checked_csrf)],
    conversation_id: ConversationId,
    db: Annotated[AsyncSession, Depends(get_db)],
    store: ChatStoreDep,
) -> None:
    """Deletes the conversation, its messages and its citations (CHAT-14)."""
    assert identity.active_department_id is not None
    await store.delete(
        db,
        conversation_id=conversation_id,
        user_id=identity.user_id,
        department_id=identity.active_department_id,
    )

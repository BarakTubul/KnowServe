"""Shared dependencies of the chat routes (M4-01)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends

from knowserve_core.chat_contract import conversation_not_found


async def conversation_id_param(conversation_id: str) -> uuid.UUID:
    """The ``{conversation_id}`` path value. A malformed id is the same 404
    ``CONVERSATION_NOT_FOUND`` as an unknown, foreign or other-department one, never a 422 that
    would tell a probe which ids are well formed (like ``admin_document_id``). Declare it after the
    auth dependencies in a route signature: FastAPI resolves them in order, so 401, 403 and 409
    come first."""
    try:
        return uuid.UUID(conversation_id)
    except ValueError:
        raise conversation_not_found() from None


ConversationId = Annotated[uuid.UUID, Depends(conversation_id_param)]

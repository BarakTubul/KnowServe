"""Admin AI Chat availability setting (M4-04c, ADM-19, ADR 0016).

The state is ``disabled``, ``admin_only`` or ``enabled`` and lives in ``operational_settings``
(``ai_chat_state``). ``GET`` returns it with the state of the emergency override. ``PUT`` is
idempotent, needs the Admin role, Origin and the CSRF token, and writes the audit event
``admin.ai_chat.set`` (old state, new state, result and the request id, nothing else). A normal
change needs no Terraform apply, deploy or revision change: the chat gate reads the row on every
request and every few seconds while a stream runs.

Since M6 the same routes carry the chat mode (``pipeline``, ``conversational_admins``,
``conversational_all``; key ``ai_chat_mode``). A ``PUT`` may set the state, the mode or both; a mode
change writes ``admin.ai_chat_mode.set`` with the same fields. The mode is read once per message.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from knowserve_core import audit
from knowserve_core.ai_settings import (
    read_ai_chat_mode,
    read_ai_chat_setting,
    write_ai_chat_mode,
    write_ai_chat_state,
)
from knowserve_core.identity import Identity
from knowserve_core.settings import Settings

from ..auth.deps import get_db, get_settings_dep, require_admin
from ..chat.schemas import AiChatSettingRequest, AiChatSettingResponse
from ..schemas import error_responses
from .deps import require_admin_csrf

router = APIRouter(tags=["admin"])

AUDIT_AI_CHAT_SET = "admin.ai_chat.set"
AUDIT_AI_CHAT_MODE_SET = "admin.ai_chat_mode.set"


async def _response(db: AsyncSession, settings: Settings) -> AiChatSettingResponse:
    setting = await read_ai_chat_setting(db)
    mode = await read_ai_chat_mode(db)
    return AiChatSettingResponse(
        state=setting.state,
        emergency_override_active=settings.ai_kill_switch,
        updated_at=setting.updated_at,
        mode=mode.mode,
        mode_updated_at=mode.updated_at,
    )


@router.get("/ai-chat", response_model=AiChatSettingResponse, responses=error_responses(401, 403))
async def get_ai_chat_setting(
    _: Annotated[Identity, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> AiChatSettingResponse:
    return await _response(db, settings)


@router.put(
    "/ai-chat", response_model=AiChatSettingResponse, responses=error_responses(401, 403, 422)
)
async def set_ai_chat_setting(
    request: Request,
    body: AiChatSettingRequest,
    identity: Annotated[Identity, Depends(require_admin_csrf)],
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> AiChatSettingResponse:
    # Its own session and transaction: the request's session already ran the authentication reads.
    async with request.app.state.session_factory() as session, session.begin():
        if body.state is not None:
            previous = await write_ai_chat_state(session, body.state, updated_by=identity.user_id)
            await audit.record(
                session,
                AUDIT_AI_CHAT_SET,
                user_id=identity.user_id,
                old_state=previous,
                new_state=body.state,
                result="unchanged" if previous == body.state else "changed",
            )
        if body.mode is not None:
            previous_mode = await write_ai_chat_mode(
                session, body.mode, updated_by=identity.user_id
            )
            await audit.record(
                session,
                AUDIT_AI_CHAT_MODE_SET,
                user_id=identity.user_id,
                old_mode=previous_mode,
                new_mode=body.mode,
                result="unchanged" if previous_mode == body.mode else "changed",
            )
    return await _response(db, settings)

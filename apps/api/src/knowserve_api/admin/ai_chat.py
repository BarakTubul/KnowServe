"""Admin AI Chat availability setting (M4-04c, ADM-19, ADR 0016).

The state is ``disabled``, ``admin_only`` or ``enabled`` and lives in ``operational_settings``
(``ai_chat_state``). ``GET`` returns it with the state of the emergency override. ``PUT`` is
idempotent, needs the Admin role, Origin and the CSRF token, and writes the audit event
``admin.ai_chat.set`` (old state, new state, result and the request id, nothing else). A normal
change needs no Terraform apply, deploy or revision change: the chat gate reads the row on every
request and every few seconds while a stream runs.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from knowserve_core import audit
from knowserve_core.ai_settings import read_ai_chat_setting, write_ai_chat_state
from knowserve_core.identity import Identity
from knowserve_core.settings import Settings

from ..auth.deps import get_db, get_settings_dep, require_admin
from ..chat.schemas import AiChatSettingRequest, AiChatSettingResponse
from ..schemas import error_responses
from .deps import require_admin_csrf

router = APIRouter(tags=["admin"])

AUDIT_AI_CHAT_SET = "admin.ai_chat.set"


@router.get("/ai-chat", response_model=AiChatSettingResponse, responses=error_responses(401, 403))
async def get_ai_chat_setting(
    _: Annotated[Identity, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> AiChatSettingResponse:
    setting = await read_ai_chat_setting(db)
    return AiChatSettingResponse(
        state=setting.state,
        emergency_override_active=settings.ai_kill_switch,
        updated_at=setting.updated_at,
    )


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
        previous = await write_ai_chat_state(session, body.state, updated_by=identity.user_id)
        await audit.record(
            session,
            AUDIT_AI_CHAT_SET,
            user_id=identity.user_id,
            old_state=previous,
            new_state=body.state,
            result="unchanged" if previous == body.state else "changed",
        )
    setting = await read_ai_chat_setting(db)
    return AiChatSettingResponse(
        state=setting.state,
        emergency_override_active=settings.ai_kill_switch,
        updated_at=setting.updated_at,
    )

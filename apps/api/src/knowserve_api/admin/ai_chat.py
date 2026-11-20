"""Admin AI Chat availability setting: the M4-01 contract stub (ADM-19, ADR 0016).

Owner slice: M4-04c. The state is ``disabled``, ``admin_only`` or ``enabled`` and lives in
``operational_settings`` (``ai_chat_state``). ``GET`` returns it with the state of the emergency
override. ``PUT`` is idempotent, needs the Admin role, Origin and the CSRF token, and writes the
audit event ``admin.ai_chat.set`` (actor, old state, new state, result, request id, nothing else).
A normal change needs no Terraform apply, deploy or revision change.

Until M4-04c lands, both handlers answer 501 ``NOT_IMPLEMENTED`` after the authorization checks.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from knowserve_core.identity import Identity

from ..auth.deps import require_admin
from ..chat.schemas import AiChatSettingRequest, AiChatSettingResponse
from ..schemas import error_responses, not_implemented
from .deps import require_admin_csrf

router = APIRouter(tags=["admin"])


@router.get("/ai-chat", response_model=AiChatSettingResponse, responses=error_responses(401, 403))
async def get_ai_chat_setting(
    _: Annotated[Identity, Depends(require_admin)],
) -> AiChatSettingResponse:
    raise not_implemented()


@router.put(
    "/ai-chat", response_model=AiChatSettingResponse, responses=error_responses(401, 403, 422)
)
async def set_ai_chat_setting(
    body: AiChatSettingRequest, _: Annotated[Identity, Depends(require_admin_csrf)]
) -> AiChatSettingResponse:
    raise not_implemented()

"""M5-01 tests: the lifecycle contract on the API (docs/contracts/admin-api.md, chat-api.md).

The authorization matrix for the new routes is in ``test_m3_admin_contract.py`` with every other
Admin route. This file holds what is specific to M5-01: the stubs answer 501 after their checks,
``/documents/deleted`` is not read as a document id, the rollback body is strict, the new citation
field defaults to false, and the provider display name is capped on write.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from test_m3_admin_contract import DOC, _call, app, client  # noqa: F401  (fixtures)

from knowserve_api.chat.schemas import ConversationCitationOut
from knowserve_core.lifecycle_contract import DISPLAY_NAME_MAX_CHARS, cap_display_name

pytestmark = [pytest.mark.m5, pytest.mark.admin, pytest.mark.api, pytest.mark.integration]

# Rollback is implemented in M5-02 (test_m5_replace_rollback.py); restore and the deleted list
# stay stubs until M5-03.
STUBS = (
    ("GET", "/v1/admin/documents/deleted"),
    ("POST", f"/v1/admin/documents/{DOC}/restore"),
)


@pytest.mark.parametrize(("method", "path"), STUBS)
async def test_m5_01_lifecycle_stubs_answer_501_to_the_admin(
    client: httpx.AsyncClient,  # noqa: F811
    make_user: Any,
    make_session: Any,
    method: str,
    path: str,
) -> None:
    admin = await make_session(await make_user("admin"))
    template = path.replace(DOC, "{document_id}")
    response = await _call(client, method, template, session=admin)
    assert response.status_code == 501, response.text
    assert response.json()["error"]["code"] == "NOT_IMPLEMENTED"


async def test_m5_02_rollback_is_no_longer_a_stub(
    client: httpx.AsyncClient,  # noqa: F811
    make_user: Any,
    make_session: Any,
) -> None:
    admin = await make_session(await make_user("admin"))
    path = "/v1/admin/documents/{document_id}/rollback"
    response = await _call(client, "POST", path, session=admin)
    assert response.status_code == 404, response.text  # an unknown document, not 501
    assert response.json()["error"]["code"] == "DOCUMENT_NOT_FOUND"


async def test_m5_01_the_deleted_list_is_not_read_as_a_document_id(
    client: httpx.AsyncClient,  # noqa: F811
    make_user: Any,
    make_session: Any,
) -> None:
    admin = await make_session(await make_user("admin"))
    response = await _call(client, "GET", "/v1/admin/documents/deleted", session=admin)
    assert response.status_code != 404  # reached the deleted-list route, not GET /documents/{id}


@pytest.mark.parametrize("body", [{}, {"revision_id": "nope"}, {"revision_id": DOC, "extra": 1}])
async def test_m5_adm15_the_rollback_body_is_strict(
    client: httpx.AsyncClient,  # noqa: F811
    make_user: Any,
    make_session: Any,
    body: dict[str, Any],
) -> None:
    admin = await make_session(await make_user("admin"))
    response = await client.post(
        f"/v1/admin/documents/{DOC}/rollback",
        json=body,
        cookies=admin.cookies,
        headers={"X-CSRF-Token": admin.csrf_token, "Origin": "http://localhost:5173"},
    )
    assert response.status_code == 422


def test_m5_chat15_earlier_version_defaults_to_false() -> None:
    citation = ConversationCitationOut(label="S1", available=False)
    assert citation.earlier_version is False


@pytest.mark.parametrize(
    ("raw", "stored"),
    [
        (None, None),
        ("", None),
        ("   ", None),
        ("  Dana  ", "Dana"),
        ("x" * (DISPLAY_NAME_MAX_CHARS + 20), "x" * DISPLAY_NAME_MAX_CHARS),
    ],
)
def test_m5_display_name_is_capped_on_write(raw: str | None, stored: str | None) -> None:
    assert cap_display_name(raw) == stored

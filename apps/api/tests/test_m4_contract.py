"""M4-01 tests: the chat and Admin setting route contract (docs/contracts/chat-api.md).

A structural walk fails when a chat, conversation or AI-setting route appears that is not
registered here, so no route ships without a row in the authorization matrix (M4-AC23). The
behavioral walk then runs every route as anonymous, Demo, registered and Admin callers, with and
without CSRF and Origin. Every route is a stub that answers 501 ``NOT_IMPLEMENTED`` after the
checks; the slices replace the stub and keep these tests.

PENDING in later slices (recorded, not claimed here):
- M4-AC04/AC11/AC12: conversation ownership, department scoping and Demo isolation need the store
  (M4-04a) and are tested there with real rows.
- M4-AC01/AC02/AC08/AC10/AC15: the retriever matrix, the embedding-space rule, citation validation
  and revocation need the retriever and the orchestration (M4-02a, M4-03a, M4-03c).
- M4-AC13/AC14/AC26 to AC29: quota order, the three-state gate against the database and stopping
  running streams need M4-04b, M4-04c and M4-03c. The pure gate rule is tested in
  packages/backend_core/tests/test_m4_contracts.py.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from knowserve_api.app import create_app
from knowserve_core.clock import FakeClock
from knowserve_core.object_store import FakeObjectStore
from knowserve_core.ratelimit_pg import PostgresRateLimiter
from knowserve_core.settings import Settings
from knowserve_core.testing import DEPARTMENT_IDS

pytestmark = [pytest.mark.m4, pytest.mark.chat, pytest.mark.api, pytest.mark.integration]

FIN = uuid.UUID(DEPARTMENT_IDS["finance"])
CONVERSATION = "00000000-0000-4000-8000-0000000000c1"

# (method, path template, writes?, needs an active department?, admin only?)
ROUTES: tuple[tuple[str, str, bool, bool, bool], ...] = (
    ("POST", "/v1/chat/stream", True, True, False),
    ("GET", "/v1/chat/status", False, False, False),
    ("GET", "/v1/conversations", False, True, False),
    ("GET", "/v1/conversations/{conversation_id}", False, True, False),
    ("PATCH", "/v1/conversations/{conversation_id}", True, True, False),
    ("DELETE", "/v1/conversations/{conversation_id}", True, True, False),
    ("POST", "/v1/conversations/{conversation_id}/stop", True, True, False),
    ("GET", "/v1/admin/ai-chat", False, False, True),
    ("PUT", "/v1/admin/ai-chat", True, False, True),
)
CHAT_PREFIXES = ("/v1/chat", "/v1/conversations", "/v1/admin/ai-chat")


def _app(engine: AsyncEngine, clock: FakeClock, **overrides: Any) -> FastAPI:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        api_allowed_origins=["http://localhost:5173"],
        **overrides,
    )
    return create_app(
        settings,
        engine=engine,
        rate_limiter=PostgresRateLimiter(clock),
        clock=clock,
        object_store=FakeObjectStore(),
    )


@pytest_asyncio.fixture
async def app(engine: AsyncEngine, clock: FakeClock) -> FastAPI:
    return _app(engine, clock)


@pytest_asyncio.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://api.test"
    ) as c:
        yield c


def _json_body(method: str, path: str) -> dict[str, Any]:
    if path == "/v1/chat/stream":
        return {"json": {"message": "How many vacation days do I get?"}}
    if path == "/v1/admin/ai-chat" and method == "PUT":
        return {"json": {"state": "admin_only"}}
    if method == "PATCH":
        return {"json": {"title": "Vacation"}}
    return {}


async def _call(
    client: httpx.AsyncClient,
    method: str,
    path: str,
    *,
    session: Any = None,
    csrf: bool = True,
    origin: str | None = None,
    body: dict[str, Any] | None = None,
    path_value: str = CONVERSATION,
) -> httpx.Response:
    headers: dict[str, str] = {}
    cookies = None
    if session is not None:
        cookies = session.cookies
        if csrf:
            headers["X-CSRF-Token"] = session.csrf_token
        headers["Origin"] = origin or "http://localhost:5173"
    kwargs = _json_body(method, path) if body is None else body
    return await client.request(
        method,
        path.format(conversation_id=path_value),
        headers=headers,
        cookies=cookies,
        **kwargs,
    )


def _chat_routes(app: FastAPI) -> set[tuple[str, str]]:
    paths = app.openapi()["paths"]
    return {
        (method.upper(), path)
        for path, operations in paths.items()
        if path.startswith(CHAT_PREFIXES)
        for method in operations
    }


async def test_m4_ac23_no_unregistered_chat_route(app: FastAPI) -> None:
    assert _chat_routes(app) == {(m, p) for m, p, *_ in ROUTES}


@pytest.mark.parametrize(("method", "path", "writes", "needs_dept", "admin_only"), ROUTES)
async def test_m4_ac23_every_route_needs_a_session(
    client: httpx.AsyncClient,
    method: str,
    path: str,
    writes: bool,
    needs_dept: bool,
    admin_only: bool,
) -> None:
    response = await _call(client, method, path)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


@pytest.mark.parametrize(
    ("method", "path"), [(m, p) for m, p, _, _, admin_only in ROUTES if admin_only]
)
async def test_m4_adm19_the_setting_routes_refuse_demo_and_registered_users(
    client: httpx.AsyncClient, make_user: Any, make_session: Any, method: str, path: str
) -> None:
    for kind in ("demo", "registered"):
        session = await make_session(await make_user(kind), department_id=FIN)
        response = await _call(client, method, path, session=session)
        assert response.status_code == 403, f"{method} {path} allowed a {kind} user"
        assert response.json()["error"]["code"] == "FORBIDDEN"


@pytest.mark.parametrize(
    ("method", "path"), [(m, p) for m, p, writes, _, admin_only in ROUTES if writes]
)
async def test_m4_auth14_mutations_need_the_csrf_token_and_an_allowed_origin(
    client: httpx.AsyncClient, make_user: Any, make_session: Any, method: str, path: str
) -> None:
    admin_route = path.startswith("/v1/admin")
    session = await make_session(
        await make_user("admin" if admin_route else "registered"), department_id=FIN
    )
    no_csrf = await _call(client, method, path, session=session, csrf=False)
    assert no_csrf.status_code == 403
    assert no_csrf.json()["error"]["code"] == "CSRF_INVALID"
    bad_origin = await _call(client, method, path, session=session, origin="https://evil.example")
    assert bad_origin.status_code == 403
    assert bad_origin.json()["error"]["code"] == "ORIGIN_INVALID"


@pytest.mark.parametrize(
    ("method", "path"), [(m, p) for m, p, _, needs_dept, _ in ROUTES if needs_dept]
)
async def test_m4_chat05_routes_need_an_active_department(
    client: httpx.AsyncClient, make_user: Any, make_session: Any, method: str, path: str
) -> None:
    session = await make_session(await make_user("registered"), department_id=None)
    response = await _call(client, method, path, session=session)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ACTIVE_DEPARTMENT_REQUIRED"


@pytest.mark.parametrize(("method", "path", "writes", "needs_dept", "admin_only"), ROUTES)
async def test_m4_authorized_callers_reach_the_ai_gate_on_the_stream_route(
    client: httpx.AsyncClient,
    make_user: Any,
    make_session: Any,
    method: str,
    path: str,
    writes: bool,
    needs_dept: bool,
    admin_only: bool,
) -> None:
    """Authorization passes and the default state (``disabled``) refuses with a plain 503. The
    full stream behavior is in ``test_m4_stream.py``."""
    if admin_only or path != "/v1/chat/stream":
        return  # implemented in M4-04a to c: behavior in their own test files
    kinds = ("demo", "registered", "admin")
    for kind in kinds:
        session = await make_session(await make_user(kind), department_id=FIN)
        response = await _call(client, method, path, session=session)
        assert response.status_code == 503, f"{method} {path} as {kind}"
        assert response.json()["error"]["code"] == "AI_UNAVAILABLE"


async def test_m4_sec17_the_admin_setting_routes_need_no_active_department(
    client: httpx.AsyncClient, make_user: Any, make_session: Any
) -> None:
    admin = await make_session(await make_user("admin"), department_id=None)
    response = await _call(client, "GET", "/v1/admin/ai-chat", session=admin)
    assert response.status_code == 200  # not 409


# --- Request validation (M4-AC05) ---------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"message": ""},
        {"message": "   \n\t "},
        {"message": "x" * 2001},
        {"message": "hi", "department_id": str(FIN)},
        {"message": "hi", "model": "openai/gpt-4o"},
        {"message": "hi", "user_id": str(uuid.uuid4())},
        {"message": "hi", "conversation_id": "not-a-uuid"},
        {"message": 7},
    ],
)
async def test_m4_ac05_the_stream_request_rejects_bad_bodies_with_422(
    client: httpx.AsyncClient, make_user: Any, make_session: Any, body: dict[str, Any]
) -> None:
    session = await make_session(await make_user("registered"), department_id=FIN)
    response = await _call(client, "POST", "/v1/chat/stream", session=session, body={"json": body})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize(
    "body",
    [
        {"message": "x"},
        {"message": "x" * 2000},
        {"message": "  padded question  "},
    ],
)
async def test_m4_ac05_the_stream_request_accepts_valid_bodies(
    client: httpx.AsyncClient, make_user: Any, make_session: Any, body: dict[str, Any]
) -> None:
    session = await make_session(await make_user("registered"), department_id=FIN)
    response = await _call(client, "POST", "/v1/chat/stream", session=session, body={"json": body})
    assert response.status_code == 503  # passed validation, reached the AI gate


async def test_m4_ac05_no_department_is_409_before_any_other_work(
    client: httpx.AsyncClient, make_user: Any, make_session: Any
) -> None:
    session = await make_session(await make_user("demo"), department_id=None)
    response = await _call(client, "POST", "/v1/chat/stream", session=session)
    assert response.status_code == 409


@pytest.mark.parametrize(
    "body",
    [{}, {"state": "on"}, {"state": "ENABLED"}, {"state": True}, {"state": "enabled", "x": 1}],
)
async def test_m4_adm19_the_setting_request_accepts_only_the_three_states(
    client: httpx.AsyncClient, make_user: Any, make_session: Any, body: dict[str, Any]
) -> None:
    admin = await make_session(await make_user("admin"))
    response = await _call(client, "PUT", "/v1/admin/ai-chat", session=admin, body={"json": body})
    assert response.status_code == 422


@pytest.mark.parametrize("state", ["disabled", "admin_only", "enabled"])
async def test_m4_adm19_the_setting_request_accepts_each_state(
    client: httpx.AsyncClient, make_user: Any, make_session: Any, state: str
) -> None:
    admin = await make_session(await make_user("admin"))
    response = await _call(
        client, "PUT", "/v1/admin/ai-chat", session=admin, body={"json": {"state": state}}
    )
    assert response.status_code == 200


@pytest.mark.parametrize("title", ["", "   ", "x" * 121])
async def test_m4_chat14_rename_validates_the_title(
    client: httpx.AsyncClient, make_user: Any, make_session: Any, title: str
) -> None:
    session = await make_session(await make_user("registered"), department_id=FIN)
    response = await _call(
        client,
        "PATCH",
        "/v1/conversations/{conversation_id}",
        session=session,
        body={"json": {"title": title}},
    )
    assert response.status_code == 422


# --- Uniform 404 for a malformed conversation id (like OPEN-28 Q7) ------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [(m, p) for m, p, *_ in ROUTES if "{conversation_id}" in p],
)
async def test_m4_sec02_malformed_conversation_id_is_404_after_the_auth_checks(
    client: httpx.AsyncClient, make_user: Any, make_session: Any, method: str, path: str
) -> None:
    bad = "not-a-uuid"
    assert (await _call(client, method, path, path_value=bad)).status_code == 401
    no_dept = await make_session(await make_user("registered"), department_id=None)
    assert (await _call(client, method, path, session=no_dept, path_value=bad)).status_code == 409
    session = await make_session(await make_user("registered"), department_id=FIN)
    response = await _call(client, method, path, session=session, path_value=bad)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CONVERSATION_NOT_FOUND"


# --- Contract shape (OpenAPI) -------------------------------------------------------------------


async def test_m4_openapi_stream_route_documents_event_stream_and_the_error_statuses(
    app: FastAPI,
) -> None:
    operation = app.openapi()["paths"]["/v1/chat/stream"]["post"]
    assert "text/event-stream" in operation["responses"]["200"]["content"]
    assert {"401", "403", "409", "422", "429", "503"} <= set(operation["responses"])
    description = operation["responses"]["200"]["description"]
    for name in ("searching", "generating", "delta", "done", "error"):
        assert name in description


async def test_m4_chat09_the_stream_request_has_no_department_user_or_model_field(
    app: FastAPI,
) -> None:
    schema = app.openapi()["components"]["schemas"]["ChatStreamRequest"]
    assert set(schema["properties"]) == {"conversation_id", "message"}
    assert schema["additionalProperties"] is False
    assert schema["properties"]["message"]["maxLength"] == 2000


async def test_m4_openapi_lists_the_states_and_the_status_reasons(app: FastAPI) -> None:
    schemas = app.openapi()["components"]["schemas"]
    assert schemas["AiChatSettingResponse"]["properties"]["state"]["enum"] == [
        "disabled",
        "admin_only",
        "enabled",
    ]
    # Since M6 the request may set the state, the mode or both, so ``state`` is optional.
    request_state = schemas["AiChatSettingRequest"]["properties"]["state"]["anyOf"]
    assert {"enum": ["disabled", "admin_only", "enabled"], "type": "string"} in request_state
    assert set(schemas["ChatStatusResponse"]["properties"]["reason"]["enum"]) == {
        "ok",
        "ai_disabled",
        "admin_only",
        "emergency_override",
        "global_quota",
        "user_quota",
        "budget",
        # M6 decision 9: the conversational design's allowance and message cap.
        "user_allowance",
        "message_cap",
    }
    citation = schemas["ConversationCitationOut"]["properties"]
    assert {"label", "available", "earlier_version", "document_id", "page", "title"} == set(
        citation
    )


async def test_m4_chat_error_codes_are_in_the_openapi_error_envelope(app: FastAPI) -> None:
    # The envelope is shared; the new codes are plain strings in `error.code`, so the contract
    # lists them in docs/contracts/chat-api.md and the test pins the statuses they use.
    paths = app.openapi()["paths"]
    assert "404" in paths["/v1/conversations/{conversation_id}"]["get"]["responses"]
    assert "429" in paths["/v1/chat/stream"]["post"]["responses"]

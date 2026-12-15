"""M4-03c tests: the chat stream route (CHAT-01 to CHAT-12, CHAT-19, M4-AC01, AC02, AC06, AC08,
AC13, AC28, AC36, the local part of AC30, SEC-17; plan 7.1).

Real ``create_app``, PostgreSQL and the real retriever. The chat model is the scripted
``FakeChatModel`` and the query embedder returns a controlled vector, so a forbidden chunk can be
the nearest neighbour of every query. No provider call is made.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from knowserve_api.app import create_app
from knowserve_api.chat.embedder import QueryEmbedder
from knowserve_api.chat.prompt import not_found_text
from knowserve_api.chat.store import PostgresChatStore
from knowserve_api.chat.stream import ChatRuntime, admit, run_stream
from knowserve_core.ai_settings import write_ai_chat_state
from knowserve_core.chat_interfaces import ChatUsage
from knowserve_core.chat_model import FakeChatModel
from knowserve_core.clock import FakeClock
from knowserve_core.embeddings import EmbeddingError
from knowserve_core.ingestion_contract import EMBEDDING_DIMENSIONS, build_index_identity
from knowserve_core.logging import JsonFormatter
from knowserve_core.models import (
    AiUsageDaily,
    AiUsageEvent,
    ChatCitation,
    ChatMessage,
    ChatStreamLease,
    Conversation,
    Document,
    DocumentChunk,
    DocumentRevision,
    UsageCounter,
    User,
)
from knowserve_core.object_store import FakeObjectStore
from knowserve_core.settings import Settings
from knowserve_core.stream_admission import PostgresStreamAdmission
from knowserve_core.testing import DEPARTMENT_IDS, make_document

pytestmark = [pytest.mark.m4, pytest.mark.chat, pytest.mark.api, pytest.mark.integration]

FIN = uuid.UUID(DEPARTMENT_IDS["finance"])
MODEL = "text-embedding-3-small"
QUERY = [1.0] + [0.0] * (EMBEDDING_DIMENSIONS - 1)
Factory = async_sessionmaker[AsyncSession]
MakeUser = Callable[..., Awaitable[User]]


def vector(similarity: float) -> list[float]:
    rest = math.sqrt(max(0.0, 1.0 - similarity * similarity))
    return [similarity, rest] + [0.0] * (EMBEDDING_DIMENSIONS - 2)


class ControlledProvider:
    model = MODEL
    dimensions = EMBEDDING_DIMENSIONS

    def __init__(self, *, delay: float = 0.0, fail: bool = False) -> None:
        self.delay = delay
        self.fail = fail
        self.calls = 0

    async def embed(self, texts: Any) -> list[list[float]]:
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise EmbeddingError("controlled failure")
        return [QUERY for _ in texts]


def _settings(**overrides: Any) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        api_allowed_origins=["http://localhost:5173"],
        llm_provider="fake",
        embedding_provider="fake",
        **overrides,
    )


async def _state(factory: Factory, state: str) -> None:
    async with factory() as session, session.begin():
        await write_ai_chat_state(session, state, updated_by=None)  # type: ignore[arg-type]


async def _indexed(
    factory: Factory,
    *,
    title: str,
    owner: str = "finance",
    allowed: tuple[str, ...] = ("finance",),
    similarity: float = 0.9,
    page: int = 1,
    chunk_text: str | None = None,
) -> Document:
    async with factory() as session:
        doc = await make_document(
            session, owner=owner, allowed=allowed, status="ready", title=title
        )
        await session.refresh(doc)
        session.add(
            DocumentChunk(
                id=uuid.uuid4(),
                document_id=doc.id,
                revision_id=doc.current_revision_id,
                page=page,
                ordinal=0,
                text=chunk_text or f"{title} body text",
                token_count=10,
                embedding=vector(similarity),
            )
        )
        await session.execute(
            update(DocumentRevision)
            .where(DocumentRevision.id == doc.current_revision_id)
            .values(
                embedding_model=MODEL,
                index_identity=build_index_identity(MODEL, EMBEDDING_DIMENSIONS, 512, 64),
            )
        )
        await session.commit()
        return doc


def _events(body: str) -> list[tuple[str, dict[str, Any]]]:
    out: list[tuple[str, dict[str, Any]]] = []
    for block in body.split("\n\n"):
        lines = [ln for ln in block.split("\n") if ln and not ln.startswith(":")]
        if not lines:
            continue
        name = next(ln[7:] for ln in lines if ln.startswith("event: "))
        data = next(ln[6:] for ln in lines if ln.startswith("data: "))
        out.append((name, json.loads(data)))
    return out


def _names(body: str) -> list[str]:
    return [name for name, _ in _events(body)]


class Rig:
    def __init__(self, app: FastAPI, client: httpx.AsyncClient, model: FakeChatModel) -> None:
        self.app, self.client, self.model = app, client, model

    async def ask(self, session: Any, message: str = "What is the policy?", **extra: Any):  # type: ignore[no-untyped-def]
        return await self.client.post(
            "/v1/chat/stream",
            json={"message": message, **extra},
            cookies=session.cookies,
            headers={"X-CSRF-Token": session.csrf_token, "Origin": "http://localhost:5173"},
        )


@pytest_asyncio.fixture
async def make_rig(engine: AsyncEngine, clock: FakeClock, session_factory: Factory):  # type: ignore[no-untyped-def]
    opened: list[httpx.AsyncClient] = []

    async def _make(
        *,
        model: FakeChatModel | None = None,
        provider: ControlledProvider | None = None,
        state: str = "enabled",
        object_store: Any = None,
        **settings: Any,
    ) -> Rig:
        cfg = _settings(**settings)
        app = create_app(cfg, engine=engine, clock=clock, object_store=object_store)
        chosen = model or FakeChatModel()
        app.state.chat_runtime = ChatRuntime(
            model=chosen,
            embedder=QueryEmbedder(provider or ControlledProvider(), 30.0),  # type: ignore[arg-type]
        )
        await _state(session_factory, state)
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://api.test"
        )
        opened.append(client)
        return Rig(app, client, chosen)

    yield _make
    for client in opened:
        await client.aclose()


async def _count(engine: AsyncEngine, table: Any) -> int:
    async with engine.connect() as conn:
        return len((await conn.execute(select(table))).all())


async def _daily(engine: AsyncEngine) -> tuple[int, int]:
    async with engine.connect() as conn:
        row = (
            await conn.execute(select(AiUsageDaily.used, AiUsageDaily.cost_micro_usd))
        ).one_or_none()
    return (row[0], row[1]) if row else (0, 0)


async def test_m4_ac06_a_cited_answer_streams_in_order_and_is_stored(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    doc = await _indexed(session_factory, title="Expense policy")
    rig = await make_rig(model=FakeChatModel(["Claims are paid ", "monthly [S1]."]))
    session = await make_session(await make_user("registered"), department_id=FIN)
    response = await rig.ask(session)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = _events(response.text)
    names = [n for n, _ in events]
    assert names[0] == "searching" and names[1] == "generating" and names[-1] == "done"
    assert names.count("done") == 1 and "error" not in names
    done = events[-1][1]
    assert done["text"] == "Claims are paid monthly [S1]."
    assert [(c["label"], c["document_id"], c["page"]) for c in done["citations"]] == [
        ("S1", str(doc.id), 1)
    ]
    assert done["usage_available"] is True
    async with engine.connect() as conn:
        message = (
            await conn.execute(
                select(ChatMessage.status, ChatMessage.content).where(
                    ChatMessage.id == uuid.UUID(done["message_id"])
                )
            )
        ).one()
        assert (message.status, message.content) == ("done", "Claims are paid monthly [S1].")
        assert len((await conn.execute(select(ChatCitation))).all()) == 1
    assert await _count(engine, ChatStreamLease) == 0  # the lease is released
    used, cost = await _daily(engine)
    assert used == 1 and 0 < cost < 800  # reserved worst case swapped for the actual cost
    async with engine.connect() as conn:
        event = (await conn.execute(select(AiUsageEvent.outcome, AiUsageEvent.tokens_in))).one()
    assert (event.outcome, event.tokens_in) == ("done", 100)


async def test_m4_ac01_a_forbidden_nearest_neighbour_is_never_in_the_prompt_or_citations(
    make_rig: Any, make_user: MakeUser, make_session: Any, session_factory: Factory
) -> None:
    await _indexed(
        session_factory,
        title="Legal secret",
        owner="legal",
        allowed=("legal",),
        similarity=1.0,
        chunk_text="TOPSECRET-LEGAL",
    )
    ok = await _indexed(session_factory, title="Finance guide", similarity=0.8)
    model = FakeChatModel(["See [S1]."])
    rig = await make_rig(model=model)
    session = await make_session(await make_user("registered"), department_id=FIN)
    events = _events((await rig.ask(session)).text)
    assert events[-1][0] == "done"
    assert [c["document_id"] for c in events[-1][1]["citations"]] == [str(ok.id)]
    assert "TOPSECRET-LEGAL" not in json.dumps([m.content for m in model.prompts[0]])


async def test_m4_ac08_invented_labels_are_removed_from_text_and_citations(
    make_rig: Any, make_user: MakeUser, make_session: Any, session_factory: Factory
) -> None:
    await _indexed(session_factory, title="Policy")
    rig = await make_rig(model=FakeChatModel(["It is true [S1] and also [S9] and [S01]."]))
    session = await make_session(await make_user("registered"), department_id=FIN)
    done = _events((await rig.ask(session)).text)[-1][1]
    assert done["text"] == "It is true [S1] and also and."
    assert [c["label"] for c in done["citations"]] == ["S1"]


async def test_m4_chat08_nothing_above_the_threshold_gives_the_fixed_text_and_no_model_call(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    engine: AsyncEngine,
    session_factory: Factory,
) -> None:
    await _indexed(session_factory, title="Weak", similarity=0.1)
    model = FakeChatModel()
    rig = await make_rig(model=model)
    session = await make_session(await make_user("registered"), department_id=FIN)
    events = _events((await rig.ask(session)).text)
    assert [n for n, _ in events] == ["searching", "done"]
    assert events[-1][1]["citations"] == [] and model.calls == 0
    assert (await _daily(engine))[1] == 0  # the reservation was released
    async with engine.connect() as conn:
        assert (await conn.execute(select(AiUsageEvent.outcome))).scalar_one() == "not_found"
        saved = (
            await conn.execute(
                select(ChatMessage.status, ChatMessage.content).where(
                    ChatMessage.id == uuid.UUID(events[-1][1]["message_id"])
                )
            )
        ).one()
    # M4-AC09: the fixed, localized "not found" text is saved as a finished message.
    assert (saved.status, saved.content) == ("done", not_found_text("en"))
    assert events[-1][1]["text"] == not_found_text("en")


async def test_m4_ac26_a_disabled_state_refuses_before_any_work(
    make_rig: Any, make_user: MakeUser, make_session: Any, engine: AsyncEngine
) -> None:
    provider = ControlledProvider()
    rig = await make_rig(state="disabled", provider=provider)
    session = await make_session(await make_user("admin"), department_id=FIN)
    response = await rig.ask(session)
    assert (response.status_code, response.json()["error"]["code"]) == (503, "AI_UNAVAILABLE")
    assert provider.calls == 0 and rig.model.calls == 0
    assert await _daily(engine) == (0, 0)  # no quota used (a gate refusal never reads it)
    assert await _count(engine, ChatStreamLease) == 0


async def test_m4_ac26_admin_only_lets_the_admin_through_and_not_a_registered_user(
    make_rig: Any, make_user: MakeUser, make_session: Any, session_factory: Factory
) -> None:
    await _indexed(session_factory, title="Policy")
    rig = await make_rig(state="admin_only")
    admin = await make_session(await make_user("admin"), department_id=FIN)
    other = await make_session(await make_user("registered"), department_id=FIN)
    assert _names((await rig.ask(admin)).text)[-1] == "done"
    assert (await rig.ask(other)).status_code == 503


async def test_m4_sec17_admin_only_admin_gets_nothing_from_another_department(
    make_rig: Any, make_user: MakeUser, make_session: Any, session_factory: Factory
) -> None:
    """SEC-17 with CHAT-20 (M4-AC26): under ``admin_only`` the Admin asks in Finance about a
    document shared only with Legal. It is the nearest neighbour of every query, yet the Admin
    gets the "not found" answer with no model call, and once a Finance document exists only that
    one reaches the prompt and the citations. ``admin_only`` admits the Admin; it grants nothing."""
    await _indexed(
        session_factory,
        title="Legal only",
        owner="legal",
        allowed=("legal",),
        similarity=1.0,
        chunk_text="TOPSECRET-LEGAL",
    )
    model = FakeChatModel(["See [S1]."])
    rig = await make_rig(model=model, state="admin_only")
    admin = await make_session(await make_user("admin"), department_id=FIN)

    events = _events((await rig.ask(admin)).text)
    assert [n for n, _ in events] == ["searching", "done"]
    assert events[-1][1]["citations"] == [] and model.calls == 0

    finance = await _indexed(session_factory, title="Finance guide", similarity=0.8)
    events = _events((await rig.ask(admin)).text)
    assert events[-1][0] == "done"
    assert [c["document_id"] for c in events[-1][1]["citations"]] == [str(finance.id)]
    assert "TOPSECRET-LEGAL" not in json.dumps([m.content for m in model.prompts[0]])


async def _until(check: Callable[[], bool], within: float = 15.0) -> None:
    """Wait until ``check()`` holds. Tests wait on a state (a stream has reached the model), not
    a fixed sleep, so a slower machine or database cannot reorder the steps."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + within
    while not check():
        assert loop.time() < deadline, "condition not reached in time"
        await asyncio.sleep(0.02)


async def _no_backends_soon(engine: AsyncEngine, within: float = 0.5) -> bool:
    """True once no other session is open, polling for up to ``within`` seconds. A connection the
    client just closed can stay in ``pg_stat_activity`` for a few milliseconds while its backend
    exits; a connection held through generation would stay for the whole model call."""
    deadline = asyncio.get_running_loop().time() + within
    while True:
        if await _other_backends(engine) == 0:
            return True
        if asyncio.get_running_loop().time() >= deadline:
            return False
        await asyncio.sleep(0.05)


async def _other_backends(engine: AsyncEngine) -> int:
    """Database sessions open on the test database besides the one asking (the test engine uses no
    pool, so an idle stream holds none)."""
    async with engine.connect() as conn:
        return (
            await conn.execute(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND pid <> pg_backend_pid()"
                )
            )
        ).scalar_one()


async def test_m4_ac30_twenty_concurrent_streams_complete_and_clean_up(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    """M4-AC30, local part: 20 streams at once with the scripted fake model (the default global
    limit). All 20 are admitted, the 21st user is refused with CHAT_BUSY and leaves no lease, no
    stream holds a database connection while it waits on the model, and afterwards every lease
    is released and every answer, budget unit and usage event is settled. This does not replace
    the production 20-connection check through the Pages proxy (plan 12.2 step 8)."""
    await _indexed(session_factory, title="Policy")
    model = FakeChatModel(["a ", "b ", "c [S1]."], delay_seconds=0.8)
    rig = await make_rig(model=model)
    sessions = [
        await make_session(await make_user("registered"), department_id=FIN) for _ in range(20)
    ]
    late = await make_session(await make_user("registered"), department_id=FIN)

    tasks = [asyncio.ensure_future(rig.ask(s)) for s in sessions]
    await _until(lambda: model.calls == 20)
    assert model.calls == 20, "all 20 streams should reach the model"
    assert await _count(engine, ChatStreamLease) == 20
    # Every stream is now waiting on the model: none holds a database connection.
    assert await _no_backends_soon(engine)
    assert model.completed == 0  # ...checked while the streams are still generating

    refused = await rig.ask(late)
    assert (refused.status_code, refused.json()["error"]["code"]) == (429, "CHAT_BUSY")
    assert await _count(engine, ChatStreamLease) == 20  # the refusal left no row

    responses = await asyncio.gather(*tasks)
    assert all(r.status_code == 200 for r in responses)
    assert all(_names(r.text)[-1] == "done" for r in responses)
    assert model.completed == 20 and model.cancelled == 0
    assert await _count(engine, ChatStreamLease) == 0
    async with engine.connect() as conn:
        statuses = (
            (await conn.execute(select(ChatMessage.status).where(ChatMessage.role == "assistant")))
            .scalars()
            .all()
        )
        outcomes = (await conn.execute(select(AiUsageEvent.outcome))).scalars().all()
    assert sorted(statuses) == ["done"] * 20
    assert sorted(outcomes) == ["done"] * 20
    assert (await _daily(engine))[0] == 20  # the refused request used no question
    assert await _no_backends_soon(engine)


async def _drive(
    app: FastAPI,
    session: Any,
    *,
    disconnect_on: str | None = None,
    sink: list[tuple[float, str]] | None = None,
) -> tuple[int | None, list[tuple[float, str]]]:
    """POST one chat request straight to the ASGI app and timestamp every body chunk (httpx's
    ``ASGITransport`` buffers the whole response, so it can measure neither the first event nor
    a disconnect). The scope declares ASGI spec 2.3, as uvicorn 0.54 does, so Starlette watches
    ``receive`` for ``http.disconnect``. With ``disconnect_on`` set, the client leaves the first
    time that event arrives, which is what a closed browser tab does."""
    loop = asyncio.get_running_loop()
    body = json.dumps({"message": "What is the policy?"}).encode()
    cookie = "; ".join(f"{k}={v}" for k, v in session.cookies.items())
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "https",
        "path": "/v1/chat/stream",
        "raw_path": b"/v1/chat/stream",
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"host", b"api.test"),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (b"cookie", cookie.encode()),
            (b"x-csrf-token", session.csrf_token.encode()),
            (b"origin", b"http://localhost:5173"),
        ],
        "client": ("127.0.0.1", 50000),
        "server": ("api.test", 443),
    }
    gone = asyncio.Event()
    request_sent = False
    status: int | None = None
    chunks: list[tuple[float, str]] = sink if sink is not None else []
    started = loop.time()

    async def receive() -> dict[str, Any]:
        nonlocal request_sent
        if not request_sent:
            request_sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        await gone.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]
        elif message["type"] == "http.response.body" and message.get("body"):
            if gone.is_set():
                return
            piece = message["body"].decode()
            chunks.append((loop.time() - started, piece))
            if disconnect_on and f"event: {disconnect_on}\n" in piece:
                gone.set()

    await app(scope, receive, send)  # type: ignore[arg-type]
    return status, chunks


async def test_m4_ac30_twenty_streams_with_five_disconnects_keep_order_and_settle_everything(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    """M4-AC30, local part, the items the first AC30 test leaves out: 20 concurrent streams of
    20 users where 5 clients disconnect after their first delta. The other 15 deliver every
    event in contract order. The 5 have their provider calls cancelled and are saved and counted
    as ``aborted``. No database connection is held while the streams wait on the model, every
    lease is released. Time to first event is measured against a single stream on the same
    setup, and peak Python memory in a second round of 20 under ``tracemalloc`` (kept out of the
    timed round because it slows Python several times over). The Firebase Auth Emulator is not
    used: sessions come from the session fixture (see ``docs/milestones/M4/traceability.md``).
    Timings here include the test engine's new connection per session (null pool) to Docker
    PostgreSQL, so they are not production figures."""
    import statistics
    import tracemalloc

    await _indexed(session_factory, title="Policy")
    model = FakeChatModel(["a ", "b ", "c ", "d [S1]."], delay_seconds=0.6)
    rig = await make_rig(model=model)
    solo = await make_session(await make_user("registered"), department_id=FIN)
    sessions = [
        await make_session(await make_user("registered"), department_id=FIN) for _ in range(20)
    ]
    leaving = set(range(5))

    _, solo_chunks = await _drive(rig.app, solo)
    single = solo_chunks[0][0]
    model.calls = model.completed = model.cancelled = 0

    tasks = [
        asyncio.ensure_future(_drive(rig.app, s, disconnect_on="delta" if i in leaving else None))
        for i, s in enumerate(sessions)
    ]
    await _until(lambda: model.calls == 20)
    assert model.calls == 20
    assert await _no_backends_soon(engine)  # nothing held while waiting on the model
    assert model.completed == 0  # ...checked while the streams are still generating
    results = await asyncio.wait_for(asyncio.gather(*tasks), 30)

    first_event = [chunks[0][0] for _, chunks in results]
    for i, (status, chunks) in enumerate(results):
        assert status == 200, i
        names = _names("".join(piece for _, piece in chunks))
        assert names[:2] == ["searching", "generating"], (i, names)
        if i in leaving:
            assert "done" not in names and "error" not in names, (i, names)
        else:
            assert names[-1] == "done" and names.count("done") == 1, (i, names)
            assert set(names[2:-1]) == {"delta"}, (i, names)
    assert model.cancelled == 5 and model.completed == 15

    async with engine.connect() as conn:
        statuses = (
            (await conn.execute(select(ChatMessage.status).where(ChatMessage.role == "assistant")))
            .scalars()
            .all()
        )
        outcomes = (await conn.execute(select(AiUsageEvent.outcome))).scalars().all()
    assert sorted(statuses) == ["aborted"] * 5 + ["done"] * 16  # 16: the single stream too
    assert sorted(outcomes) == ["aborted"] * 5 + ["done"] * 16
    assert await _count(engine, ChatStreamLease) == 0
    assert await _no_backends_soon(engine)

    tracemalloc.start()
    try:
        again = await asyncio.wait_for(asyncio.gather(*(_drive(rig.app, s) for s in sessions)), 60)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert all(_names("".join(p for _, p in c))[-1] == "done" for _, c in again)
    assert await _count(engine, ChatStreamLease) == 0

    # Recorded in traceability.md; the bounds only catch a gross regression on this fake setup.
    print(
        f"AC30 local: first event single {single:.3f} s; with 20 concurrent median "
        f"{statistics.median(first_event):.3f} s, max {max(first_event):.3f} s; peak traced "
        f"memory for 20 streams {peak / 2**20:.1f} MiB"
    )
    assert max(first_event) < 10.0
    assert peak < 64 * 2**20


async def test_m4_ac36_a_second_stream_for_the_same_user_is_chat_busy(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    await _indexed(session_factory, title="Policy")
    model = FakeChatModel(["a ", "b ", "c [S1]"], delay_seconds=0.3)
    rig = await make_rig(model=model)
    user = await make_user("registered")
    session = await make_session(user, department_id=FIN)
    first = asyncio.ensure_future(rig.ask(session))
    await _until(lambda: model.calls == 1)  # the first stream holds its lease
    second = await rig.ask(session)
    assert (second.status_code, second.json()["error"]["code"]) == (429, "CHAT_BUSY")
    assert _names((await first).text)[-1] == "done"
    assert await _count(engine, ChatStreamLease) == 0
    assert (await _daily(engine))[0] == 1  # the refused request used no question


async def test_m4_ac13_an_exhausted_user_quota_refuses_with_429_and_frees_the_lease(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    await _indexed(session_factory, title="Policy")
    rig = await make_rig(quota_registered_daily=1)
    session = await make_session(await make_user("registered"), department_id=FIN)
    assert _names((await rig.ask(session)).text)[-1] == "done"
    refused = await rig.ask(session)
    assert (refused.status_code, refused.json()["error"]["code"]) == (429, "QUOTA_EXCEEDED")
    assert await _count(engine, ChatStreamLease) == 0


async def test_m4_ac13_a_budget_refusal_gives_the_question_back(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    await _indexed(session_factory, title="Policy")
    rig = await make_rig(ai_daily_budget_usd=0.0001)  # below one worst-case call
    session = await make_session(await make_user("registered"), department_id=FIN)
    response = await rig.ask(session)
    assert (response.status_code, response.json()["error"]["code"]) == (503, "AI_UNAVAILABLE")
    assert await _daily(engine) == (0, 0)
    async with engine.connect() as conn:
        assert (await conn.execute(select(UsageCounter.count))).scalar_one() == 0
    assert await _count(engine, ChatStreamLease) == 0


async def test_m4_ac14_an_embedding_failure_ends_with_retrieval_failed_and_a_refund(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    await _indexed(session_factory, title="Policy")
    rig = await make_rig(provider=ControlledProvider(fail=True))
    session = await make_session(await make_user("registered"), department_id=FIN)
    events = _events((await rig.ask(session)).text)
    assert [n for n, _ in events] == ["searching", "error"]
    assert events[-1][1]["code"] == "RETRIEVAL_FAILED"
    assert rig.model.calls == 0
    assert await _daily(engine) == (0, 0)
    async with engine.connect() as conn:
        assert (
            await conn.execute(select(ChatMessage.status).where(ChatMessage.role == "assistant"))
        ).scalar_one() == "failed"


async def test_m4_chat12_a_model_failure_before_the_first_token_is_refunded(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    await _indexed(session_factory, title="Policy")
    rig = await make_rig(model=FakeChatModel(["x"], fail_after=0))
    session = await make_session(await make_user("registered"), department_id=FIN)
    events = _events((await rig.ask(session)).text)
    assert events[-1][0] == "error" and events[-1][1]["code"] == "GENERATION_FAILED"
    assert await _daily(engine) == (0, 0)


async def test_m4_chat12_a_failure_after_the_first_token_keeps_the_partial_and_counts_the_question(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    await _indexed(session_factory, title="Policy")
    rig = await make_rig(model=FakeChatModel(["Partial ", "answer"], fail_after=1, usage=None))
    session = await make_session(await make_user("registered"), department_id=FIN)
    events = _events((await rig.ask(session)).text)
    assert events[-1][0] == "error"
    assert "".join(d["text"] for n, d in events if n == "delta") == "Partial "
    assert (await _daily(engine))[0] == 1
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                select(ChatMessage.status, ChatMessage.content).where(
                    ChatMessage.role == "assistant"
                )
            )
        ).one()
    assert (row.status, row.content) == ("failed", "Partial ")


@pytest.mark.needs_two_connections
async def test_m4_ac06_the_cap_runs_from_admission_so_slow_work_after_it_times_out(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The 90 s total counts from the moment ``acquire`` returned (ADR 0015). Here the embedding
    alone takes longer than the cap, so the answer ends with ANSWER_TIMEOUT. The cleanup, which
    runs after the deadline and just before the terminal event, still finds the stream's own
    lease row, unexpired, so no other admission could have taken the slot (M4-AC06). The lease's
    lifetime is compared with real elapsed time, because the fake clock does not move."""
    seen: list[tuple[bool, float, float]] = []
    order: list[tuple[str, int, int]] = []
    received: list[tuple[float, str]] = []
    original = PostgresStreamAdmission.release

    async def watching_release(
        self: PostgresStreamAdmission, session: AsyncSession, *, lease_id: uuid.UUID
    ) -> None:
        expires = (
            await session.execute(
                select(ChatStreamLease.expires_at).where(ChatStreamLease.id == lease_id)
            )
        ).scalar_one_or_none()
        left = (expires - clock.now()).total_seconds() if expires else 0.0
        seen.append((expires is not None, left, asyncio.get_running_loop().time() - started))
        # The approved order (M4-AC06): the slot is released only after the message is saved
        # and the usage event recorded, and before the terminal event is yielded.
        message_status = (
            await session.execute(select(ChatMessage.status).where(ChatMessage.role == "assistant"))
        ).scalar_one()
        usage_rows = len((await session.execute(select(AiUsageEvent.id))).all())
        terminal = sum("event: error" in c or "event: done" in c for _, c in received)
        order.append((message_status, usage_rows, terminal))
        await original(self, session, lease_id=lease_id)

    monkeypatch.setattr(PostgresStreamAdmission, "release", watching_release)
    await _indexed(session_factory, title="Policy")
    rig = await make_rig(
        provider=ControlledProvider(delay=4.0),
        chat_max_stream_seconds=2,
        chat_first_token_timeout_seconds=1,
        chat_keepalive_seconds=1,
        chat_revalidate_seconds=1,
        chat_lease_grace_seconds=30,
    )
    session = await make_session(await make_user("registered"), department_id=FIN)
    started = asyncio.get_running_loop().time()
    await _drive(rig.app, session, sink=received)
    events = _events("".join(c for _, c in received))
    assert asyncio.get_running_loop().time() - started < 3.5
    assert events[-1][1]["code"] == "ANSWER_TIMEOUT"
    assert len(seen) == 1
    held, lifetime_left, at = seen[0]
    assert order == [("failed", 1, 0)]  # saved and counted first, no terminal event sent yet
    assert held, "the cleanup must still find the stream's lease row"
    assert at >= 2.0  # the cleanup ran after the 2 s deadline
    assert lifetime_left > at  # the lease had not expired when the cleanup ran
    assert await _count(engine, ChatStreamLease) == 0
    assert await _daily(engine) == (0, 0)  # nothing was spent, so it is refunded


async def test_m4_chat12_no_first_token_in_time_ends_with_answer_timeout_and_a_refund(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    await _indexed(session_factory, title="Policy")
    model = FakeChatModel(["late"], hang_after=0)
    rig = await make_rig(
        model=model,
        chat_max_stream_seconds=5,
        chat_first_token_timeout_seconds=1,
        chat_keepalive_seconds=1,
        chat_revalidate_seconds=1,
    )
    session = await make_session(await make_user("registered"), department_id=FIN)
    events = _events((await rig.ask(session)).text)
    assert events[-1][1]["code"] == "ANSWER_TIMEOUT"
    assert model.cancelled == 1  # the provider call was closed
    assert await _daily(engine) == (0, 0)


async def test_m4_ac28_revoking_the_state_stops_a_running_stream_within_the_revalidate_period(
    make_rig: Any, make_user: MakeUser, make_session: Any, session_factory: Factory
) -> None:
    await _indexed(session_factory, title="Policy")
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
    await _until(lambda: model.calls == 1)  # the stream is generating
    await _state(session_factory, "disabled")
    events = _events((await asyncio.wait_for(task, 10)).text)
    assert events[-1][0] == "error" and events[-1][1]["code"] == "AI_UNAVAILABLE"
    assert model.cancelled == 1


TRANSITIONS = [
    ("enabled", "admin_only", {"registered": "stopped", "admin": "continues"}),
    ("enabled", "disabled", {"registered": "stopped", "admin": "stopped"}),
    ("admin_only", "disabled", {"admin": "stopped"}),
]


@pytest.mark.parametrize(
    ("start", "to", "expected"), TRANSITIONS, ids=[f"{a}_to_{b}" for a, b, _ in TRANSITIONS]
)
async def test_m4_ac28_a_more_restrictive_state_stops_only_the_streams_it_no_longer_permits(
    start: str,
    to: str,
    expected: dict[str, str],
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    """M4-AC28: within the revalidation interval a stream the new state forbids has its provider
    call cancelled, ends with ``AI_UNAVAILABLE``, saves its partial text as ``failed``, records a
    ``failed`` usage event and frees its lease. A stream the new state still permits (the Admin
    under ``admin_only``) finishes, and an answer completed before the change is untouched."""
    await _indexed(session_factory, title="Policy")
    sessions = {
        "registered": await make_session(await make_user("registered"), department_id=FIN),
        "admin": await make_session(await make_user("admin"), department_id=FIN),
    }
    quick = await make_rig(model=FakeChatModel(["Earlier answer [S1]."]), state=start)
    earlier = _events((await quick.ask(sessions["admin"])).text)[-1][1]

    model = FakeChatModel(["w "] * 12, delay_seconds=0.25)
    rig = await make_rig(
        model=model,
        state=start,
        chat_revalidate_seconds=1,
        chat_max_stream_seconds=30,
        chat_first_token_timeout_seconds=5,
        chat_keepalive_seconds=5,
    )
    loop = asyncio.get_running_loop()
    tasks = {who: asyncio.ensure_future(rig.ask(sessions[who])) for who in expected}
    ended: dict[str, float] = {}
    for who, task in tasks.items():
        task.add_done_callback(lambda _t, who=who: ended.setdefault(who, loop.time()))
    await _until(lambda: model.calls == len(expected))  # every stream is generating
    changed = loop.time()
    await _state(session_factory, to)
    events = {who: _events((await asyncio.wait_for(t, 15)).text) for who, t in tasks.items()}

    stopped = [who for who, fate in expected.items() if fate == "stopped"]
    assert model.cancelled == len(stopped)
    for who in stopped:  # a 1 s interval plus the finalize stays inside the production 3 s
        assert ended[who] - changed < 3.0, (who, ended[who] - changed)
    async with engine.connect() as conn:
        for who, fate in expected.items():
            message_id = uuid.UUID(events[who][0][1]["message_id"])
            saved = (
                await conn.execute(
                    select(ChatMessage.status, ChatMessage.content, ChatMessage.failure_code).where(
                        ChatMessage.id == message_id
                    )
                )
            ).one()
            outcome = (
                await conn.execute(
                    select(AiUsageEvent.outcome).where(AiUsageEvent.message_id == message_id)
                )
            ).scalar_one()
            if fate == "stopped":
                assert events[who][-1][0] == "error", who
                assert events[who][-1][1]["code"] == "AI_UNAVAILABLE", who
                assert (saved.status, saved.failure_code, outcome) == (
                    "failed",
                    "AI_UNAVAILABLE",
                    "failed",
                ), who
                assert saved.content.startswith("w "), who  # the partial text is kept
            else:
                assert events[who][-1][0] == "done", who
                assert (saved.status, outcome) == ("done", "done"), who
        before = (
            await conn.execute(
                select(ChatMessage.status, ChatMessage.content).where(
                    ChatMessage.id == uuid.UUID(earlier["message_id"])
                )
            )
        ).one()
    assert (before.status, before.content) == ("done", "Earlier answer [S1].")
    assert await _count(engine, ChatStreamLease) == 0


async def test_m4_ac02_losing_access_mid_stream_ends_with_source_access_changed(
    make_rig: Any,
    make_user: MakeUser,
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
    async with session_factory() as s:
        await s.execute(
            text("DELETE FROM document_department_access WHERE document_id = :d"), {"d": doc.id}
        )
        await s.commit()
    events = _events((await asyncio.wait_for(task, 10)).text)
    assert events[-1][1]["code"] == "SOURCE_ACCESS_CHANGED"
    assert model.cancelled == 1
    # M4-AC15: no `done`, so no citation reaches the client; the partial text is saved as failed
    # with the cause, no citation row is stored, and usage and the lease are settled.
    names = [n for n, _ in events]
    assert "done" not in names and names.count("error") == 1
    streamed = "".join(d["text"] for n, d in events if n == "delta")
    async with engine.connect() as conn:
        saved = (
            await conn.execute(
                select(ChatMessage.status, ChatMessage.content, ChatMessage.failure_code).where(
                    ChatMessage.role == "assistant"
                )
            )
        ).one()
        assert (await conn.execute(select(AiUsageEvent.outcome))).scalar_one() == "failed"
    assert (saved.status, saved.failure_code) == ("failed", "SOURCE_ACCESS_CHANGED")
    assert saved.content.startswith(streamed) and saved.content.startswith("w ")
    assert await _count(engine, ChatCitation) == 0
    assert await _count(engine, ChatStreamLease) == 0


async def test_m4_ex3_r1_an_unexpected_error_mid_stream_still_ends_with_one_error_event(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A database error during the revalidation used to leave the generator with no terminal
    event and the message saved ``aborted``. Now: exactly one ``error``, ``failed`` message,
    upstream cancelled, usage and lease settled (M4-AC06, EX3 finding R1)."""
    import knowserve_api.chat.stream as stream_module

    await _indexed(session_factory, title="Policy")
    model = FakeChatModel(["w "] * 20, delay_seconds=0.3)
    rig = await make_rig(
        model=model,
        chat_revalidate_seconds=1,
        chat_max_stream_seconds=30,
        chat_first_token_timeout_seconds=5,
        chat_keepalive_seconds=5,
    )
    original = stream_module.visible_ids
    calls = 0

    async def flaky(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 2:  # the first call is the history check, the second the revalidation
            raise RuntimeError("database went away")
        return await original(*args, **kwargs)

    monkeypatch.setattr(stream_module, "visible_ids", flaky)
    session = await make_session(await make_user("registered"), department_id=FIN)
    events = _events((await asyncio.wait_for(rig.ask(session), 15)).text)
    names = [n for n, _ in events]
    assert names[-1] == "error" and events[-1][1]["code"] == "GENERATION_FAILED"
    assert names.count("error") == 1 and "done" not in names
    assert model.cancelled == 1
    async with engine.connect() as conn:
        saved = (
            await conn.execute(
                select(ChatMessage.status, ChatMessage.failure_code).where(
                    ChatMessage.role == "assistant"
                )
            )
        ).one()
        assert (await conn.execute(select(AiUsageEvent.outcome))).scalar_one() == "failed"
    assert (saved.status, saved.failure_code) == ("failed", "GENERATION_FAILED")
    assert await _count(engine, ChatStreamLease) == 0


async def test_m4_ex3_r2_a_billed_call_with_no_text_keeps_its_cost_in_the_budget(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    """The model sent no text but OpenRouter reported (and billed) usage. The question is
    refunded; the reported cost stays in the daily budget and the usage row (EX3 finding R2)."""
    await _indexed(session_factory, title="Policy")
    usage = ChatUsage(prompt_tokens=900, completion_tokens=700, cost_micro_usd=1234)
    rig = await make_rig(model=FakeChatModel([], usage=usage))
    session = await make_session(await make_user("registered"), department_id=FIN)
    events = _events((await rig.ask(session)).text)
    assert events[-1][1]["code"] == "GENERATION_FAILED"
    assert await _daily(engine) == (0, 1234)  # question refunded, cost kept
    async with engine.connect() as conn:
        row = (await conn.execute(select(AiUsageEvent.outcome, AiUsageEvent.cost_micro_usd))).one()
    assert (row.outcome, row.cost_micro_usd) == ("failed", 1234)


async def test_m4_ex3_r4_a_failed_save_logs_no_traceback_and_no_answer_text(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A driver error can quote the value it rejected. The cleanup logs only the error class
    (MON-05, SEC-18, EX3 finding R4)."""
    await _indexed(session_factory, title="Policy")

    async def failing_save(*_args: Any, **_kwargs: Any) -> None:
        raise ValueError("invalid input for query argument $3: 'ANSWER-MARKER-5R ...'")

    monkeypatch.setattr(PostgresChatStore, "finish_message", failing_save)
    caplog.set_level(logging.DEBUG)
    rig = await make_rig(model=FakeChatModel(["ANSWER-MARKER-5R [S1]"]))
    session = await make_session(await make_user("registered"), department_id=FIN)
    logging.getLogger().addHandler(caplog.handler)
    try:
        await rig.ask(session)
    finally:
        logging.getLogger().removeHandler(caplog.handler)
    saves = [r for r in caplog.records if r.getMessage() == "chat message save failed"]
    assert saves and all(r.exc_info is None for r in saves)
    assert getattr(saves[0], "error_class", None) == "ValueError"
    formatter = JsonFormatter("api")
    assert not any("ANSWER-MARKER-5R" in formatter.format(r) for r in caplog.records)


async def test_m4_chat12_a_closed_client_saves_the_partial_as_aborted_and_frees_the_lease(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
    clock: FakeClock,
) -> None:
    await _indexed(session_factory, title="Policy")
    model = FakeChatModel(["one ", "two ", "three "], delay_seconds=0.3)
    cfg = _settings()
    user = await make_user("registered")
    identity_session = await make_session(user, department_id=FIN)
    rig = await make_rig(model=model)
    store = PostgresChatStore.from_settings(cfg, clock, session_factory)
    from datetime import timedelta

    from knowserve_api.auth.deps import get_identity  # noqa: F401  (identity built below)
    from knowserve_core.identity import Identity

    identity = Identity(
        kind="registered",
        user_id=user.id,
        firebase_uid="x",
        session_id=uuid.uuid4(),
        sign_in_provider="password",
        email=None,
        display_name=None,
        active_department_id=FIN,
        expires_at=clock.now() + timedelta(hours=1),
        csrf_token=identity_session.csrf_token,
    )
    async with session_factory() as db:
        admitted = await admit(
            session=db,
            settings=cfg,
            clock=clock,
            store=store,
            identity=identity,
            question="Q?",
            conversation_id=None,
        )
    stream = run_stream(
        admitted,
        settings=cfg,
        clock=clock,
        factory=session_factory,
        store=store,
        runtime=rig.app.state.chat_runtime,
    )
    seen = [await anext(stream), await anext(stream)]  # searching, generating
    assert len(seen) == 2
    seen.append(await anext(stream))  # the first delta
    task = asyncio.ensure_future(anext(stream))
    await asyncio.sleep(0.1)
    task.cancel()  # the client went away while a delta was pending
    with pytest.raises(asyncio.CancelledError):
        await task
    await stream.aclose()
    await store.wait_idle()
    async with engine.connect() as conn:
        status = (
            await conn.execute(select(ChatMessage.status).where(ChatMessage.role == "assistant"))
        ).scalar_one()
        assert status == "aborted"
        assert (await conn.execute(select(AiUsageEvent.outcome))).scalar_one() == "aborted"
    assert await _count(engine, ChatStreamLease) == 0
    assert model.cancelled == 1


async def test_m4_ac04_a_conversation_of_another_user_is_the_uniform_404_before_the_gate(
    make_rig: Any, make_user: MakeUser, make_session: Any, session_factory: Factory
) -> None:
    await _indexed(session_factory, title="Policy")
    rig = await make_rig()
    first = await make_session(await make_user("registered"), department_id=FIN)
    other = await make_session(await make_user("registered"), department_id=FIN)
    started = _events((await rig.ask(first)).text)
    conversation_id = started[0][1]["conversation_id"]
    refused = await rig.ask(other, conversation_id=conversation_id)
    assert (refused.status_code, refused.json()["error"]["code"]) == (404, "CONVERSATION_NOT_FOUND")


async def test_m4_chat02_a_follow_up_keeps_the_conversation_and_sends_history(
    make_rig: Any, make_user: MakeUser, make_session: Any, session_factory: Factory
) -> None:
    await _indexed(session_factory, title="Policy")
    model = FakeChatModel(["First answer [S1]."])
    rig = await make_rig(model=model)
    session = await make_session(await make_user("registered"), department_id=FIN)
    first = _events((await rig.ask(session, "First question?")).text)
    cid = first[0][1]["conversation_id"]
    second = _events((await rig.ask(session, "Second question?", conversation_id=cid)).text)
    assert second[0][1]["conversation_id"] == cid and second[-1][0] == "done"
    contents = [m.content for m in model.prompts[1]]
    assert any("First question?" in c for c in contents)
    assert any("First answer" in c and "not evidence" in c for c in contents)


async def test_m4_chat02_a_follow_up_after_revocation_retrieves_again_without_the_old_answer(
    make_rig: Any, make_user: MakeUser, make_session: Any, session_factory: Factory
) -> None:
    """CHAT-02 / M4-AC10 as two real turns: turn 1 cites X, X is revoked, turn 2 follows up."""
    revoked = await _indexed(
        session_factory, title="Salary bands", similarity=0.95, chunk_text="SALARY-BANDS-TEXT"
    )
    model = FakeChatModel(["Bands are REVOKED-ANSWER [S1]."])
    rig = await make_rig(model=model)
    session = await make_session(await make_user("registered"), department_id=FIN)
    first = _events((await rig.ask(session, "What are the bands?")).text)
    assert [c["document_id"] for c in first[-1][1]["citations"]] == [str(revoked.id)]
    cid = first[0][1]["conversation_id"]

    async with session_factory() as s, s.begin():
        await s.execute(
            text("DELETE FROM document_department_access WHERE document_id = :d"),
            {"d": revoked.id},
        )
    kept = await _indexed(session_factory, title="Travel policy", similarity=0.8)
    second = _events((await rig.ask(session, "And for travel?", conversation_id=cid)).text)
    assert second[0][1]["conversation_id"] == cid and second[-1][0] == "done"
    assert [c["document_id"] for c in second[-1][1]["citations"]] == [str(kept.id)]
    prompt = json.dumps([m.content for m in model.prompts[1]])
    for leaked in ("SALARY-BANDS-TEXT", "REVOKED-ANSWER", "Salary bands"):
        assert leaked not in prompt


async def test_m4_chat17_with_the_kill_switch_on_chat_is_refused_and_the_library_stays_up(
    make_rig: Any, make_user: MakeUser, make_session: Any, session_factory: Factory
) -> None:
    """CHAT-17: no LLM call and a clear message; documents and history still answer 200."""
    doc = await _indexed(session_factory, title="Expense policy")
    model = FakeChatModel()
    rig = await make_rig(model=model, ai_kill_switch=True)
    session = await make_session(await make_user("registered"), department_id=FIN)
    refused = await rig.ask(session)
    assert refused.status_code == 503
    error = refused.json()["error"]
    assert error["code"] == "AI_UNAVAILABLE" and error["message"]
    assert model.calls == 0
    library = await rig.client.get("/v1/documents", cookies=session.cookies)
    assert library.status_code == 200 and str(doc.id) in library.text
    history = await rig.client.get("/v1/conversations", cookies=session.cookies)
    assert history.status_code == 200


async def test_m4_ac18_the_stream_route_logs_no_question_answer_chunk_or_key(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """M4-AC18 at the route: a full answer, a model failure after the first piece and a retrieval
    failure each run with marked question, chunk and answer text and marked (fake) provider keys.
    No captured log record, formatted JSON line, usage row or audit row holds any marker, and
    the failures are logged by class and status only."""
    caplog.set_level(logging.DEBUG)
    markers = ("QUESTION-MARKER-3Z", "CHUNK-MARKER-7Q", "ANSWER-MARKER-9X", "KEY-MARKER-4K")
    keys = {
        "openrouter_api_key": "sk-or-test-KEY-MARKER-4K",
        "openai_api_key": "sk-test-KEY-MARKER-4K",
    }
    await _indexed(session_factory, title="Policy", chunk_text="Policy CHUNK-MARKER-7Q text")
    session = await make_session(await make_user("registered"), department_id=FIN)
    question = "QUESTION-MARKER-3Z what is the policy?"

    ok = await make_rig(model=FakeChatModel(["ANSWER-MARKER-9X [S1]."]), **keys)
    failing = await make_rig(
        model=FakeChatModel(["ANSWER-MARKER-9X ", "more"], fail_after=1), **keys
    )
    broken = await make_rig(provider=ControlledProvider(fail=True), **keys)
    # create_app installs the JSON handler on the root logger and drops the others; put the
    # capture handler back so the route's records are seen.
    logging.getLogger().addHandler(caplog.handler)
    try:
        assert _names((await ok.ask(session, question)).text)[-1] == "done"
        failed = _events((await failing.ask(session, question)).text)[-1][1]
        assert failed["code"] == "GENERATION_FAILED"
        retrieval = _events((await broken.ask(session, question)).text)[-1][1]
        assert retrieval["code"] == "RETRIEVAL_FAILED"
    finally:
        logging.getLogger().removeHandler(caplog.handler)

    messages = [r.getMessage() for r in caplog.records]
    assert "chat model failed" in messages and "chat retrieval failed" in messages
    formatter = JsonFormatter("knowserve-api")
    for record in caplog.records:
        dumped = f"{record.getMessage()} {record.args!r} {record.__dict__!r} {record.exc_text}"
        line = formatter.format(record)
        for marker in markers:
            assert marker not in dumped, (marker, record.getMessage())
            assert marker not in line, (marker, record.getMessage())
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT row_to_json(e)::text FROM ai_usage_events e "
                    "UNION ALL SELECT row_to_json(a)::text FROM audit_events a"
                )
            )
        ).scalars()
        stored = " ".join(rows)
    assert stored  # three usage events at least
    for marker in markers:
        assert marker not in stored, marker


PDF = b"%PDF-1.4\n" + bytes(range(256)) * 4 + b"\n%%EOF\n"
BLOCKS: dict[str, dict[str, Any]] = {
    "state_disabled": {"state": "disabled"},
    "kill_switch": {"ai_kill_switch": True},
    "budget_exhausted": {"ai_daily_budget_usd": 0.0001},  # below one worst-case call
}


@pytest.mark.parametrize("block", sorted(BLOCKS))
async def test_m4_ac14_while_chat_is_blocked_the_library_viewer_and_history_answer_200(
    block: str,
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
) -> None:
    """M4-AC14: chat refused with 503 ``AI_UNAVAILABLE`` and no model call, while the library,
    the viewer (metadata and PDF bytes), the conversation list and a conversation's history keep
    answering 200. One exchange is made first, so there is history to read."""
    store = FakeObjectStore()
    doc = await _indexed(session_factory, title="Expense policy")
    await store.put(f"documents/{doc.id}/rev.pdf", PDF, "application/pdf")
    session = await make_session(await make_user("registered"), department_id=FIN)
    before = await make_rig(model=FakeChatModel(["Paid monthly [S1]."]), object_store=store)
    cid = _events((await before.ask(session)).text)[0][1]["conversation_id"]

    model = FakeChatModel()
    rig = await make_rig(model=model, object_store=store, **BLOCKS[block])
    refused = await rig.ask(session)
    assert (refused.status_code, refused.json()["error"]["code"]) == (503, "AI_UNAVAILABLE")
    assert model.calls == 0

    def get(path: str) -> Awaitable[httpx.Response]:
        return rig.client.get(path, cookies=session.cookies)

    library = await get("/v1/documents")
    assert library.status_code == 200 and str(doc.id) in library.text
    assert (await get(f"/v1/documents/{doc.id}")).status_code == 200
    content = await get(f"/v1/documents/{doc.id}/content")
    assert (content.status_code, content.content) == (200, PDF)
    listed = await get("/v1/conversations")
    assert listed.status_code == 200 and cid in listed.text
    opened = await get(f"/v1/conversations/{cid}")
    assert opened.status_code == 200 and "Paid monthly" in opened.text


async def test_m4_cost03_the_usage_report_can_be_missing_and_the_worst_case_stays_reserved(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    await _indexed(session_factory, title="Policy")
    rig = await make_rig(model=FakeChatModel(["Answer [S1]."], usage=None))
    session = await make_session(await make_user("registered"), department_id=FIN)
    done = _events((await rig.ask(session)).text)[-1][1]
    assert done["usage_available"] is False
    assert (await _daily(engine))[1] == 800


async def test_m4_mon02_provider_reported_cost_is_what_is_recorded(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    await _indexed(session_factory, title="Policy")
    usage = ChatUsage(prompt_tokens=2000, completion_tokens=100, cost_micro_usd=321)
    rig = await make_rig(model=FakeChatModel(["Answer [S1]."], usage=usage))
    session = await make_session(await make_user("registered"), department_id=FIN)
    await rig.ask(session)
    assert (await _daily(engine))[1] == 321


async def test_m4_mon_chat_failure_log_contract_one_record_per_failed_answer(
    engine: AsyncEngine,
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The chat-failure alert (backend/monitoring.md, ``knowserve_chat_model_failures``) counts
    records of logger ``knowserve.chat.stream`` with the exact message ``chat model failed``.
    This pins what it relies on: exactly one such record per failed answer, a model-phase
    ANSWER_TIMEOUT included (``error_class="answer_timeout"``), and none for a good answer or a
    client that leaves (a cancellation is not a failure)."""
    await _indexed(session_factory, title="Policy")
    caplog.set_level(logging.DEBUG)

    def failures() -> list[logging.LogRecord]:
        return [
            r
            for r in caplog.records
            if r.name == "knowserve.chat.stream" and r.getMessage() == "chat model failed"
        ]

    async def ask_with(model: FakeChatModel, *, leave: bool = False, **settings: Any) -> None:
        rig = await make_rig(model=model, **settings)
        # Creating the app configures logging and replaces the root handlers: attach after it.
        root = logging.getLogger()
        if caplog.handler not in root.handlers:
            root.addHandler(caplog.handler)
        session = await make_session(await make_user("registered"), department_id=FIN)
        if leave:
            await _drive(rig.app, session, disconnect_on="delta")
        else:
            await rig.ask(session)

    logging.getLogger().addHandler(caplog.handler)
    try:
        await ask_with(FakeChatModel(["fine [S1]"]))
        assert failures() == []  # a good answer logs no failure

        await ask_with(FakeChatModel(["x"], fail_after=0))
        assert len(failures()) == 1  # a provider error: one record

        caplog.clear()
        await ask_with(
            FakeChatModel(["late"], hang_after=0),
            chat_max_stream_seconds=5,
            chat_first_token_timeout_seconds=1,
            chat_keepalive_seconds=1,
            chat_revalidate_seconds=1,
        )
        timeouts = failures()
        assert len(timeouts) == 1  # a hung provider now counts too
        assert getattr(timeouts[0], "error_class", None) == "answer_timeout"
        assert getattr(timeouts[0], "limit", None) == "first_token"

        caplog.clear()
        await ask_with(FakeChatModel(["w "] * 20, delay_seconds=0.2), leave=True)
        # The server finishes a stream the client left in the background. Wait for its end (the
        # lease is released last) so the check reads the final state and the teardown does not
        # race the final save (CI deadlock in the teardown, 2026-12-14).
        for _ in range(300):  # up to 15 s, polling the database state
            if not await _count(engine, ChatStreamLease):
                break
            await asyncio.sleep(0.05)
        assert await _count(engine, ChatStreamLease) == 0
        assert await _no_backends_soon(engine, within=5.0)
        assert failures() == []  # a client that leaves is a cancellation, not a failure
    finally:
        logging.getLogger().removeHandler(caplog.handler)


# --- Stop request (CHAT-12, M4 follow-up 2026-12-15) ---------------------------------------------
# In production the client's disconnect never reaches the container, so the Stop button also calls
# POST /v1/conversations/{id}/stop. These tests keep the client connected, as Cloud Run does.


async def _stop(rig: Rig, session: Any, conversation_id: str, **headers: str) -> httpx.Response:
    sent = {"X-CSRF-Token": session.csrf_token, "Origin": "http://localhost:5173", **headers}
    return await rig.client.post(
        f"/v1/conversations/{conversation_id}/stop", cookies=session.cookies, headers=sent
    )


async def test_m4_chat12_a_stop_request_ends_a_connected_stream_and_saves_the_partial_as_aborted(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
) -> None:
    await _indexed(session_factory, title="Policy")
    model = FakeChatModel(["w "] * 40, delay_seconds=0.2)
    rig = await make_rig(model=model, chat_stop_poll_seconds=0.2, chat_max_stream_seconds=30)
    session = await make_session(await make_user("registered"), department_id=FIN)
    task = asyncio.ensure_future(rig.ask(session))
    await _until(lambda: model.calls == 1)  # generating
    await asyncio.sleep(0.5)  # a few tokens are out
    async with engine.connect() as conn:
        conversation_id = (await conn.execute(select(Conversation.id))).scalar_one()

    stopped = await _stop(rig, session, str(conversation_id))
    assert stopped.status_code == 204

    body = (await asyncio.wait_for(task, 10)).text
    names = _names(body)
    assert "done" not in names and "error" not in names  # ended like a disconnect
    assert model.cancelled == 1
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                select(
                    ChatMessage.status, ChatMessage.content, ChatMessage.stop_requested_at
                ).where(ChatMessage.role == "assistant")
            )
        ).one()
        assert row.status == "aborted"
        assert row.stop_requested_at is not None
        assert 0 < len(row.content) < len("w " * 40)  # the partial text, not the full answer
        assert (await conn.execute(select(AiUsageEvent.outcome))).scalar_one() == "aborted"
    assert await _count(engine, ChatStreamLease) == 0


async def test_m4_chat12_a_stop_before_the_model_call_makes_no_provider_request(
    make_rig: Any,
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    engine: AsyncEngine,
    clock: FakeClock,
) -> None:
    await _indexed(session_factory, title="Policy")
    model = FakeChatModel(["never sent"])
    cfg = _settings()
    rig = await make_rig(model=model)
    user = await make_user("registered")
    identity_session = await make_session(user, department_id=FIN)
    store = PostgresChatStore.from_settings(cfg, clock, session_factory)
    from datetime import timedelta

    from knowserve_core.identity import Identity

    identity = Identity(
        kind="registered",
        user_id=user.id,
        firebase_uid="x",
        session_id=uuid.uuid4(),
        sign_in_provider="password",
        email=None,
        display_name=None,
        active_department_id=FIN,
        expires_at=clock.now() + timedelta(hours=1),
        csrf_token=identity_session.csrf_token,
    )
    async with session_factory() as db:
        admitted = await admit(
            session=db,
            settings=cfg,
            clock=clock,
            store=store,
            identity=identity,
            question="Q?",
            conversation_id=None,
        )
    async with session_factory() as db:
        await store.request_stop(
            db,
            conversation_id=admitted.conversation_id,
            user_id=user.id,
            department_id=FIN,
        )
    stream = run_stream(
        admitted,
        settings=cfg,
        clock=clock,
        factory=session_factory,
        store=store,
        runtime=rig.app.state.chat_runtime,
    )
    events = [e async for e in stream]
    await store.wait_idle()
    assert [e.split("\n", 1)[0] for e in events] == ["event: searching"]
    assert model.calls == 0
    async with engine.connect() as conn:
        status = (
            await conn.execute(select(ChatMessage.status).where(ChatMessage.role == "assistant"))
        ).scalar_one()
    assert status == "aborted"
    assert await _count(engine, ChatStreamLease) == 0


async def test_m4_chat12_stop_is_idempotent_and_the_uniform_404_for_a_foreign_conversation(
    make_rig: Any, make_user: MakeUser, make_session: Any, session_factory: Factory
) -> None:
    await _indexed(session_factory, title="Policy")
    rig = await make_rig()
    owner = await make_session(await make_user("registered"), department_id=FIN)
    other = await make_session(await make_user("registered"), department_id=FIN)
    started = _events((await rig.ask(owner)).text)
    conversation_id = started[0][1]["conversation_id"]

    # Nothing streaming any more: still a success, twice.
    assert (await _stop(rig, owner, conversation_id)).status_code == 204
    assert (await _stop(rig, owner, conversation_id)).status_code == 204

    foreign = await _stop(rig, other, conversation_id)
    assert (foreign.status_code, foreign.json()["error"]["code"]) == (404, "CONVERSATION_NOT_FOUND")
    unknown = await _stop(rig, owner, "not-a-uuid")
    assert (unknown.status_code, unknown.json()["error"]["code"]) == (404, "CONVERSATION_NOT_FOUND")
    no_csrf = await _stop(rig, owner, conversation_id, **{"X-CSRF-Token": "wrong"})
    assert no_csrf.status_code == 403

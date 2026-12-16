"""M4-04a: the conversation store and routes (M4-AC04, AC11, AC12, AC15; CHAT-13, CHAT-14, SEC-09,
SEC-10, F12, F15).

Real ``create_app``, real session rows and PostgreSQL. The department always comes from the session.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from knowserve_api.app import create_app
from knowserve_api.auth.service import convert_locked_demo_user
from knowserve_api.chat.store import PostgresChatStore, title_from_question
from knowserve_core import demo_cleanup
from knowserve_core.chat_interfaces import StoredCitation
from knowserve_core.clock import FakeClock
from knowserve_core.models import AiUsageEvent, ChatMessage, User
from knowserve_core.settings import Settings
from knowserve_core.testing import DEPARTMENT_IDS, make_document

pytestmark = [pytest.mark.m4, pytest.mark.chat, pytest.mark.api, pytest.mark.integration]

FIN = uuid.UUID(DEPARTMENT_IDS["finance"])
ENG = uuid.UUID(DEPARTMENT_IDS["engineering"])
Factory = async_sessionmaker[AsyncSession]
VERBS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("GET", {}),
    ("PATCH", {"json": {"title": "x"}}),
    ("DELETE", {}),
)
STALE = timedelta(seconds=120)


def _settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        api_allowed_origins=["http://localhost:5173"],
    )


@pytest_asyncio.fixture
async def client(engine: AsyncEngine, clock: FakeClock) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(_settings(), engine=engine, clock=clock)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://api.test"
    ) as c:
        yield c


@pytest.fixture
def store(clock: FakeClock, session_factory: Factory) -> PostgresChatStore:
    return PostgresChatStore(stale_after=STALE, clock=clock, session_factory=session_factory)


async def exchange(
    store: PostgresChatStore,
    factory: Factory,
    clock: FakeClock,
    user: User,
    department: uuid.UUID,
    question: str,
    *,
    conversation_id: uuid.UUID | None = None,
    answer: str | None = "An answer.",
    citations: tuple[StoredCitation, ...] = (),
) -> tuple[uuid.UUID, uuid.UUID]:
    """One saved question and answer. The clock moves one minute first so the order is stable."""
    clock.advance(minutes=1)
    async with factory() as s:
        conversation, message = await store.create_exchange(
            s,
            user_id=user.id,
            department_id=department,
            conversation_id=conversation_id,
            question=question,
            model="test/model",
        )
    if answer is not None:
        async with factory() as s:
            await store.finish_message(
                s,
                message_id=message,
                status="done",
                content=answer,
                failure_code=None,
                citations=citations,
            )
    return conversation, message


def hdr(handle: Any, write: bool = False) -> dict[str, str]:
    headers = {"Cookie": "; ".join(f"{k}={v}" for k, v in handle.cookies.items())}
    if write:
        headers.update(handle.headers)
    return headers


# --- M4-AC11: list, search, open, rename, delete -------------------------------------------------


async def test_m4_ac11_list_open_rename_delete_roundtrip(
    client: httpx.AsyncClient,
    store: PostgresChatStore,
    session_factory: Factory,
    clock: FakeClock,
    make_user: Any,
    make_session: Any,
) -> None:
    user = await make_user("registered")
    handle = await make_session(user, department_id=FIN)
    first, _ = await exchange(store, session_factory, clock, user, FIN, "Vacation policy?")
    second, _ = await exchange(store, session_factory, clock, user, FIN, "Expense limits?")

    listed = (await client.get("/v1/conversations", headers=hdr(handle))).json()
    assert [i["id"] for i in listed["items"]] == [str(second), str(first)]  # newest first
    assert listed["has_more"] is False
    assert listed["next_cursor"] is None

    opened = (await client.get(f"/v1/conversations/{first}", headers=hdr(handle))).json()
    assert opened["title"] == "Vacation policy?"
    assert [(m["role"], m["status"], m["content"]) for m in opened["messages"]] == [
        ("user", "done", "Vacation policy?"),
        ("assistant", "done", "An answer."),
    ]

    renamed = await client.patch(
        f"/v1/conversations/{first}",
        headers=hdr(handle, write=True),
        json={"title": "  Time off  "},
    )
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "Time off"
    again = (await client.get("/v1/conversations", headers=hdr(handle))).json()
    assert [i["title"] for i in again["items"]] == ["Expense limits?", "Time off"]  # no reorder

    deleted = await client.delete(f"/v1/conversations/{first}", headers=hdr(handle, write=True))
    assert deleted.status_code == 204
    gone = await client.get(f"/v1/conversations/{first}", headers=hdr(handle))
    assert gone.status_code == 404
    assert gone.json()["error"]["code"] == "CONVERSATION_NOT_FOUND"


async def test_m4_ac11_delete_removes_messages_and_citations_and_keeps_usage_events(
    client: httpx.AsyncClient,
    store: PostgresChatStore,
    session_factory: Factory,
    clock: FakeClock,
    make_user: Any,
    make_session: Any,
) -> None:
    user = await make_user("registered")
    handle = await make_session(user, department_id=FIN)
    async with session_factory() as s:
        doc = await make_document(s)
        await s.commit()
        for made in (doc,):
            await s.refresh(made)
    cite = StoredCitation(1, doc.id, doc.current_revision_id, uuid.uuid4(), 2)
    conversation, message = await exchange(
        store, session_factory, clock, user, FIN, "Q?", citations=(cite,)
    )
    async with session_factory() as s, s.begin():
        s.add(
            AiUsageEvent(
                user_id=user.id,
                identity_kind="registered",
                department_id=FIN,
                message_id=message,
                model="m",
                outcome="done",
            )
        )
    response = await client.delete(f"/v1/conversations/{conversation}", headers=hdr(handle, True))
    assert response.status_code == 204
    async with session_factory() as s:
        for table in ("conversations", "chat_messages", "chat_citations"):
            assert (await s.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one() == 0
        assert (await s.execute(text("SELECT count(*) FROM ai_usage_events"))).scalar_one() == 1


async def test_m4_ac11_search_escapes_like_characters_and_pages_by_cursor(
    client: httpx.AsyncClient,
    store: PostgresChatStore,
    session_factory: Factory,
    clock: FakeClock,
    make_user: Any,
    make_session: Any,
) -> None:
    user = await make_user("registered")
    handle = await make_session(user, department_id=FIN)
    ids = {}
    for title in ("100% sure", "1000 sure", "snake_case", "snakeXcase", "Payroll dates"):
        ids[title], _ = await exchange(store, session_factory, clock, user, FIN, title)

    async def titles(**params: Any) -> list[str]:
        r = await client.get("/v1/conversations", params=params, headers=hdr(handle))
        assert r.status_code == 200
        return [i["title"] for i in r.json()["items"]]

    assert await titles(q="100%") == ["100% sure"]
    assert await titles(q="snake_") == ["snake_case"]
    assert await titles(q="PAYROLL") == ["Payroll dates"]  # case-insensitive
    assert await titles(q="%") == ["100% sure"]
    assert len(await titles(q="   ")) == 5  # blank search is no filter

    seen: list[str] = []
    cursor: str | None = None
    for _ in range(10):
        params: dict[str, Any] = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        body = (await client.get("/v1/conversations", params=params, headers=hdr(handle))).json()
        seen += [i["id"] for i in body["items"]]
        if not body["has_more"]:
            assert body["next_cursor"] is None
            break
        cursor = body["next_cursor"]
    assert len(seen) == 5 == len(set(seen))
    bad = await client.get("/v1/conversations", params={"cursor": "garbage"}, headers=hdr(handle))
    assert bad.status_code == 422


async def test_m4_ac11_title_comes_from_the_first_message_cut_to_120_characters(
    store: PostgresChatStore,
    session_factory: Factory,
    clock: FakeClock,
    make_user: Any,
) -> None:
    user = await make_user("registered")
    question = "word  " * 60 + "tail"
    conversation, _ = await exchange(store, session_factory, clock, user, FIN, question)
    async with session_factory() as s:
        title = (
            await s.execute(
                text("SELECT title FROM conversations WHERE id = :i"), {"i": conversation}
            )
        ).scalar_one()
    assert title == title_from_question(question)
    assert len(title) <= 120
    assert "  " not in title
    # A follow-up does not retitle the conversation.
    await exchange(store, session_factory, clock, user, FIN, "second", conversation_id=conversation)
    async with session_factory() as s:
        again = (
            await s.execute(
                text("SELECT title FROM conversations WHERE id = :i"), {"i": conversation}
            )
        ).scalar_one()
    assert again == title


async def test_m4_ac11_a_follow_up_adds_messages_in_order_and_moves_the_conversation_up(
    client: httpx.AsyncClient,
    store: PostgresChatStore,
    session_factory: Factory,
    clock: FakeClock,
    make_user: Any,
    make_session: Any,
) -> None:
    user = await make_user("registered")
    handle = await make_session(user, department_id=FIN)
    old, _ = await exchange(store, session_factory, clock, user, FIN, "old one")
    await exchange(store, session_factory, clock, user, FIN, "newer one")
    await exchange(store, session_factory, clock, user, FIN, "follow up", conversation_id=old)
    listed = (await client.get("/v1/conversations", headers=hdr(handle))).json()
    assert listed["items"][0]["id"] == str(old)
    opened = (await client.get(f"/v1/conversations/{old}", headers=hdr(handle))).json()
    assert [m["content"] for m in opened["messages"]] == [
        "old one",
        "An answer.",
        "follow up",
        "An answer.",
    ]


# --- M4-AC04 / M4-AC11: department and owner scoping ---------------------------------------------


async def test_m4_ac11_two_departments_for_one_user_show_disjoint_lists(
    client: httpx.AsyncClient,
    store: PostgresChatStore,
    session_factory: Factory,
    clock: FakeClock,
    make_user: Any,
    make_session: Any,
) -> None:
    user = await make_user("registered")
    fin = await make_session(user, department_id=FIN)
    eng = await make_session(user, department_id=ENG)
    in_fin, _ = await exchange(store, session_factory, clock, user, FIN, "finance question")
    in_eng, _ = await exchange(store, session_factory, clock, user, ENG, "engineering question")

    fin_list = (await client.get("/v1/conversations", headers=hdr(fin))).json()["items"]
    eng_list = (await client.get("/v1/conversations", headers=hdr(eng))).json()["items"]
    assert [i["id"] for i in fin_list] == [str(in_fin)]
    assert [i["id"] for i in eng_list] == [str(in_eng)]
    # The other department's conversation is not reachable by id, in any verb.
    for method, kw in VERBS:
        r = await client.request(
            method, f"/v1/conversations/{in_eng}", headers=hdr(fin, write=True), **kw
        )
        assert r.status_code == 404, method
        assert r.json()["error"]["code"] == "CONVERSATION_NOT_FOUND"


async def test_m4_ac04_another_users_conversation_is_the_same_404_as_an_unknown_id(
    client: httpx.AsyncClient,
    store: PostgresChatStore,
    session_factory: Factory,
    clock: FakeClock,
    make_user: Any,
    make_session: Any,
) -> None:
    owner = await make_user("registered")
    other = await make_user("registered")
    admin = await make_user("admin")
    conversation, _ = await exchange(store, session_factory, clock, owner, FIN, "private")
    bodies = []
    for who in (other, admin):
        handle = await make_session(who, department_id=FIN)
        for method, kw in VERBS:
            r = await client.request(
                method, f"/v1/conversations/{conversation}", headers=hdr(handle, True), **kw
            )
            assert r.status_code == 404, (who.kind, method)
            bodies.append((r.json()["error"]["code"], r.json()["error"]["message"]))
        listed = (await client.get("/v1/conversations", headers=hdr(handle))).json()
        assert listed["items"] == []
    unknown = await client.get(
        f"/v1/conversations/{uuid.uuid4()}",
        headers=hdr(await make_session(other, department_id=FIN)),
    )
    error = unknown.json()["error"]
    assert all(b == (error["code"], error["message"]) for b in bodies)  # one fixed body
    # The owner is unharmed.
    mine = await client.get(
        f"/v1/conversations/{conversation}",
        headers=hdr(await make_session(owner, department_id=FIN)),
    )
    assert mine.status_code == 200


async def test_m4_ac04_the_store_refuses_a_foreign_conversation_for_a_new_exchange(
    store: PostgresChatStore,
    session_factory: Factory,
    clock: FakeClock,
    make_user: Any,
) -> None:
    owner = await make_user("registered")
    other = await make_user("registered")
    conversation, _ = await exchange(store, session_factory, clock, owner, FIN, "private")
    for user, department in ((other, FIN), (owner, ENG)):
        async with session_factory() as s:
            with pytest.raises(Exception) as caught:
                await store.create_exchange(
                    s,
                    user_id=user.id,
                    department_id=department,
                    conversation_id=conversation,
                    question="hi",
                    model="m",
                )
        assert getattr(caught.value, "code", None) == "CONVERSATION_NOT_FOUND"
    async with session_factory() as s:
        count = (await s.execute(select(ChatMessage))).scalars().all()
    assert len(count) == 2  # nothing was written for the refused calls


# --- M4-AC12: Demo isolation, conversion and cleanup ---------------------------------------------


async def test_m4_ac12_two_demo_visitors_never_see_each_others_conversations(
    client: httpx.AsyncClient,
    store: PostgresChatStore,
    session_factory: Factory,
    clock: FakeClock,
    make_user: Any,
    make_session: Any,
) -> None:
    demo_a = await make_user("demo")
    demo_b = await make_user("demo")
    a_fin = await make_session(demo_a, department_id=FIN)
    a_eng = await make_session(demo_a, department_id=ENG)
    b_fin = await make_session(demo_b, department_id=FIN)
    a_conv, _ = await exchange(store, session_factory, clock, demo_a, FIN, "a in finance")
    a_conv_eng, _ = await exchange(store, session_factory, clock, demo_a, ENG, "a in engineering")
    assert (await client.get("/v1/conversations", headers=hdr(b_fin))).json()["items"] == []
    assert (await client.get(f"/v1/conversations/{a_conv}", headers=hdr(b_fin))).status_code == 404
    assert [
        i["id"] for i in (await client.get("/v1/conversations", headers=hdr(a_fin))).json()["items"]
    ] == [str(a_conv)]
    assert [
        i["id"] for i in (await client.get("/v1/conversations", headers=hdr(a_eng))).json()["items"]
    ] == [str(a_conv_eng)]


async def _counts(factory: Factory) -> dict[str, int]:
    out = {}
    async with factory() as s:
        for table in ("conversations", "chat_messages", "chat_citations", "ai_usage_events"):
            out[table] = (await s.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()
    return out


async def _usage(factory: Factory, user: User, message: uuid.UUID) -> None:
    async with factory() as s, s.begin():
        s.add(
            AiUsageEvent(
                user_id=user.id,
                identity_kind=user.kind,
                department_id=FIN,
                message_id=message,
                model="m",
                outcome="done",
            )
        )


async def test_m4_ac12_conversion_keeps_both_departments_and_cleanup_deletes_only_expired_demos(
    store: PostgresChatStore,
    session_factory: Factory,
    database_url: str,
    clock: FakeClock,
    make_user: Any,
    make_session: Any,
) -> None:
    settings = Settings(_env_file=None, database_url=database_url)  # type: ignore[call-arg]
    now = clock.now()
    converting = await make_user("demo", created_at=now - timedelta(hours=60))
    expired = await make_user("demo", created_at=now - timedelta(hours=60))
    fresh = await make_user("demo", created_at=now)
    for user in (converting, expired, fresh):
        async with session_factory() as s:
            doc = await make_document(s)
            await s.commit()
            for made in (doc,):
                await s.refresh(made)
        cite = StoredCitation(1, doc.id, doc.current_revision_id, uuid.uuid4(), 1)
        _, m_fin = await exchange(
            store, session_factory, clock, user, FIN, f"{user.id} fin", citations=(cite,)
        )
        await exchange(store, session_factory, clock, user, ENG, f"{user.id} eng")
        await _usage(session_factory, user, m_fin)
    assert (await _counts(session_factory))["conversations"] == 6

    # Convert the first visitor to a registered account, as the auth route does (row lock first).
    async with session_factory() as s, s.begin():
        locked = (
            await s.execute(select(User).where(User.id == converting.id).with_for_update())
        ).scalar_one()
        await convert_locked_demo_user(s, locked, "converted@example.test", "Converted", now)

    clock.advance(minutes=5)
    result = await demo_cleanup.run(session_factory, settings, clock)
    assert result.deleted_users == 1  # only the expired, unconverted Demo

    async with session_factory() as s:
        users = set((await s.execute(select(User.id))).scalars())
        kept = {
            (r.user_id, r.department_id)
            for r in (await s.execute(text("SELECT user_id, department_id FROM conversations")))
        }
    assert users == {converting.id, fresh.id}
    assert kept == {
        (converting.id, FIN),
        (converting.id, ENG),
        (fresh.id, FIN),
        (fresh.id, ENG),
    }
    counts = await _counts(session_factory)
    assert counts["conversations"] == 4  # nothing merged, nothing lost for the survivors
    assert counts["chat_messages"] == 8
    assert counts["chat_citations"] == 2
    assert counts["ai_usage_events"] == 3  # usage events stay
    async with session_factory() as s:
        orphaned = (
            await s.execute(text("SELECT count(*) FROM ai_usage_events WHERE user_id IS NULL"))
        ).scalar_one()
    assert orphaned == 1  # the deleted Demo's event keeps its numbers, the user is null


@pytest.mark.needs_two_connections
async def test_m4_ac12_a_conversion_holding_the_row_lock_wins_against_the_cleanup(
    store: PostgresChatStore,
    session_factory: Factory,
    database_url: str,
    clock: FakeClock,
    make_user: Any,
) -> None:
    settings = Settings(_env_file=None, database_url=database_url)  # type: ignore[call-arg]
    now = clock.now()
    user = await make_user("demo", created_at=now - timedelta(hours=60))
    await exchange(store, session_factory, clock, user, FIN, "q fin")
    await exchange(store, session_factory, clock, user, ENG, "q eng")

    async with session_factory() as s:
        async with s.begin():
            locked = (
                await s.execute(select(User).where(User.id == user.id).with_for_update())
            ).scalar_one()
            # The cleanup runs while the conversion holds the lock: SKIP LOCKED leaves the row.
            during = await demo_cleanup.run(session_factory, settings, clock)
            await convert_locked_demo_user(s, locked, "racer@example.test", None, now)
        assert during.deleted_users == 0
    after = await demo_cleanup.run(session_factory, settings, clock)
    assert after.deleted_users == 0  # converted: no longer a Demo
    assert (await _counts(session_factory))["conversations"] == 2


# --- M4-AC15: revocation -------------------------------------------------------------------------


async def test_m4_ac15_revoked_access_keeps_the_text_and_hides_the_citation_without_a_leak(
    client: httpx.AsyncClient,
    store: PostgresChatStore,
    session_factory: Factory,
    clock: FakeClock,
    make_user: Any,
    make_session: Any,
) -> None:
    user = await make_user("registered")
    handle = await make_session(user, department_id=FIN)
    async with session_factory() as s:
        kept = await make_document(s, title="Travel policy")
        revoked = await make_document(s, title="Secret salaries")
        deleted = await make_document(s, title="Deleted handbook")
        await s.commit()
        for made in (
            kept,
            revoked,
            deleted,
        ):
            await s.refresh(made)
    citations = tuple(
        StoredCitation(i, d.id, d.current_revision_id, uuid.uuid4(), page)
        for i, (d, page) in enumerate(((kept, 3), (revoked, 5), (deleted, 7)), start=1)
    )
    conversation, _ = await exchange(
        store,
        session_factory,
        clock,
        user,
        FIN,
        "What are the rules?",
        answer="Rule one [S1]. Salaries are public [S2]. See also [S3].",
        citations=citations,
    )

    def citations_of(body: dict[str, Any]) -> list[dict[str, Any]]:
        return body["messages"][1]["citations"]

    before = (await client.get(f"/v1/conversations/{conversation}", headers=hdr(handle))).json()
    assert [c["available"] for c in citations_of(before)] == [True, True, True]
    assert citations_of(before)[1] == {
        "label": "S2",
        "available": True,
        "earlier_version": False,
        "document_id": str(revoked.id),
        "page": 5,
        "title": "Secret salaries",
    }
    assert (await client.get(f"/v1/documents/{revoked.id}", headers=hdr(handle))).status_code == 200

    async with session_factory() as s, s.begin():
        await s.execute(
            text("DELETE FROM document_department_access WHERE document_id = :d"),
            {"d": revoked.id},
        )
        await s.execute(
            text("UPDATE documents SET deleted_at = now() WHERE id = :d"), {"d": deleted.id}
        )

    response = await client.get(f"/v1/conversations/{conversation}", headers=hdr(handle))
    after = response.json()
    assert after["messages"][1]["content"] == (
        "Rule one [S1]. Salaries are public [S2]. See also [S3]."
    )  # the saved text is unchanged
    cites = citations_of(after)
    assert cites[0]["available"] is True
    assert cites[0]["title"] == "Travel policy"
    for lost in cites[1:]:
        assert lost["available"] is False
        assert lost["document_id"] is None
        assert lost["page"] is None
        assert lost["title"] is None
    for secret in ("Secret salaries", "Deleted handbook", str(revoked.id), str(deleted.id)):
        assert secret not in response.text  # no leak anywhere in the payload
    # The old link is a 404 with the uniform body.
    old = await client.get(f"/v1/documents/{revoked.id}", headers=hdr(handle))
    assert old.status_code == 404
    assert old.json()["error"]["code"] == "DOCUMENT_NOT_FOUND"
    assert (
        await client.get(f"/v1/documents/{revoked.id}/content", headers=hdr(handle))
    ).status_code == 404


async def test_m4_ac15_a_document_visible_only_to_another_department_is_unavailable(
    client: httpx.AsyncClient,
    store: PostgresChatStore,
    session_factory: Factory,
    clock: FakeClock,
    make_user: Any,
    make_session: Any,
) -> None:
    """The check uses the department of the session: a document the department cannot see is
    unavailable even though the citation row exists."""
    user = await make_user("registered")
    handle = await make_session(user, department_id=ENG)
    async with session_factory() as s:
        doc = await make_document(s, owner="finance", allowed=("finance",), title="Finance only")
        await s.commit()
        for made in (doc,):
            await s.refresh(made)
    cite = StoredCitation(1, doc.id, doc.current_revision_id, uuid.uuid4(), 1)
    conversation, _ = await exchange(
        store, session_factory, clock, user, ENG, "q", citations=(cite,)
    )
    body = (await client.get(f"/v1/conversations/{conversation}", headers=hdr(handle))).json()
    assert body["messages"][1]["citations"] == [
        {
            "label": "S1",
            "available": False,
            "earlier_version": False,
            "document_id": None,
            "page": None,
            "title": None,
        }
    ]


# --- F15: the shielded final save and the stale repair -------------------------------------------


async def test_m4_ac11_finish_message_survives_cancellation_of_the_caller(
    store: PostgresChatStore,
    session_factory: Factory,
    clock: FakeClock,
    make_user: Any,
) -> None:
    user = await make_user("registered")
    async with session_factory() as s:
        doc = await make_document(s)
        await s.commit()
        for made in (doc,):
            await s.refresh(made)
    conversation, message = await exchange(
        store, session_factory, clock, user, FIN, "q", answer=None
    )
    cite = StoredCitation(1, doc.id, doc.current_revision_id, uuid.uuid4(), 1)

    async def request_task() -> None:
        async with session_factory() as s:
            await store.finish_message(
                s,
                message_id=message,
                status="aborted",
                content="partial te",
                failure_code=None,
                citations=(cite,),
            )

    task = asyncio.create_task(request_task())
    await asyncio.sleep(0)  # let it start the shielded save
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await store.wait_idle()
    async with session_factory() as s:
        row = (await s.execute(select(ChatMessage).where(ChatMessage.id == message))).scalar_one()
        cited = (await s.execute(text("SELECT count(*) FROM chat_citations"))).scalar_one()
    assert row.status == "aborted"
    assert row.content == "partial te"
    assert row.completed_at is not None
    assert cited == 1


async def test_m4_ac11_finish_message_is_idempotent_and_never_reopens_a_finished_message(
    store: PostgresChatStore,
    session_factory: Factory,
    clock: FakeClock,
    make_user: Any,
) -> None:
    user = await make_user("registered")
    _, message = await exchange(store, session_factory, clock, user, FIN, "q", answer="first")
    async with session_factory() as s:
        await store.finish_message(
            s, message_id=message, status="failed", content="second", failure_code="X", citations=()
        )
        await store.finish_message(
            s, message_id=message, status="done", content="second", failure_code=None, citations=()
        )
    async with session_factory() as s:
        row = (await s.execute(select(ChatMessage).where(ChatMessage.id == message))).scalar_one()
    assert (row.status, row.content, row.failure_code) == ("done", "first", None)


async def test_m4_ac11_a_stale_streaming_message_is_repaired_as_failed_on_read(
    client: httpx.AsyncClient,
    store: PostgresChatStore,
    session_factory: Factory,
    clock: FakeClock,
    make_user: Any,
    make_session: Any,
) -> None:
    user = await make_user("registered")
    handle = await make_session(user, department_id=FIN)
    conversation, message = await exchange(
        store, session_factory, clock, user, FIN, "q", answer=None
    )

    fresh = (await client.get(f"/v1/conversations/{conversation}", headers=hdr(handle))).json()
    assert fresh["messages"][1]["status"] == "streaming"  # still within the cap: left alone

    clock.advance(seconds=STALE.total_seconds() + 1)
    stale = (await client.get(f"/v1/conversations/{conversation}", headers=hdr(handle))).json()
    assistant = stale["messages"][1]
    assert assistant["status"] == "failed"
    assert assistant["failure_code"] == "GENERATION_FAILED"
    assert assistant["completed_at"] is not None
    # The late final save of the dead stream cannot flip it back.
    async with session_factory() as s:
        await store.finish_message(
            s, message_id=message, status="done", content="late", failure_code=None, citations=()
        )
    again = (await client.get(f"/v1/conversations/{conversation}", headers=hdr(handle))).json()
    assert again["messages"][1]["status"] == "failed"
    assert again["messages"][1]["content"] == ""

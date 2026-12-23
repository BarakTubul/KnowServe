"""M6-08: the four auth hardening items (M6-AC20; AUTH-02, AUTH-32, AUTH-33).

The real ``create_app`` with the real Firebase verifier in emulator mode (unsigned tokens), the
real session service and PostgreSQL. The Firebase account lookup is a ``FakeAccountChecker``: no
call to Firebase or Google is made. Item 4 (certificate fetches) is tested in
``packages/backend_core/tests/test_m6_firebase_certs.py``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from http.cookiejar import DefaultCookiePolicy
from typing import Any

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from knowserve_api.app import create_app
from knowserve_core.clock import FakeClock
from knowserve_core.firebase_accounts import (
    RECHECK_INTERVAL,
    AccountLookupUnavailable,
    AccountStatus,
    FakeAccountChecker,
)
from knowserve_core.ratelimit_pg import PostgresRateLimiter
from knowserve_core.settings import Settings
from knowserve_core.testing import DEFAULT_PROJECT_ID, mint_emulator_token

pytestmark = [pytest.mark.m6, pytest.mark.api, pytest.mark.integration]

ORIGIN = "http://localhost:5173"
COOKIE = "ks_session"
GENERIC = {"code": "UNAUTHENTICATED", "message": "Authentication required"}


@pytest.fixture
def clock() -> FakeClock:
    """Starts at the real now: emulator tokens carry real timestamps."""
    return FakeClock(datetime.now(UTC).replace(microsecond=0))


@pytest.fixture
def checker() -> FakeAccountChecker:
    return FakeAccountChecker()


def make_settings() -> Settings:
    values: dict[str, Any] = {
        "database_url": "postgresql+asyncpg://u:p@localhost/db",
        "firebase_project_id": DEFAULT_PROJECT_ID,
        "firebase_auth_emulator_host": "localhost:9099",
        "api_allowed_origins": [ORIGIN],
    }
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


@pytest_asyncio.fixture
async def app(engine: AsyncEngine, clock: FakeClock, checker: FakeAccountChecker) -> FastAPI:
    return create_app(
        make_settings(),
        engine=engine,
        rate_limiter=PostgresRateLimiter(clock),
        clock=clock,
        account_checker=checker,
    )


@pytest_asyncio.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://api.test"
    ) as c:
        c.cookies.jar.set_policy(DefaultCookiePolicy(allowed_domains=[]))
        yield c


def tok(
    uid: str,
    email: str | None = "user@example.test",
    *,
    issued_at: datetime | None = None,
    verified: bool = True,
    **kwargs: Any,
) -> str:
    now = issued_at or datetime.now(UTC)
    return mint_emulator_token(
        uid,
        email=email,
        email_verified=verified,
        provider="password",
        issued_at=now,
        auth_time=now,
        **kwargs,
    )


async def exchange(client: httpx.AsyncClient, id_token: str) -> httpx.Response:
    return await client.post(
        "/v1/auth/session", json={"id_token": id_token}, headers={"Origin": ORIGIN}
    )


async def me(client: httpx.AsyncClient, cookie: str) -> httpx.Response:
    return await client.get("/v1/auth/me", headers={"Cookie": f"{COOKIE}={cookie}"})


async def rows(engine: AsyncEngine, sql: str, **params: Any) -> list[Any]:
    async with AsyncSession(engine) as db:
        return list((await db.execute(text(sql), params)).all())


async def audit_events(engine: AsyncEngine, event: str) -> list[dict[str, Any]]:
    found = await rows(engine, "SELECT details FROM audit_events WHERE event = :e", e=event)
    return [details for (details,) in found]


def without_request_id(response: httpx.Response) -> dict[str, Any]:
    error = dict(response.json()["error"])
    error.pop("request_id", None)
    return error


# --- Item 1: a Firebase disable or password reset ends the KnowServe session (AUTH-33) ---------


async def test_m6_auth_33_disabled_firebase_user_loses_every_session_within_the_recheck_interval(
    client: httpx.AsyncClient,
    engine: AsyncEngine,
    clock: FakeClock,
    checker: FakeAccountChecker,
    make_user,
    make_session,
) -> None:
    user = await make_user("registered", uid="uid-dis")
    first = await make_session(user)
    second = await make_session(user)
    assert (await me(client, first.cookie)).status_code == 200  # checked once, account fine
    assert checker.calls == ["uid-dis"]

    checker.set("uid-dis", AccountStatus(disabled=True))
    clock.advance(seconds=RECHECK_INTERVAL.total_seconds() - 1)
    assert (await me(client, first.cookie)).status_code == 200  # inside the window: no lookup
    assert checker.calls == ["uid-dis"]

    clock.advance(seconds=1)
    ended = await me(client, first.cookie)
    assert ended.status_code == 401 and ended.json()["error"]["code"] == "UNAUTHENTICATED"
    assert (await me(client, second.cookie)).status_code == 401  # the other device too
    revoked = await rows(engine, "SELECT revoked_at FROM sessions WHERE user_id = :u", u=user.id)
    assert len(revoked) == 2 and all(r is not None for (r,) in revoked)
    assert await audit_events(engine, "auth.sessions.revoked_by_firebase") == [
        {"reason": "firebase_user_disabled", "revoked": 2}
    ]
    # Firebase owns the disable: re-enabling the account there lets the user sign in again.
    assert (await rows(engine, "SELECT disabled_at FROM users WHERE id = :u", u=user.id)) == [
        (None,)
    ]


async def test_m6_auth_33_password_reset_ends_sessions_created_before_tokens_valid_after(
    client: httpx.AsyncClient,
    engine: AsyncEngine,
    clock: FakeClock,
    checker: FakeAccountChecker,
    make_user,
    make_session,
) -> None:
    user = await make_user("registered", uid="uid-reset")
    old = await make_session(user)
    reset_at = clock.advance(minutes=1)
    newer = await make_session(user)  # signed in again after the reset
    checker.set("uid-reset", AccountStatus(disabled=False, tokens_valid_after=reset_at))

    assert (await me(client, old.cookie)).status_code == 401
    assert (await me(client, newer.cookie)).status_code == 200
    assert await audit_events(engine, "auth.sessions.revoked_by_firebase") == [
        {"reason": "firebase_tokens_revoked", "revoked": 1}
    ]


async def test_m6_auth_33_the_recheck_is_not_made_on_every_request(
    client: httpx.AsyncClient,
    clock: FakeClock,
    checker: FakeAccountChecker,
    make_user,
    make_session,
) -> None:
    user = await make_user("registered", uid="uid-many")
    handle = await make_session(user)
    for _ in range(10):
        assert (await me(client, handle.cookie)).status_code == 200
        clock.advance(seconds=20)
    assert checker.calls == ["uid-many"]  # 200 s of use, one lookup
    clock.advance(seconds=RECHECK_INTERVAL.total_seconds())
    assert (await me(client, handle.cookie)).status_code == 200
    assert checker.calls == ["uid-many", "uid-many"]


async def test_m6_auth_33_lookup_failure_fails_open_and_backs_off(
    client: httpx.AsyncClient,
    clock: FakeClock,
    checker: FakeAccountChecker,
    make_user,
    make_session,
) -> None:
    user = await make_user("registered", uid="uid-outage")
    handle = await make_session(user)
    checker.set("uid-outage", AccountLookupUnavailable("down"))
    assert (await me(client, handle.cookie)).status_code == 200
    assert (await me(client, handle.cookie)).status_code == 200  # backing off: no new lookup
    assert checker.calls == ["uid-outage"]
    clock.advance(seconds=61)
    checker.set("uid-outage", AccountStatus(disabled=True))
    assert (await me(client, handle.cookie)).status_code == 401
    assert checker.calls == ["uid-outage", "uid-outage"]


async def test_m6_auth_33_exchange_refuses_a_disabled_account_and_a_token_issued_before_a_reset(
    client: httpx.AsyncClient, engine: AsyncEngine, checker: FakeAccountChecker
) -> None:
    checker.set("uid-x", AccountStatus(disabled=True))
    disabled = await exchange(client, tok("uid-x", "x@example.test"))
    assert disabled.status_code == 401 and without_request_id(disabled) == GENERIC

    now = datetime.now(UTC).replace(microsecond=0)
    checker.set("uid-y", AccountStatus(disabled=False, tokens_valid_after=now))
    before_reset = await exchange(
        client, tok("uid-y", "y@example.test", issued_at=now - timedelta(seconds=30))
    )
    assert before_reset.status_code == 401 and without_request_id(before_reset) == GENERIC
    assert COOKIE not in disabled.cookies and COOKIE not in before_reset.cookies
    assert await rows(engine, "SELECT 1 FROM sessions") == []
    reasons = sorted(d["reason"] for d in await audit_events(engine, "auth.session.denied"))
    assert reasons == ["firebase_tokens_revoked", "firebase_user_disabled"]

    after_reset = await exchange(client, tok("uid-y", "y@example.test", issued_at=now))
    assert after_reset.status_code == 200


async def test_m6_auth_33_exchange_fails_open_when_the_account_cannot_be_read(
    client: httpx.AsyncClient, checker: FakeAccountChecker
) -> None:
    checker.set("uid-z", AccountLookupUnavailable("no permission"))
    assert (await exchange(client, tok("uid-z", "z@example.test"))).status_code == 200


async def test_m6_auth_33_exchange_seeds_the_recheck_so_the_next_request_needs_no_lookup(
    client: httpx.AsyncClient, checker: FakeAccountChecker
) -> None:
    response = await exchange(client, tok("uid-seed", "seed@example.test"))
    assert response.status_code == 200
    assert (await me(client, response.cookies[COOKIE])).status_code == 200
    assert checker.calls == ["uid-seed"]


# --- Item 2: the exchange does not reveal that an email is taken (AUTH-02) --------------------


async def test_m6_auth_02_taken_email_is_indistinguishable_from_an_invalid_token(
    client: httpx.AsyncClient, engine: AsyncEngine, make_user
) -> None:
    await make_user("registered", uid="uid-owner", email="taken@example.test")
    taken = await exchange(client, tok("uid-other", "taken@example.test"))
    forged = await exchange(  # a token for another Firebase project (wrong audience)
        client, mint_emulator_token("uid-other", email="taken@example.test", project_id="other")
    )
    assert taken.status_code == forged.status_code == 401
    assert without_request_id(taken) == without_request_id(forged) == GENERIC
    assert COOKIE not in taken.cookies and COOKIE not in forged.cookies
    assert taken.headers.get("content-type") == forged.headers.get("content-type")
    assert len(await rows(engine, "SELECT 1 FROM users")) == 1


# --- Item 3: users.email follows the verified Firebase email (AUTH-01, AUTH-32) ----------------


async def test_m6_auth_32_changed_verified_firebase_email_refreshes_users_email(
    client: httpx.AsyncClient, engine: AsyncEngine, make_user
) -> None:
    user = await make_user("registered", uid="uid-mail", email="old@example.test")
    response = await exchange(client, tok("uid-mail", " New@Example.TEST "))
    assert response.status_code == 200
    assert response.json()["email"] == "new@example.test"
    assert (await me(client, response.cookies[COOKIE])).json()["email"] == "new@example.test"
    stored = await rows(engine, "SELECT email FROM users WHERE id = :u", u=user.id)
    assert stored == [("new@example.test",)]
    assert await audit_events(engine, "auth.account.email_refreshed") == [{"outcome": "changed"}]


async def test_m6_auth_32_admin_email_refresh_keeps_the_admin_kind(
    client: httpx.AsyncClient, engine: AsyncEngine, make_user
) -> None:
    await make_user("admin", uid="uid-adm", email="admin-old@example.test")
    response = await exchange(client, tok("uid-adm", "admin-new@example.test"))
    assert response.status_code == 200
    assert response.json()["kind"] == "admin"
    assert response.json()["email"] == "admin-new@example.test"


async def test_m6_auth_32_email_owned_by_another_row_is_not_taken_over(
    client: httpx.AsyncClient, engine: AsyncEngine, make_user
) -> None:
    await make_user("registered", uid="uid-a", email="a@example.test")
    await make_user("registered", uid="uid-b", email="b@example.test")
    response = await exchange(client, tok("uid-a", "b@example.test"))
    assert response.status_code == 200  # identity is the uid; sign-in still works
    assert response.json()["email"] == "a@example.test"
    emails = await rows(engine, "SELECT firebase_uid, email FROM users ORDER BY firebase_uid")
    assert [tuple(e) for e in emails] == [("uid-a", "a@example.test"), ("uid-b", "b@example.test")]
    assert await audit_events(engine, "auth.account.email_refreshed") == [{"outcome": "conflict"}]


async def test_m6_auth_32_unverified_new_email_is_never_stored(
    client: httpx.AsyncClient, engine: AsyncEngine, make_user
) -> None:
    user = await make_user("registered", uid="uid-unv", email="kept@example.test")
    response = await exchange(client, tok("uid-unv", "unverified@example.test", verified=False))
    assert response.status_code == 403
    stored = await rows(engine, "SELECT email FROM users WHERE id = :u", u=user.id)
    assert stored == [("kept@example.test",)]


async def test_m6_auth_32_unchanged_email_writes_no_audit_event(
    client: httpx.AsyncClient, engine: AsyncEngine, make_user
) -> None:
    await make_user("registered", uid="uid-same", email="same@example.test")
    assert (await exchange(client, tok("uid-same", "same@example.test"))).status_code == 200
    assert await audit_events(engine, "auth.account.email_refreshed") == []

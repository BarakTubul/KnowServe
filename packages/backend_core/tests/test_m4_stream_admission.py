"""M4-01 tests: atomic stream admission (correction A, M4-AC36, ADR 0015).

Real PostgreSQL. The concurrency tests release many contenders at the same instant and repeat, so a
count-then-insert race would show up as more admissions than the limit.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from knowserve_core.chat_interfaces import AdmissionResult
from knowserve_core.clock import FakeClock
from knowserve_core.models import ChatStreamLease, User
from knowserve_core.settings import Settings
from knowserve_core.stream_admission import PostgresStreamAdmission

pytestmark = [pytest.mark.m4, pytest.mark.chat, pytest.mark.integration]

MakeUser = Callable[..., Awaitable[User]]


def _settings(**overrides: Any) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        **overrides,
    )


async def _live(engine: AsyncEngine) -> int:
    async with engine.connect() as conn:
        return (await conn.execute(select(func.count()).select_from(ChatStreamLease))).scalar_one()


async def _users(make_user: MakeUser, count: int) -> list[User]:
    return [await make_user("registered") for _ in range(count)]


async def _acquire_all(
    admission: PostgresStreamAdmission,
    session_factory: async_sessionmaker[AsyncSession],
    user_ids: list[uuid.UUID],
) -> list[AdmissionResult]:
    """Every contender waits on one event and is released together."""
    start = asyncio.Event()

    async def one(user_id: uuid.UUID) -> AdmissionResult:
        async with session_factory() as session:
            await start.wait()
            return await admission.acquire(session, user_id=user_id)

    tasks = [asyncio.create_task(one(user_id)) for user_id in user_ids]
    await asyncio.sleep(0.05)
    start.set()
    return list(await asyncio.gather(*tasks))


async def _release_all(
    admission: PostgresStreamAdmission,
    session_factory: async_sessionmaker[AsyncSession],
    results: list[AdmissionResult],
) -> None:
    async with session_factory() as session:
        for result in results:
            if result.lease_id is not None:
                await admission.release(session, lease_id=result.lease_id)


async def test_m4_ac36_one_user_gets_one_lease_and_a_second_is_user_busy(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    make_user: MakeUser,
    clock: FakeClock,
) -> None:
    admission = PostgresStreamAdmission(_settings(), clock)
    (user,) = await _users(make_user, 1)
    async with session_factory() as session:
        first = await admission.acquire(session, user_id=user.id)
        second = await admission.acquire(session, user_id=user.id)
    assert first.admitted and first.refusal is None
    assert not second.admitted and second.refusal == "user_busy"
    assert await _live(engine) == 1


async def test_m4_ac36_the_global_limit_refuses_the_next_user_and_leaves_no_row(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    make_user: MakeUser,
    clock: FakeClock,
) -> None:
    admission = PostgresStreamAdmission(_settings(chat_max_in_flight_global=3), clock)
    users = await _users(make_user, 4)
    async with session_factory() as session:
        results = [await admission.acquire(session, user_id=u.id) for u in users]
    assert [r.admitted for r in results] == [True, True, True, False]
    assert results[3].refusal == "global_busy"
    assert await _live(engine) == 3  # the refused attempt was rolled back


async def test_m4_ac36_release_frees_the_slot_and_is_idempotent(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    make_user: MakeUser,
    clock: FakeClock,
) -> None:
    admission = PostgresStreamAdmission(_settings(chat_max_in_flight_global=1), clock)
    first, second = await _users(make_user, 2)
    async with session_factory() as session:
        held = await admission.acquire(session, user_id=first.id)
        assert held.lease_id is not None
        refused = await admission.acquire(session, user_id=second.id)
        assert refused.refusal == "global_busy"
        await admission.release(session, lease_id=held.lease_id)
        await admission.release(session, lease_id=held.lease_id)  # second call is a no-op
        await admission.release(session, lease_id=uuid.uuid4())  # unknown id is a no-op
        assert (await admission.acquire(session, user_id=second.id)).admitted
        # The same user can start a new stream once their first one has ended.
        assert (await admission.acquire(session, user_id=first.id)).refusal == "global_busy"
    assert await _live(engine) == 1


async def test_m4_ac36_an_expired_lease_gives_its_slot_back_without_a_cleanup_job(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    make_user: MakeUser,
    clock: FakeClock,
) -> None:
    # A lease lasts the stream cap plus the grace: 90 + 30 seconds with the defaults.
    admission = PostgresStreamAdmission(_settings(chat_max_in_flight_global=1), clock)
    crashed, other = await _users(make_user, 2)
    async with session_factory() as session:
        assert (await admission.acquire(session, user_id=crashed.id)).admitted
        # The process died: nobody releases. Just before the expiry the slot is still held.
        clock.advance(seconds=119)
        assert (await admission.acquire(session, user_id=other.id)).refusal == "global_busy"
        assert (await admission.acquire(session, user_id=crashed.id)).refusal == "user_busy"
        # After the expiry another user is admitted, and so is the user with the stale lease.
        clock.advance(seconds=2)
        assert (await admission.acquire(session, user_id=other.id)).admitted
        assert await _live(engine) == 1  # the expired row was removed by that admission
        await admission.release(session, lease_id=(await _only_lease(engine)))
        assert (await admission.acquire(session, user_id=crashed.id)).admitted


async def _only_lease(engine: AsyncEngine) -> uuid.UUID:
    async with engine.connect() as conn:
        return (await conn.execute(select(ChatStreamLease.id))).scalar_one()


async def test_m4_ac36_an_expired_lease_of_the_same_user_does_not_block_a_new_stream(
    session_factory: async_sessionmaker[AsyncSession],
    make_user: MakeUser,
    clock: FakeClock,
) -> None:
    admission = PostgresStreamAdmission(_settings(), clock)
    (user,) = await _users(make_user, 1)
    async with session_factory() as session:
        assert (await admission.acquire(session, user_id=user.id)).admitted
        clock.advance(seconds=121)
        assert (await admission.acquire(session, user_id=user.id)).admitted


@pytest.mark.parametrize("round_number", range(5))
async def test_m4_ac36_simultaneous_admissions_never_exceed_the_global_limit(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    make_user: MakeUser,
    clock: FakeClock,
    round_number: int,
) -> None:
    limit, contenders = 5, 16
    admission = PostgresStreamAdmission(_settings(chat_max_in_flight_global=limit), clock)
    users = await _users(make_user, contenders)
    results = await _acquire_all(admission, session_factory, [u.id for u in users])
    admitted = [r for r in results if r.admitted]
    refused = [r for r in results if not r.admitted]
    assert len(admitted) == limit
    assert {r.refusal for r in refused} == {"global_busy"}
    assert await _live(engine) == limit
    # Freed capacity is usable again: release all, then another full round admits `limit`.
    await _release_all(admission, session_factory, results)
    assert await _live(engine) == 0
    again = await _acquire_all(admission, session_factory, [u.id for u in users])
    assert sum(r.admitted for r in again) == limit


async def test_m4_ac36_the_last_slot_goes_to_exactly_one_of_several_simultaneous_requests(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    make_user: MakeUser,
    clock: FakeClock,
) -> None:
    limit = 4
    admission = PostgresStreamAdmission(_settings(chat_max_in_flight_global=limit), clock)
    users = await _users(make_user, limit - 1 + 6)
    first = await _acquire_all(admission, session_factory, [u.id for u in users[: limit - 1]])
    assert all(r.admitted for r in first)
    # 6 users now race for the one remaining slot.
    race = await _acquire_all(admission, session_factory, [u.id for u in users[limit - 1 :]])
    assert sum(r.admitted for r in race) == 1
    assert await _live(engine) == limit


async def test_m4_ac36_simultaneous_requests_by_one_user_admit_exactly_one(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    make_user: MakeUser,
    clock: FakeClock,
) -> None:
    admission = PostgresStreamAdmission(_settings(), clock)
    (user,) = await _users(make_user, 1)
    results = await _acquire_all(admission, session_factory, [user.id] * 8)
    assert sum(r.admitted for r in results) == 1
    assert {r.refusal for r in results if not r.admitted} == {"user_busy"}
    assert await _live(engine) == 1


async def test_m4_ac36_default_global_limit_is_twenty(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    make_user: MakeUser,
    clock: FakeClock,
) -> None:
    admission = PostgresStreamAdmission(_settings(), clock)
    users = await _users(make_user, 24)
    results = await _acquire_all(admission, session_factory, [u.id for u in users])
    assert sum(r.admitted for r in results) == 20
    assert await _live(engine) == 20


async def test_m4_ac36_deleting_a_user_removes_their_lease(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    make_user: MakeUser,
    clock: FakeClock,
) -> None:
    admission = PostgresStreamAdmission(_settings(chat_max_in_flight_global=1), clock)
    first, second = await _users(make_user, 2)
    async with session_factory() as session:
        assert (await admission.acquire(session, user_id=first.id)).admitted
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": first.id})
        assert (await admission.acquire(session, user_id=second.id)).admitted


async def test_m4_ac36_a_missing_gate_row_fails_closed_instead_of_admitting(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    make_user: MakeUser,
    clock: FakeClock,
) -> None:
    admission = PostgresStreamAdmission(_settings(), clock)
    (user,) = await _users(make_user, 1)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM chat_admission_gate"))
        async with session_factory() as session:
            with pytest.raises(RuntimeError, match="migration 0005"):
                await admission.acquire(session, user_id=user.id)
        assert await _live(engine) == 0
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("INSERT INTO chat_admission_gate (id) VALUES (1)"))

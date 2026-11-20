"""Atomic admission of chat streams on PostgreSQL (correction A, M4-AC36, ADR 0015).

The limits: one active stream per user and ``KS_CHAT_MAX_IN_FLIGHT_GLOBAL`` (20) in total. Counting
``streaming`` messages and then writing one is not safe: two requests can both count 19 and both
pass. Admission is therefore one short transaction on the session's engine, like the quota service:

1. ``SELECT ... FOR UPDATE`` on the one-row ``chat_admission_gate``. Concurrent admissions queue
   here, so the steps below run one at a time. The lock is held for this transaction only (a few
   statements, milliseconds) and is never held while a stream runs.
2. Delete leases past their expiry, so a crashed or cancelled-without-cleanup stream gives its slot
   back and a user whose old lease expired can be admitted again.
3. ``INSERT ... ON CONFLICT (user_id) DO NOTHING``. The unique index makes "one per user" a schema
   rule and not a convention. No row returned means the user already has a live lease.
4. Count the leases. Over the global limit rolls the whole transaction back, so a refusal leaves no
   row behind.

``release`` deletes the lease by id in its own transaction and is idempotent. The stream handler
calls it from its shielded cleanup (CHAT-12, F15). If the handler never runs it, the lease expires
at the stream cap plus ``KS_CHAT_LEASE_GRACE_SECONDS``, which is longer than any stream can last.

No Redis and no advisory or distributed lock: one row lock inside one local transaction. If the
session is not bound to an engine (a test with a bare connection) the work joins the caller's
transaction in a savepoint, as in ``quotas_pg``.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from .chat_interfaces import AdmissionRefusal, AdmissionResult
from .clock import Clock, SystemClock
from .models import ChatAdmissionGate, ChatStreamLease
from .settings import Settings


class _Refused(Exception):
    """Raised inside the transaction to roll it back; carries the refusal."""

    def __init__(self, refusal: AdmissionRefusal) -> None:
        super().__init__(refusal)
        self.refusal: AdmissionRefusal = refusal


class PostgresStreamAdmission:
    def __init__(self, settings: Settings, clock: Clock | None = None) -> None:
        self._global_limit = settings.chat_max_in_flight_global
        self._lease_seconds = settings.chat_max_stream_seconds + settings.chat_lease_grace_seconds
        self._clock: Clock = clock or SystemClock()

    async def acquire(self, session: AsyncSession, *, user_id: uuid.UUID) -> AdmissionResult:
        lease_id = uuid.uuid4()
        bind = session.bind
        try:
            if isinstance(bind, AsyncEngine):
                async with bind.begin() as conn:
                    await self._admit(conn, user_id, lease_id)
            else:
                async with session.begin_nested():
                    await self._admit(session, user_id, lease_id)
        except _Refused as refused:
            return AdmissionResult(None, refused.refusal)
        return AdmissionResult(lease_id, None)

    async def release(self, session: AsyncSession, *, lease_id: uuid.UUID) -> None:
        statement = delete(ChatStreamLease).where(ChatStreamLease.id == lease_id)
        bind = session.bind
        if isinstance(bind, AsyncEngine):
            async with bind.begin() as conn:
                await conn.execute(statement)
        else:
            async with session.begin_nested():
                await session.execute(statement)

    async def _admit(
        self, conn: AsyncConnection | AsyncSession, user_id: uuid.UUID, lease_id: uuid.UUID
    ) -> None:
        now = self._clock.now()
        locked = await conn.execute(
            select(ChatAdmissionGate.id).where(ChatAdmissionGate.id == 1).with_for_update()
        )
        if locked.scalar_one_or_none() is None:
            # Migration 0005 seeds the row. Without it nothing can be admitted safely: fail closed.
            raise RuntimeError("chat_admission_gate row is missing; apply migration 0005")
        await conn.execute(delete(ChatStreamLease).where(ChatStreamLease.expires_at <= now))
        inserted = await conn.execute(
            pg_insert(ChatStreamLease)
            .values(
                id=lease_id,
                user_id=user_id,
                acquired_at=now,
                expires_at=now + timedelta(seconds=self._lease_seconds),
            )
            .on_conflict_do_nothing(index_elements=["user_id"])
            .returning(ChatStreamLease.id)
        )
        if inserted.scalar_one_or_none() is None:
            raise _Refused("user_busy")
        live = (await conn.execute(select(func.count()).select_from(ChatStreamLease))).scalar_one()
        if live > self._global_limit:
            raise _Refused("global_busy")

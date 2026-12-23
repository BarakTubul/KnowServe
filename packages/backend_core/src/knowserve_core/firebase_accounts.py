"""Firebase account state for live KnowServe sessions (AUTH-33, M6-08 item 1).

A Firebase disable, account deletion or password reset (which moves the account's
``tokens_valid_after`` forward) must end the user's KnowServe sessions. KnowServe sessions are its
own opaque DB sessions, so nothing in Firebase reaches them; instead the API re-reads the account:

* at every session exchange (``fresh_status``): a disabled or deleted account, or an ID token
  issued before ``tokens_valid_after``, gets no session;
* on session use (``status_if_due``): at most once per ``RECHECK_INTERVAL`` per Firebase uid and
  process, never on every request. ``apply_account_status`` then revokes the sessions it ends.

So an external disable, deletion or reset ends a KnowServe session at its first use after at most
``RECHECK_INTERVAL`` (5 minutes) on each API instance.

Failure policy: when the lookup fails (Firebase down, no permission), the request continues
(fail open, logged as a warning) and no further lookup is made by this process for
``FAILURE_BACKOFF``. During such an outage the window grows to the outage length, still capped by
the absolute 24-hour session lifetime (AUTH-10). Lookups never hold a database connection.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

import firebase_admin
from firebase_admin import auth, credentials
from sqlalchemy.ext.asyncio import AsyncSession

from . import audit
from .clock import Clock, SystemClock
from .sessions import SessionService
from .settings import Settings

logger = logging.getLogger("knowserve.firebase_accounts")

RECHECK_INTERVAL = timedelta(minutes=5)
FAILURE_BACKOFF = timedelta(seconds=60)
MAX_TRACKED_UIDS = 10_000
_HTTP_TIMEOUT_SECONDS = 5


@dataclass(frozen=True)
class AccountStatus:
    """What the session checks need from the Firebase account."""

    disabled: bool  # also True when the account no longer exists
    tokens_valid_after: datetime | None = None


class AccountLookupUnavailable(Exception):
    """The account could not be read (Firebase unreachable, no permission, misconfiguration)."""


class AccountChecker(Protocol):
    async def lookup(self, uid: str) -> AccountStatus:
        """The account's state; raises ``AccountLookupUnavailable`` when it cannot be read."""
        ...


class FakeAccountChecker:
    """In-memory checker for tests: unknown uids are enabled with no revocation time."""

    def __init__(self) -> None:
        self.statuses: dict[str, AccountStatus | Exception] = {}
        self.calls: list[str] = []

    def set(self, uid: str, status: AccountStatus | Exception) -> None:
        self.statuses[uid] = status

    async def lookup(self, uid: str) -> AccountStatus:
        self.calls.append(uid)
        result = self.statuses.get(uid, AccountStatus(disabled=False))
        if isinstance(result, Exception):
            raise result
        return result


class FirebaseAccountChecker:
    """``auth.get_user`` through the Admin SDK with Application Default Credentials.

    On Cloud Run the credential is the API's runtime service account, which needs permission to
    read Firebase Auth users (for example ``roles/firebaseauth.viewer``). Without it every lookup
    fails and the fail-open policy above applies.
    """

    def __init__(self, settings: Settings) -> None:
        self._project_id = settings.firebase_project_id
        self._app_name = f"knowserve-accounts-{uuid.uuid4().hex}"
        self._app: firebase_admin.App | None = None
        self._lock = threading.Lock()

    def close(self) -> None:
        with self._lock:
            app, self._app = self._app, None
        if app is not None:
            firebase_admin.delete_app(app)

    def _ensure_app(self) -> firebase_admin.App:
        with self._lock:
            if self._app is None:
                if not self._project_id:
                    raise AccountLookupUnavailable("KS_FIREBASE_PROJECT_ID is not configured")
                self._app = firebase_admin.initialize_app(
                    credentials.ApplicationDefault(),
                    {"projectId": self._project_id, "httpTimeout": _HTTP_TIMEOUT_SECONDS},
                    name=self._app_name,
                )
            return self._app

    async def lookup(self, uid: str) -> AccountStatus:
        return await asyncio.to_thread(self._lookup_sync, uid)

    def _lookup_sync(self, uid: str) -> AccountStatus:
        try:
            record = auth.get_user(uid, app=self._ensure_app())
        except auth.UserNotFoundError:
            return AccountStatus(disabled=True)
        except AccountLookupUnavailable:
            raise
        except Exception as exc:  # credentials, permission, transport, quota
            raise AccountLookupUnavailable(type(exc).__name__) from exc
        valid_after_ms = record.tokens_valid_after_timestamp
        valid_after = datetime.fromtimestamp(valid_after_ms / 1000, UTC) if valid_after_ms else None
        return AccountStatus(disabled=bool(record.disabled), tokens_valid_after=valid_after)


class AccountRevalidator:
    """Rate-limited, single-flight account lookups for one API process (see module docstring)."""

    def __init__(
        self,
        checker: AccountChecker,
        clock: Clock | None = None,
        *,
        interval: timedelta = RECHECK_INTERVAL,
        failure_backoff: timedelta = FAILURE_BACKOFF,
        max_tracked: int = MAX_TRACKED_UIDS,
    ) -> None:
        self._checker = checker
        self._clock: Clock = clock or SystemClock()
        self._interval = interval
        self._backoff = failure_backoff
        self._max_tracked = max_tracked
        self._checked: OrderedDict[str, datetime] = OrderedDict()
        self._inflight: dict[str, asyncio.Future[AccountStatus | None]] = {}
        self._backoff_until: datetime | None = None

    @property
    def checker(self) -> AccountChecker:
        return self._checker

    def _due(self, uid: str) -> bool:
        last = self._checked.get(uid)
        return last is None or self._clock.now() - last >= self._interval

    def _backing_off(self) -> bool:
        return self._backoff_until is not None and self._clock.now() < self._backoff_until

    async def status_if_due(self, uid: str) -> AccountStatus | None:
        """The account state if this uid is due for a re-check, else ``None`` (no lookup)."""
        if uid in self._inflight:
            return await asyncio.shield(self._inflight[uid])
        if not self._due(uid) or self._backing_off():
            return None
        return await self._lookup(uid)

    async def fresh_status(self, uid: str) -> AccountStatus | None:
        """A new lookup (session exchange); ``None`` when unavailable (fail open)."""
        if uid in self._inflight:
            return await asyncio.shield(self._inflight[uid])
        if self._backing_off():
            return None
        return await self._lookup(uid)

    async def _lookup(self, uid: str) -> AccountStatus | None:
        future: asyncio.Future[AccountStatus | None] = asyncio.get_running_loop().create_future()
        self._inflight[uid] = future
        result: AccountStatus | None = None
        try:
            result = await self._checker.lookup(uid)
        except AccountLookupUnavailable as exc:
            self._backoff_until = self._clock.now() + self._backoff
            logger.warning("firebase account lookup unavailable: %s", exc)
        except Exception as exc:
            self._backoff_until = self._clock.now() + self._backoff
            logger.warning("firebase account lookup failed: %s", type(exc).__name__)
        else:
            self._mark_checked(uid)
        finally:
            del self._inflight[uid]
            future.set_result(result)
        return result

    def _mark_checked(self, uid: str) -> None:
        self._checked[uid] = self._clock.now()
        self._checked.move_to_end(uid)
        while len(self._checked) > self._max_tracked:
            self._checked.popitem(last=False)


def token_revoked(status: AccountStatus, issued_at: datetime) -> bool:
    """An ID token issued before the account's ``tokens_valid_after`` is revoked."""
    return status.tokens_valid_after is not None and issued_at < status.tokens_valid_after


async def apply_account_status(
    db: AsyncSession,
    service: SessionService,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    status: AccountStatus,
) -> bool:
    """Revoke the sessions the Firebase account state ends; ``True`` if ``session_id`` is one.

    Disabled or deleted account: every live session of the user. Otherwise every live session
    created before ``tokens_valid_after`` (a password reset or a token revocation). Audited and
    committed when anything was revoked. The ``users`` row is not changed, so re-enabling the
    account in Firebase lets the user sign in again.
    """
    if status.disabled:
        revoked = await service.revoke_all_for_user(db, user_id)
        ended = True
        reason = "firebase_user_disabled"
    elif status.tokens_valid_after is not None:
        ids = await service.revoke_created_before(db, user_id, status.tokens_valid_after)
        revoked = len(ids)
        ended = session_id in ids
        reason = "firebase_tokens_revoked"
    else:
        return False
    if revoked:
        await audit.record(
            db, "auth.sessions.revoked_by_firebase", user_id=user_id, reason=reason, revoked=revoked
        )
    await db.commit()
    return ended

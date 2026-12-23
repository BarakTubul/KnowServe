"""M6-08 item 1: Firebase account re-checks are bounded, single-flight and fail open (AUTH-33).
No network: the Admin SDK's ``get_user`` is replaced where the real checker is exercised."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from firebase_admin import auth

from knowserve_core.clock import FakeClock
from knowserve_core.firebase_accounts import (
    FAILURE_BACKOFF,
    RECHECK_INTERVAL,
    AccountLookupUnavailable,
    AccountRevalidator,
    AccountStatus,
    FakeAccountChecker,
    FirebaseAccountChecker,
    token_revoked,
)
from knowserve_core.settings import Settings

pytestmark = pytest.mark.m6


def _settings(values: dict[str, Any]) -> Settings:
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


class _SlowChecker(FakeAccountChecker):
    async def lookup(self, uid: str) -> AccountStatus:
        await asyncio.sleep(0.05)
        return await super().lookup(uid)


async def test_m6_auth_33_recheck_happens_once_per_interval_per_uid() -> None:
    clock, checker = FakeClock(), FakeAccountChecker()
    revalidator = AccountRevalidator(checker, clock)
    assert await revalidator.status_if_due("a") == AccountStatus(disabled=False)
    assert await revalidator.status_if_due("a") is None
    assert await revalidator.status_if_due("b") is not None
    clock.advance(seconds=RECHECK_INTERVAL.total_seconds())
    assert await revalidator.status_if_due("a") is not None
    assert checker.calls == ["a", "b", "a"]


async def test_m6_auth_33_concurrent_rechecks_share_one_lookup() -> None:
    checker = _SlowChecker()
    checker.set("a", AccountStatus(disabled=True))
    revalidator = AccountRevalidator(checker, FakeClock())
    results = await asyncio.gather(*(revalidator.status_if_due("a") for _ in range(10)))
    assert results == [AccountStatus(disabled=True)] * 10
    assert checker.calls == ["a"]


async def test_m6_auth_33_failure_backs_off_for_every_uid_then_retries() -> None:
    clock, checker = FakeClock(), FakeAccountChecker()
    checker.set("a", AccountLookupUnavailable("down"))
    revalidator = AccountRevalidator(checker, clock)
    assert await revalidator.status_if_due("a") is None
    assert await revalidator.status_if_due("b") is None
    assert await revalidator.fresh_status("c") is None
    assert checker.calls == ["a"]
    clock.advance(seconds=FAILURE_BACKOFF.total_seconds())
    assert await revalidator.status_if_due("b") == AccountStatus(disabled=False)


async def test_m6_auth_33_unexpected_checker_error_also_fails_open() -> None:
    checker = FakeAccountChecker()
    checker.set("a", RuntimeError("boom"))
    assert await AccountRevalidator(checker, FakeClock()).status_if_due("a") is None


async def test_m6_auth_33_fresh_status_always_looks_up() -> None:
    checker = FakeAccountChecker()
    revalidator = AccountRevalidator(checker, FakeClock())
    await revalidator.fresh_status("a")
    await revalidator.fresh_status("a")
    assert checker.calls == ["a", "a"]
    assert await revalidator.status_if_due("a") is None  # the exchange seeded the interval


async def test_m6_auth_33_tracked_uids_are_bounded() -> None:
    checker = FakeAccountChecker()
    revalidator = AccountRevalidator(checker, FakeClock(), max_tracked=2)
    for uid in ("a", "b", "c"):
        await revalidator.status_if_due(uid)
    assert await revalidator.status_if_due("a") is not None  # evicted, so checked again
    assert checker.calls == ["a", "b", "c", "a"]


def test_m6_auth_33_token_revoked_compares_issue_time_with_tokens_valid_after() -> None:
    cut = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)
    status = AccountStatus(disabled=False, tokens_valid_after=cut)
    assert token_revoked(status, cut - timedelta(seconds=1))
    assert not token_revoked(status, cut)
    assert not token_revoked(AccountStatus(disabled=False), cut)


# --- the real checker's mapping of Admin SDK results ------------------------------------------


@pytest.fixture
def real_checker() -> Any:
    settings = _settings(
        {
            "database_url": "postgresql+asyncpg://u:p@localhost/db",
            "firebase_project_id": "demo-knowserve",
        }
    )
    checker = FirebaseAccountChecker(settings)
    yield checker
    checker.close()


async def test_m6_auth_33_real_checker_maps_disabled_and_tokens_valid_after(
    real_checker: FirebaseAccountChecker, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = SimpleNamespace(disabled=True, tokens_valid_after_timestamp=1_765_000_000_000)
    monkeypatch.setattr(auth, "get_user", lambda uid, app=None: record)
    status = await real_checker.lookup("uid-1")
    assert status == AccountStatus(
        disabled=True, tokens_valid_after=datetime.fromtimestamp(1_765_000_000, UTC)
    )


async def test_m6_auth_33_real_checker_treats_a_deleted_account_as_disabled(
    real_checker: FirebaseAccountChecker, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(uid: str, app: Any = None) -> Any:
        raise auth.UserNotFoundError("no user")

    monkeypatch.setattr(auth, "get_user", missing)
    assert await real_checker.lookup("uid-1") == AccountStatus(disabled=True)


async def test_m6_auth_33_real_checker_reports_other_errors_as_unavailable(
    real_checker: FirebaseAccountChecker, monkeypatch: pytest.MonkeyPatch
) -> None:
    def denied(uid: str, app: Any = None) -> Any:
        raise PermissionError("no permission")

    monkeypatch.setattr(auth, "get_user", denied)
    with pytest.raises(AccountLookupUnavailable):
        await real_checker.lookup("uid-1")


async def test_m6_auth_33_real_checker_without_a_project_is_unavailable() -> None:
    settings = _settings({"database_url": "postgresql+asyncpg://u:p@localhost/db"})
    with pytest.raises(AccountLookupUnavailable):
        await FirebaseAccountChecker(settings).lookup("uid-1")

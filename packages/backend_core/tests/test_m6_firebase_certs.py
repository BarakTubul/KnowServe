"""M6-08 item 4: Google certificate fetches are cached, single-flight and backed off (AUTH-30,
SEC-13). No network: the SDK's certificate transport is replaced by a counting fake."""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from firebase_admin import _token_gen, auth
from google.auth import crypt as google_crypt
from google.auth import exceptions as google_exceptions
from google.auth import jwt as google_jwt

from knowserve_core.firebase_certs import (
    DEFAULT_TTL_SECONDS,
    FAILURE_BACKOFF_SECONDS,
    MAX_TTL_SECONDS,
    MIN_TTL_SECONDS,
    CachedCertificateRequest,
    ttl_from_headers,
)
from knowserve_core.firebase_tokens import InvalidToken, VerifierUnavailable
from knowserve_core.firebase_verifier import EMULATOR_ENV_VAR, FirebaseTokenVerifier
from knowserve_core.settings import Settings
from knowserve_core.testing import DEFAULT_PROJECT_ID

pytestmark = pytest.mark.m6


def _settings(values: dict[str, Any]) -> Settings:
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


URL = "https://certs.example.test/x509"
KID = "kid-1"


class _Response:
    def __init__(self, data: bytes, status: int = 200, headers: dict[str, str] | None = None):
        self.status = status
        self.data = data
        self.headers = headers or {}


class _Delegate:
    """Counts calls; answers with ``response`` or raises ``error``."""

    def __init__(self, response: _Response | None = None, delay: float = 0.0) -> None:
        self.response = response or _Response(b"{}", headers={"Cache-Control": "max-age=600"})
        self.error: Exception | None = None
        self.delay = delay
        self.calls = 0
        self._lock = threading.Lock()

    def __call__(self, url: str, **kwargs: Any) -> _Response:
        with self._lock:
            self.calls += 1
        if self.delay:
            time.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return self.response


class _Monotonic:
    def __init__(self) -> None:
        self.value = 1000.0

    def __call__(self) -> float:
        return self.value


def test_m6_auth_30_certificates_are_fetched_once_while_cached() -> None:
    delegate, now = _Delegate(), _Monotonic()
    request = CachedCertificateRequest(delegate, monotonic=now)
    for _ in range(100):
        assert request(URL).status == 200
    assert delegate.calls == 1


def test_m6_auth_30_cache_follows_max_age_then_refetches_once() -> None:
    delegate, now = _Delegate(), _Monotonic()
    request = CachedCertificateRequest(delegate, monotonic=now)
    request(URL)
    now.value += 599
    request(URL)
    assert delegate.calls == 1
    now.value += 1
    request(URL)
    request(URL)
    assert delegate.calls == 2


def test_m6_auth_30_ttl_comes_from_cache_control_and_is_clamped() -> None:
    assert ttl_from_headers({"Cache-Control": "public, max-age=19800, must-revalidate"}) == 19800
    assert ttl_from_headers({"cache-control": "max-age=1000", "Age": "400"}) == 600
    assert ttl_from_headers({"Cache-Control": "max-age=0"}) == MIN_TTL_SECONDS
    assert ttl_from_headers({"Cache-Control": "no-cache"}) == DEFAULT_TTL_SECONDS
    assert ttl_from_headers({"Cache-Control": f"max-age={10**9}"}) == MAX_TTL_SECONDS
    assert ttl_from_headers(None) == DEFAULT_TTL_SECONDS


def test_m6_auth_30_concurrent_refreshes_make_one_fetch() -> None:
    delegate = _Delegate(delay=0.2)
    request = CachedCertificateRequest(delegate)
    barrier = threading.Barrier(20)
    results: list[int] = []

    def worker() -> None:
        barrier.wait()
        results.append(request(URL).status)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == [200] * 20
    assert delegate.calls == 1


def test_sec_13_m6_failed_fetch_backs_off_without_new_outbound_calls() -> None:
    delegate, now = _Delegate(), _Monotonic()
    delegate.error = google_exceptions.TransportError("down")
    request = CachedCertificateRequest(delegate, monotonic=now)
    for _ in range(50):
        with pytest.raises(google_exceptions.TransportError):
            request(URL)
    assert delegate.calls == 1
    now.value += FAILURE_BACKOFF_SECONDS
    delegate.error = None
    assert request(URL).status == 200
    assert delegate.calls == 2


def test_sec_13_m6_non_200_response_backs_off_and_is_not_cached() -> None:
    delegate, now = _Delegate(_Response(b"", status=502)), _Monotonic()
    request = CachedCertificateRequest(delegate, monotonic=now)
    assert request(URL).status == 502
    with pytest.raises(google_exceptions.TransportError):
        request(URL)
    assert delegate.calls == 1


def test_sec_13_m6_expired_certificates_are_not_served_during_an_outage() -> None:
    delegate, now = _Delegate(), _Monotonic()
    request = CachedCertificateRequest(delegate, monotonic=now)
    request(URL)
    now.value += 601
    delegate.error = google_exceptions.TransportError("down")
    with pytest.raises(google_exceptions.TransportError):
        request(URL)
    with pytest.raises(google_exceptions.TransportError):
        request(URL)
    assert delegate.calls == 2


# --- through the real verifier and the Admin SDK ----------------------------------------------


def _new_key(kid: str = KID) -> tuple[google_crypt.RSASigner, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public_pem = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return google_crypt.RSASigner.from_string(private_pem, kid), public_pem.decode()


@pytest.fixture(scope="module")
def signing_key() -> tuple[google_crypt.RSASigner, str]:
    return _new_key()


def _claims() -> dict[str, Any]:
    now = int(datetime.now(UTC).timestamp())
    return {
        "iss": f"https://securetoken.google.com/{DEFAULT_PROJECT_ID}",
        "aud": DEFAULT_PROJECT_ID,
        "sub": "uid-1",
        "iat": now,
        "auth_time": now,
        "exp": now + 3600,
        "firebase": {"sign_in_provider": "password"},
    }


@pytest.fixture
def counted(
    monkeypatch: pytest.MonkeyPatch, signing_key: tuple[google_crypt.RSASigner, str]
) -> Iterator[dict[str, Any]]:
    monkeypatch.delenv(EMULATOR_ENV_VAR, raising=False)
    state: dict[str, Any] = {"calls": 0, "error": None}

    def fake_fetch(self: Any, url: str, *args: Any, **kwargs: Any) -> _Response:
        state["calls"] += 1
        if state["error"] is not None:
            raise state["error"]
        body = json.dumps({KID: signing_key[1]}).encode()
        return _Response(body, headers={"Cache-Control": "public, max-age=20000"})

    monkeypatch.setattr(_token_gen.CertificateFetchRequest, "__call__", fake_fetch)
    settings = _settings(
        {
            "database_url": "postgresql+asyncpg://u:p@localhost/db",
            "firebase_project_id": DEFAULT_PROJECT_ID,
        }
    )
    verifier = FirebaseTokenVerifier(settings)
    state["verifier"] = verifier
    yield state
    verifier.close()


async def test_m6_auth_30_unknown_key_ids_never_trigger_a_certificate_fetch(
    counted: dict[str, Any], signing_key: tuple[google_crypt.RSASigner, str]
) -> None:
    verifier: FirebaseTokenVerifier = counted["verifier"]
    for _ in range(30):
        forged = google_jwt.encode(signing_key[0], _claims(), key_id=uuid.uuid4().hex).decode()
        with pytest.raises(InvalidToken):
            await verifier.verify(forged)
    valid = google_jwt.encode(signing_key[0], _claims(), key_id=KID).decode()
    assert (await verifier.verify(valid)).uid == "uid-1"
    assert counted["calls"] == 1


async def test_sec_13_m6_key_outage_makes_one_fetch_per_backoff_and_fails_closed(
    counted: dict[str, Any], signing_key: tuple[google_crypt.RSASigner, str]
) -> None:
    counted["error"] = google_exceptions.TransportError("down")
    verifier: FirebaseTokenVerifier = counted["verifier"]
    token = google_jwt.encode(signing_key[0], _claims(), key_id=KID).decode()
    for _ in range(20):
        with pytest.raises(VerifierUnavailable):
            await verifier.verify(token)
    assert counted["calls"] == 1


async def test_m6_auth_30_sdk_verifier_uses_the_installed_certificate_cache(
    counted: dict[str, Any], signing_key: tuple[google_crypt.RSASigner, str]
) -> None:
    """Pins the firebase-admin internals the cache relies on (fails on an SDK layout change)."""
    verifier: FirebaseTokenVerifier = counted["verifier"]
    await verifier.verify(google_jwt.encode(signing_key[0], _claims(), key_id=KID).decode())
    app = verifier._app  # pyright: ignore[reportPrivateUsage]
    client = auth._get_client(app)  # pyright: ignore[reportPrivateUsage]
    installed = client._token_verifier.request  # pyright: ignore[reportPrivateUsage]
    assert isinstance(installed, CachedCertificateRequest)
    assert installed is verifier._cert_request  # pyright: ignore[reportPrivateUsage]
    assert os.environ.get(EMULATOR_ENV_VAR) is None

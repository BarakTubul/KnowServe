"""Cached, single-flight fetch of Google's ID-token signing certificates (M6-08, item 4).

The Admin SDK fetches ``https://www.googleapis.com/robot/v1/metadata/x509/...`` through a
``google.auth.transport.Request`` on every verification and relies on ``cachecontrol`` for caching.
That cache does not cover failures (every request during an outage refetches) and does not merge
concurrent refreshes. ``CachedCertificateRequest`` wraps the SDK's request object and bounds the
outbound fetches whatever the callers send:

* a successful response is kept for its ``Cache-Control: max-age`` (clamped to
  ``[MIN_TTL_SECONDS, MAX_TTL_SECONDS]``; ``DEFAULT_TTL_SECONDS`` when the header is missing);
* concurrent callers that find the cache expired wait for one fetch (single flight);
* after a failed fetch no new fetch is made for ``FAILURE_BACKOFF_SECONDS``; callers get a
  ``TransportError`` at once, which the verifier maps to ``VerifierUnavailable`` (503, fail closed,
  SEC-13). Expired certificates are never served;
* an unknown ``kid`` never triggers a fetch: ``google.oauth2.id_token`` looks the key id up in the
  certificates this object returns and rejects the token.

So the outbound rate is at most one fetch per ``max-age`` while healthy and one per
``FAILURE_BACKOFF_SECONDS`` while failing, per process.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any

from google.auth import exceptions as google_exceptions
from google.auth import transport

logger = logging.getLogger("knowserve.firebase_certs")

DEFAULT_TTL_SECONDS = 300.0
MIN_TTL_SECONDS = 60.0
MAX_TTL_SECONDS = 24 * 3600.0
FAILURE_BACKOFF_SECONDS = 30.0

_MAX_AGE = re.compile(r"(?:^|[,\s])max-age\s*=\s*\"?(\d+)\"?", re.IGNORECASE)


class _CachedResponse(transport.Response):
    """An immutable copy of a successful certificate response."""

    def __init__(self, headers: Mapping[str, str], data: bytes) -> None:
        self._headers = dict(headers)
        self._data = data

    @property
    def status(self) -> int:
        return 200

    @property
    def headers(self) -> Mapping[str, str]:
        return self._headers

    @property
    def data(self) -> bytes:
        return self._data


def ttl_from_headers(headers: Mapping[str, str] | None) -> float:
    """Seconds to keep a response, from ``Cache-Control: max-age`` minus ``Age``, clamped."""
    lowered = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    match = _MAX_AGE.search(lowered.get("cache-control", ""))
    if match is None:
        return DEFAULT_TTL_SECONDS
    ttl = float(match.group(1))
    age = lowered.get("age", "").strip()
    if age.isdigit():
        ttl -= float(age)
    return min(MAX_TTL_SECONDS, max(MIN_TTL_SECONDS, ttl))


class CachedCertificateRequest(transport.Request):
    """A ``google.auth`` transport that caches GET responses per URL (see the module docstring)."""

    def __init__(
        self,
        delegate: Callable[..., Any],
        *,
        monotonic: Callable[[], float] = time.monotonic,
        failure_backoff_seconds: float = FAILURE_BACKOFF_SECONDS,
    ) -> None:
        self._delegate = delegate
        self._monotonic = monotonic
        self._backoff = failure_backoff_seconds
        self._lock = threading.Lock()
        self._entries: dict[str, tuple[_CachedResponse, float]] = {}
        self._retry_after: dict[str, float] = {}
        self.fetches = 0  # outbound attempts, for tests and diagnostics

    def _fresh(self, url: str) -> _CachedResponse | None:
        entry = self._entries.get(url)
        if entry is not None and self._monotonic() < entry[1]:
            return entry[0]
        return None

    def __call__(
        self,
        url: str,
        method: str = "GET",
        body: Any = None,
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> transport.Response:
        if method.upper() != "GET" or body is not None:
            return self._delegate(
                url, method=method, body=body, headers=headers, timeout=timeout, **kwargs
            )
        cached = self._fresh(url)
        if cached is not None:
            return cached
        with self._lock:  # single flight: later callers find the fresh entry
            cached = self._fresh(url)
            if cached is not None:
                return cached
            now = self._monotonic()
            if now < self._retry_after.get(url, float("-inf")):
                raise google_exceptions.TransportError(
                    "certificate fetch is backing off after a failure"
                )
            self.fetches += 1
            try:
                response = self._delegate(
                    url, method="GET", headers=headers, timeout=timeout, **kwargs
                )
            except Exception:
                self._retry_after[url] = now + self._backoff
                logger.warning("firebase certificate fetch failed; backing off")
                raise
            if response.status != 200:
                self._retry_after[url] = now + self._backoff
                logger.warning("firebase certificate fetch returned %s", response.status)
                return response
            response_headers = dict(response.headers or {})
            stored = _CachedResponse(response_headers, bytes(response.data))
            self._entries[url] = (stored, now + ttl_from_headers(response_headers))
            self._retry_after.pop(url, None)
            return stored

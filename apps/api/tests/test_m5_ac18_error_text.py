"""M5-AC18 (M5-06, decision 4): job and revision error text carries codes and safe text only.

Handlers raise exceptions whose messages (and causes) quote a fake storage key and bucket, a
fake secret, extracted PDF text and a provider response body. None of it may reach
``jobs.last_error``, ``outbox.last_error``, ``document_revisions.failure_reason``, the Worker's
HTTP answer, the logs, the Admin document detail and list, or the status stream. Real PostgreSQL,
the real Worker and API apps, fake QStash signatures, publisher and object store. Hard gate: no
skips, no xfails.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from conftest import sign_qstash_delivery
from knowserve_api.admin import events as events_module
from knowserve_api.app import create_app as create_api
from knowserve_core.clock import FakeClock
from knowserve_core.ingestion_contract import FailureCode
from knowserve_core.job_claims import job_error, safe_job_error
from knowserve_core.job_hooks import NonRetryableJobError, RetryableJobError
from knowserve_core.jobs import enqueue_job
from knowserve_core.object_store import FakeObjectStore
from knowserve_core.qstash import FakePublisher
from knowserve_core.ratelimit_pg import PostgresRateLimiter
from knowserve_core.revision_hooks import mark_revision_failed
from knowserve_core.settings import Settings
from knowserve_core.testing import make_document
from knowserve_worker.app import JobContext
from knowserve_worker.app import create_app as create_worker

pytestmark = [pytest.mark.m5, pytest.mark.worker, pytest.mark.api, pytest.mark.integration]

Factory = async_sessionmaker[AsyncSession]
Handler = Callable[[JobContext], Awaitable[None]]

KEY = "local-only-qstash-current-key-not-a-secret"
WORKER_URL = "https://worker.test"
RUN_URL = WORKER_URL + "/internal/jobs/run"
INGEST = "ingest_revision"

# Fake values only: nothing here is a real key, bucket or document.
STORAGE_KEY = "documents/0b5e1c2d/rev-77aa.pdf"
BUCKET = "knowserve-m5ac18-fake-bucket"
SECRET = "sk-live-M5AC18FAKE0123456789abcdef"
PDF_TEXT = "Confidential salary table: Dana 41200"
PROVIDER_BODY = '{"error":{"message":"Incorrect API key provided: sk-live-M5AC18FAKE"}}'
POISON = f"s3://{BUCKET}/{STORAGE_KEY} token={SECRET} text={PDF_TEXT!r} body={PROVIDER_BODY}"
MARKERS = (STORAGE_KEY, BUCKET, SECRET, "M5AC18FAKE", "salary", "Dana 41200", "Incorrect API")

# <CODE> or <CODE>: <plain words>, exactly what job_claims allows.
SAFE_LAST_ERROR = re.compile(r"[A-Z_]+(?:: [A-Za-z_][A-Za-z0-9_]*(?:(?: | <- )[A-Za-z0-9_]+)*)?")


def assert_clean(where: str, value: object) -> None:
    rendered = value if isinstance(value, str) else repr(value)
    for marker in MARKERS:
        assert marker not in rendered, f"{marker!r} leaked into {where}"


# --- unit: the last_error gate -----------------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        POISON,
        STORAGE_KEY,
        SECRET,
        PDF_TEXT,
        PROVIDER_BODY,
        f"INTERNAL_ERROR: {STORAGE_KEY}",
        f"EMBEDDING_FAILED: {PROVIDER_BODY}",
        f"INTERNAL_ERROR: {PDF_TEXT}",
        f"INTERNAL_ERROR: RuntimeError {SECRET}",
        "INTERNAL_ERROR: " + "Word " * 60,  # over the length cap
        "INTERNAL_ERROR: line\nbreak",
    ],
)
def test_m5_ac18_safe_job_error_keeps_only_the_code_of_unsafe_text(raw: str) -> None:
    stored = safe_job_error(raw, fallback=FailureCode.STORAGE_UNAVAILABLE)
    assert_clean("safe_job_error", stored)
    assert stored in {c.value for c in FailureCode}
    if raw.startswith(("INTERNAL_ERROR", "EMBEDDING_FAILED")):
        assert stored == raw.split(":", 1)[0]  # the leading code survives
    else:
        assert stored == "STORAGE_UNAVAILABLE"  # no code at all: the fallback


@pytest.mark.parametrize(
    "safe",
    [
        "EMBEDDING_FAILED",
        "INTERNAL_ERROR: RuntimeError <- ValueError",
        "PROCESSING_TIMEOUT: handler timed out",
        "PROCESSING_CRASHED: attempt cap reached without a result",
    ],
)
def test_m5_ac18_safe_job_error_keeps_codes_and_fixed_phrases(safe: str) -> None:
    assert safe_job_error(safe) == safe


def test_m5_ac18_job_error_drops_an_unsafe_detail() -> None:
    assert job_error(FailureCode.INVALID_PDF, STORAGE_KEY) == "INVALID_PDF"
    assert job_error(FailureCode.INVALID_PDF, "no handler for job type") == (
        "INVALID_PDF: no handler for job type"
    )


async def test_m5_ac18_failure_reason_accepts_codes_only(session_factory: Factory) -> None:
    async with session_factory() as s, s.begin():
        with pytest.raises(ValueError):
            await mark_revision_failed(s, uuid.uuid4(), POISON)  # type: ignore[arg-type]


# --- integration: Worker failures, then everything an Admin or operator can read --------------


def _raise_poisoned(kind: str) -> Handler:
    """A handler failing the way a careless provider or parser wrapper would."""

    async def handler(ctx: JobContext) -> None:
        cause = ValueError(POISON)
        if kind == "generic":
            raise RuntimeError(POISON) from cause
        if kind == "retryable":
            raise RetryableJobError(FailureCode.EMBEDDING_FAILED) from cause
        if kind == "terminal":
            raise NonRetryableJobError(FailureCode.INVALID_PDF) from cause
        if kind == "timeout":
            raise TimeoutError(POISON)
        if kind == "odd_class":  # a class built at run time can be named anything
            raise type(f"{STORAGE_KEY} {SECRET}", (Exception,), {})(POISON)
        raise AssertionError(kind)

    return handler


def _worker(url: str, engine: AsyncEngine, handler: Handler, max_attempts: int) -> Any:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,  # pyright: ignore[reportCallIssue]
        database_url=url,
        env="local",
        qstash_current_signing_key=KEY,
        qstash_next_signing_key="local-only-qstash-next-key-not-a-secret",
        worker_public_url=WORKER_URL,
        job_max_attempts=max_attempts,
    )
    return create_worker(
        settings, engine=engine, publisher=FakePublisher(), handlers={INGEST: handler}
    )


def _api(engine: AsyncEngine, clock: FakeClock) -> Any:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,  # pyright: ignore[reportCallIssue]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        api_allowed_origins=["http://localhost:5173"],
        # A non-terminal document's stream ends at the cap; keep it short.
        sse_max_seconds=1,
        sse_keepalive_seconds=1,
    )
    return create_api(
        settings,
        engine=engine,
        publisher=FakePublisher(),
        rate_limiter=PostgresRateLimiter(clock),
        clock=clock,
        object_store=FakeObjectStore(),
    )


async def _job_with_revision(factory: Factory) -> tuple[uuid.UUID, uuid.UUID, str]:
    async with factory() as s, s.begin():
        doc = await make_document(s, status="queued")
        job = await enqueue_job(s, INGEST)
        await s.execute(
            text("UPDATE outbox SET status = 'published', published_at = now() WHERE job_id = :j"),
            {"j": job.id},
        )
        row = (
            await s.execute(
                text(
                    "UPDATE document_revisions SET job_id = :j WHERE document_id = :d "
                    "RETURNING storage_key"
                ),
                {"j": job.id, "d": doc.id},
            )
        ).one()
        return job.id, doc.id, row.storage_key


async def _deliver(client: httpx.AsyncClient, job_id: uuid.UUID) -> httpx.Response:
    body = json.dumps({"schema_version": 1, "job_id": str(job_id)}).encode()
    token = sign_qstash_delivery(body, KEY, RUN_URL)
    return await client.post(
        "/internal/jobs/run", content=body, headers={"Upstash-Signature": token}
    )


def _admin_get(client: httpx.AsyncClient, path: str, session: Any) -> Any:
    cookie = "; ".join(f"{k}={v}" for k, v in session.cookies.items())
    return client.get(path, headers={"Cookie": cookie})


@pytest.mark.parametrize(
    ("kind", "max_attempts", "code"),
    [
        ("generic", 1, "INTERNAL_ERROR"),
        ("generic", 4, None),  # released for another attempt, revision not failed yet
        ("retryable", 1, "EMBEDDING_FAILED"),
        ("retryable", 4, None),
        ("terminal", 4, "INVALID_PDF"),
        ("timeout", 1, "PROCESSING_TIMEOUT"),
        ("odd_class", 1, "INTERNAL_ERROR"),
    ],
)
async def test_m5_ac18_poisoned_failures_never_reach_last_error_reason_api_stream_or_logs(
    engine: AsyncEngine,
    session_factory: Factory,
    database_url: str,
    clock: FakeClock,
    make_user: Any,
    make_session: Any,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    max_attempts: int,
    code: str | None,
) -> None:
    monkeypatch.setattr(events_module, "POLL_SECONDS", 0.05)
    job_id, doc_id, storage_key = await _job_with_revision(session_factory)
    worker = _worker(database_url, engine, _raise_poisoned(kind), max_attempts)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=worker, raise_app_exceptions=False),
        base_url=WORKER_URL,
    ) as c:
        response = await _deliver(c, job_id)
    assert response.status_code == 500
    assert_clean("the Worker response", response.text)

    async with session_factory() as s:
        job = (await s.execute(text("SELECT * FROM jobs WHERE id = :id"), {"id": job_id})).one()
        outbox = (
            await s.execute(text("SELECT * FROM outbox WHERE job_id = :id"), {"id": job_id})
        ).one()
        revision = (
            await s.execute(
                text("SELECT * FROM document_revisions WHERE job_id = :id"), {"id": job_id}
            )
        ).one()
    assert job.last_error is not None
    assert SAFE_LAST_ERROR.fullmatch(job.last_error), job.last_error
    assert_clean("jobs.last_error", job.last_error)
    assert_clean("outbox", tuple(outbox))
    assert_clean("document_revisions", tuple(revision))
    if code is None:
        assert (job.status, revision.status, revision.failure_reason) == ("queued", "queued", None)
    else:
        assert job.status == "failed" and job.last_error.split(":", 1)[0] == code
        assert (revision.status, revision.failure_reason) == ("failed", code)

    # Everything the Admin reads: detail, list and the status stream.
    admin = await make_session(await make_user("admin"), department_id=None)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_api(engine, clock)), base_url="https://api.test"
    ) as api:
        detail = await _admin_get(api, f"/v1/admin/documents/{doc_id}", admin)
        listing = await _admin_get(api, "/v1/admin/documents", admin)
        stream = await _admin_get(api, f"/v1/admin/documents/{doc_id}/events", admin)
    assert detail.status_code == listing.status_code == stream.status_code == 200
    assert stream.headers["content-type"].startswith("text/event-stream")
    for where, body in (("detail", detail), ("list", listing), ("stream", stream)):
        assert_clean(f"the Admin {where}", body.text)
        assert storage_key not in body.text
        assert "last_error" not in body.text
        if ": " in job.last_error:  # a bare code is also the public failure_code
            assert job.last_error not in body.text
    if code is not None:
        assert detail.json()["failure_code"] == code
        assert '"failure_code":"' + code + '"' in stream.text.replace(": ", ":")

    assert_clean("the logs", capsys.readouterr().out)


async def test_m5_ac18_unsafe_text_already_stored_is_never_shown_to_the_admin(
    engine: AsyncEngine,
    session_factory: Factory,
    clock: FakeClock,
    make_user: Any,
    make_session: Any,
) -> None:
    """Defense in depth: rows written before M5-06 (or by a future bug) hold unsafe text. The
    Admin API reads only the code and the catalog message, so the text still never shows."""
    job_id, doc_id, _ = await _job_with_revision(session_factory)
    async with session_factory() as s, s.begin():
        await s.execute(
            text("UPDATE jobs SET status = 'failed', last_error = :e WHERE id = :id"),
            {"e": POISON, "id": job_id},
        )
        await s.execute(
            text("UPDATE outbox SET last_error = :e WHERE job_id = :id"),
            {"e": POISON, "id": job_id},
        )
        await s.execute(
            text(
                "UPDATE document_revisions SET status = 'failed', failure_reason = :e "
                "WHERE job_id = :id"
            ),
            {"e": POISON, "id": job_id},
        )
    admin = await make_session(await make_user("admin"), department_id=None)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_api(engine, clock)), base_url="https://api.test"
    ) as api:
        detail = await _admin_get(api, f"/v1/admin/documents/{doc_id}", admin)
        listing = await _admin_get(api, "/v1/admin/documents", admin)
        stream = await _admin_get(api, f"/v1/admin/documents/{doc_id}/events", admin)
    for where, body in (("detail", detail), ("list", listing), ("stream", stream)):
        assert body.status_code == 200
        assert_clean(f"the Admin {where}", body.text)
    assert detail.json()["failure_code"] == "INTERNAL_ERROR"

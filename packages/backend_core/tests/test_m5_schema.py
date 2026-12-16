"""M5-01 tests: migration 0007 (superseded revisions, sweep indexes, display name cap) and the
lifecycle settings. Schema level only; the behaviour is tested by M5-02 and M5-03."""

from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from knowserve_core.lifecycle_contract import DISPLAY_NAME_MAX_CHARS
from knowserve_core.models import Base, User
from knowserve_core.settings import Settings

pytestmark = [pytest.mark.m5, pytest.mark.integration]


async def test_m5_schema_revision_and_user_columns_match_the_models(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        for table in ("document_revisions", "documents", "users"):
            db_columns = await conn.run_sync(
                lambda c, t=table: {col["name"] for col in inspect(c).get_columns(t)}
            )
            assert db_columns == {col.name for col in Base.metadata.tables[table].columns}, table


async def test_m5_ing20_the_sweep_indexes_are_partial(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT indexname, indexdef FROM pg_indexes WHERE indexname IN "
                    "('ix_documents_deleted_at', 'ix_document_revisions_superseded_at')"
                )
            )
        ).all()
    found = {name: definition for name, definition in rows}
    assert "WHERE (deleted_at IS NOT NULL)" in found["ix_documents_deleted_at"]
    assert "WHERE (superseded_at IS NOT NULL)" in found["ix_document_revisions_superseded_at"]


async def test_m5_display_name_longer_than_the_cap_is_rejected_by_the_database(
    engine: AsyncEngine,
) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        ok = User(
            firebase_uid=f"uid-{uuid.uuid4().hex[:12]}",
            kind="registered",
            display_name="x" * DISPLAY_NAME_MAX_CHARS,
        )
        session.add(ok)
        await session.flush()
        session.add(
            User(
                firebase_uid=f"uid-{uuid.uuid4().hex[:12]}",
                kind="registered",
                display_name="x" * (DISPLAY_NAME_MAX_CHARS + 1),
            )
        )
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()


def test_m5_lifecycle_settings_have_safe_defaults_and_bounds() -> None:
    base = {"_env_file": None, "database_url": "postgresql+asyncpg://u:p@localhost/db"}
    settings = Settings(**base)  # type: ignore[arg-type]
    assert settings.lifecycle_grace_days == 7
    assert settings.lifecycle_sweep_batch == 50
    for field, bad in (("lifecycle_grace_days", 0), ("lifecycle_sweep_batch", 501)):
        with pytest.raises(ValidationError):
            Settings(**base, **{field: bad})  # type: ignore[arg-type]

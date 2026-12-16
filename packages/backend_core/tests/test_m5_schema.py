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


def test_m5_ac19_migration_0007_shortens_existing_long_names_and_downgrades(
    database_url: str,
) -> None:
    """``0007`` shortens a display name longer than the cap before adding the check, so it applies
    to existing data; the downgrade drops the check again. Runs on its own disposable database."""
    import asyncio
    import os

    from alembic import command
    from alembic.config import Config

    from conftest import ALEMBIC_INI
    from knowserve_core.db import create_engine

    name = f"knowserve_test_m5_{uuid.uuid4().hex[:8]}"
    admin_url = database_url.rsplit("/", 1)[0] + "/postgres"
    url = database_url.rsplit("/", 1)[0] + f"/{name}"

    async def run(target: str, sql: str, **params: object) -> list[object]:
        eng = create_engine(target, null_pool=True)
        try:
            async with eng.connect() as conn:
                if target == admin_url:
                    await conn.execution_options(isolation_level="AUTOCOMMIT")
                result = await conn.execute(text(sql), params)
                rows = list(result.scalars()) if result.returns_rows else []
                await conn.commit()
                return rows
        finally:
            await eng.dispose()

    previous = os.environ.get("KS_DATABASE_URL")
    asyncio.run(run(admin_url, f'CREATE DATABASE "{name}"'))
    try:
        os.environ["KS_DATABASE_URL"] = url
        cfg = Config(str(ALEMBIC_INI))
        command.upgrade(cfg, "0006")
        long_name = "L" * (DISPLAY_NAME_MAX_CHARS + 40)
        asyncio.run(
            run(
                url,
                "INSERT INTO users (firebase_uid, kind, email, display_name) "
                "VALUES ('uid-long', 'registered', 'long@example.test', :n)",
                n=long_name,
            )
        )
        command.upgrade(cfg, "0007")
        stored = asyncio.run(run(url, "SELECT display_name FROM users"))
        assert stored == ["L" * DISPLAY_NAME_MAX_CHARS]
        command.downgrade(cfg, "0006")
        asyncio.run(run(url, "UPDATE users SET display_name = :n", n=long_name))  # no check now
        command.upgrade(cfg, "head")
    finally:
        if previous is None:
            os.environ.pop("KS_DATABASE_URL", None)
        else:
            os.environ["KS_DATABASE_URL"] = previous
        asyncio.run(run(admin_url, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))

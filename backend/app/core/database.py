"""Async database engine, session management and declarative base.

- Local dev : SQLite (WAL) — zero config, file based.
- Production target: PostgreSQL via DATABASE_URL and Alembic migrations.
- PostgreSQL RLS is not implemented yet; application queries enforce tenant scope.
"""
from __future__ import annotations

from collections.abc import AsyncGenerator
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import StaticPool

from app.core.config import settings


class Base(DeclarativeBase):
    """Shared declarative base for all models."""


def _engine_kwargs() -> dict:
    kwargs: dict = {"echo": False, "future": True}
    if settings.is_sqlite:
        # SQLite file must exist; allow same-connection reuse in tests.
        db_path = settings.database_url.split("///")[-1]
        if db_path and db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        kwargs["connect_args"] = {"check_same_thread": False}
        if ":memory:" in settings.database_url:
            kwargs["poolclass"] = StaticPool
    return kwargs


engine = create_async_engine(settings.database_url, **_engine_kwargs())
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with SessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def init_db() -> None:
    """Create tables in dev; production must already be at the Alembic head."""
    # Import all models so metadata is populated.
    from app import models  # noqa: F401

    if settings.is_prod:
        from alembic.config import Config
        from alembic.script import ScriptDirectory

        alembic_ini = Path(__file__).resolve().parents[2] / "alembic.ini"
        migration_config = Config(str(alembic_ini))
        expected_head = ScriptDirectory.from_config(migration_config).get_current_head()
        try:
            async with engine.connect() as conn:
                current = await conn.scalar(text(
                    "SELECT version_num FROM alembic_version LIMIT 1"
                ))
        except Exception as exc:
            raise RuntimeError(
                "Database migrations are not installed. Run `alembic upgrade head` "
                "from the backend directory before starting in production."
            ) from exc
        if not expected_head or current != expected_head:
            raise RuntimeError(
                f"Database migration revision is {current!r}; expected {expected_head!r}. "
                "Run `alembic upgrade head` before starting in production."
            )
        return

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def close_db() -> None:
    await engine.dispose()

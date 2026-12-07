"""Async database engine, session management and declarative base.

- Local dev : SQLite (WAL) — zero config, file based.
- Production: PostgreSQL via DATABASE_URL (Alembic migrations + RLS).
"""
from __future__ import annotations

from collections.abc import AsyncGenerator
from pathlib import Path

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
    """Create tables (dev convenience). Production uses Alembic."""
    # Import all models so metadata is populated.
    from app import models  # noqa: F401

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        if not settings.is_sqlite:
            # Enable UUID generation niceties / RLS for PostgreSQL.
            from sqlalchemy import text

            await conn.execute(text("SET app.org_id = '0'"))  # session var sanity


async def close_db() -> None:
    await engine.dispose()

"""Async database engine, session management and declarative base.

- Local dev : SQLite (WAL) — zero config, file based.
- Production target: PostgreSQL via DATABASE_URL and Alembic migrations.
- PostgreSQL RLS is not implemented yet; application queries enforce tenant scope.
"""
from __future__ import annotations

from collections.abc import AsyncGenerator
from pathlib import Path

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool, StaticPool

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
    if settings.app_env == "test":
        # Fresh connection per checkout — pytest har test ko naya event
        # loop deta hai; pooled connection ka asyncio.Lock (execute mutex)
        # pehle loop par bind ho kar baad me "bound to a different event
        # loop" deta hai. (Prod single loop = ye state kabhi banti hi nahi.)
        kwargs["poolclass"] = NullPool
    return kwargs


engine = create_async_engine(settings.database_url, **_engine_kwargs())
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


if settings.is_sqlite and ":memory:" not in settings.database_url:
    @event.listens_for(engine.sync_engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _record) -> None:
        """Har nayi connection par WAL + busy_timeout.

        WAL ka farq: readers aur writer ek dusre ko BLOCK nahi karte —
        rollback-journal (delete) mode mein ek writer saari doosri
        connections ko rok deta tha, jisse requests hang ho kar reh jaati
        thein (E2E mein "Loading…" hamesha ke liye). WAL file par persist
        hota hai; yeh sirf nayi/fresh DBs ke liye guard hai.
        """
        cur = dbapi_conn.cursor()
        try:
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=5000")
        finally:
            cur.close()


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
        await conn.run_sync(_patch_missing_columns)


def _patch_missing_columns(sync_conn) -> None:
    """Dev SQLite: `create_all` naye columns ADD nahi karta — yahan patch hota hai.

    Production yahan se pehle hi Alembic head check kar ke return kar chuka
    hota hai, isliye ye sirf dev/test DB par chalta hai. Har missing column
    ek `ALTER TABLE ... ADD COLUMN` hai — idempotent (maujood chhod deta hai).
    """
    import logging

    from sqlalchemy import inspect

    logger = logging.getLogger(__name__)
    inspector = inspect(sync_conn)
    have_tables = set(inspector.get_table_names())

    for table in Base.metadata.sorted_tables:
        if table.name not in have_tables:
            continue
        have_cols = {c["name"] for c in inspector.get_columns(table.name)}
        for col in table.columns:
            if col.name in have_cols:
                continue
            col_type = col.type.compile(dialect=sync_conn.dialect)
            ddl = f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {col_type}'
            try:
                if not col.nullable and col.server_default is None:
                    # NOT NULL without server default — SQLite purani rows par
                    # fail karega. Python-side default wale columns theek hain
                    # (ORM har naye row me value deta hai); warna chhod do.
                    arg = getattr(col.default, "arg", None)
                    if isinstance(arg, (str, int, float, bool)):
                        lit = f"'{arg}'" if isinstance(arg, str) else str(arg)
                        ddl += f" DEFAULT {lit}"
                    else:
                        logger.warning(
                            "skipping NOT NULL column %s.%s (no default)",
                            table.name, col.name,
                        )
                        continue
                sync_conn.exec_driver_sql(ddl)
                logger.info("schema patch: added %s.%s", table.name, col.name)
            except Exception as exc:  # noqa: BLE001 — ek column ka fail startup na roke
                logger.warning("schema patch failed for %s.%s: %s",
                               table.name, col.name, exc)


async def close_db() -> None:
    await engine.dispose()

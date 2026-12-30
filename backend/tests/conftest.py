"""Pytest configuration — isolated in-memory DB, fresh app client per test."""
from __future__ import annotations

import os
import uuid

# MUST be set before app imports (settings are cached at import time)
# File-based DB (not :memory:) + NullPool in _engine_kwargs(): har test ka
# event loop naya hota hai aur StaticPool ka ek hi connection apna
# asyncio.Lock pehle wale loop par bind kar deta hai — contention par
# "bound to a different event loop" (taskgraph background-persist vs
# request ne ye pakda tha). NullPool = har checkout fresh connection =
# koi cross-loop lock nahi. Prod (single loop) ye kabhi face nahi karta.
import pathlib as _pathlib
import tempfile as _tempfile

_test_db = _pathlib.Path(_tempfile.gettempdir()) / "jarvis_pytest.db"
_test_db.unlink(missing_ok=True)  # har run me fresh schema
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_test_db.as_posix()}"
os.environ["APP_ENV"] = "test"
os.environ["SECRET_KEY"] = "test-secret-key-for-unit-tests-only"
os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-for-unit-tests-only"
os.environ["DEFAULT_AI_PROVIDER"] = "offline"
os.environ["COMPUTER_USE_ENABLED"] = "false"
# Cloud AI keys must never leak into tests — a real Gemini key in
# backend/.env would otherwise be picked up by pydantic-settings and a
# failing provider test could hit the real network.
os.environ["GEMINI_API_KEY"] = ""
os.environ["ANTHROPIC_API_KEY"] = ""
# Rate limits are tested explicitly with monkeypatched low values; keep the
# shared in-memory buckets quiet for the rest of the suite.
os.environ["RATE_LIMIT_PER_MINUTE"] = "1000000"
os.environ["AUTH_RATE_LIMIT_PER_MINUTE"] = "1000000"

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import init_db
from app.core.seed import ensure_seed_data
from app.main import app


@pytest.fixture(scope="session")
async def _ready():
    await init_db()
    await ensure_seed_data()


@pytest.fixture
async def client(_ready):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


@pytest.fixture
async def owner(client):
    """Registered owner + their tokens/org."""
    suffix = uuid.uuid4().hex[:10]
    resp = await client.post("/api/v1/auth/register", json={
        "organization_name": f"TestCo {suffix}",
        "email": f"owner-{suffix}@example.com",
        "password": "Str0ng!Passw0rd",
        "full_name": "Test Owner",
        "locale": "en",
    })
    assert resp.status_code == 201, resp.text
    data = resp.json()
    return {
        "tokens": data,
        "headers": {"Authorization": f"Bearer {data['access_token']}"},
        "email": f"owner-{suffix}@example.com",
        "org_name": f"TestCo {suffix}",
        "suffix": suffix,
    }


async def auth_headers_for(client, *, org_name: str, email: str,
                           password: str = "Str0ng!Passw0rd",
                           role_placeholder: str | None = None) -> dict:
    resp = await client.post("/api/v1/auth/register", json={
        "organization_name": org_name,
        "email": email,
        "password": password,
        "full_name": "Member User",
    })
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}

"""Health & meta endpoints."""
from __future__ import annotations


async def test_health(client):
    r = await client.get("/api/v1/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] in ("ok", "degraded")
    assert data["database"]["ok"] is True
    assert data["ai"]["provider"] == "offline"


async def test_root(client):
    r = await client.get("/")
    assert r.status_code == 200
    assert r.json()["api"] == "v1"


async def test_system_info(client):
    r = await client.get("/api/v1/system-info")
    assert r.status_code == 200
    data = r.json()
    assert "os" in data and "python" in data
    assert isinstance(data["recommended_models"], list)

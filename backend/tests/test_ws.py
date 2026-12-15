"""WebSocket live status — hub isolation, auth, protocol (spec §17).

No test here depends on a real browser socket for the push path: the hub
is exercised with fake sockets (same event loop), and the endpoint is
exercised with Starlette's TestClient for the auth/hello/pong protocol.
"""
from __future__ import annotations

import json

from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.ws import LiveHub, hub, ws_broadcast
from app.main import app


class FakeWS:
    """Minimal socket stand-in — records frames, can be set to 'dead'."""

    def __init__(self, dead: bool = False) -> None:
        self.sent: list[str] = []
        self.dead = dead

    async def send_text(self, text: str) -> None:
        if self.dead:
            raise RuntimeError("connection lost")
        self.sent.append(text)


# ------------------------------------------------------------------- hub
async def test_hub_broadcast_is_org_scoped():
    h = LiveHub()
    a1, a2, b1 = FakeWS(), FakeWS(), FakeWS()
    h.connect("org-a", a1)
    h.connect("org-a", a2)
    h.connect("org-b", b1)

    n = await h.broadcast("org-a", "notification", {"title": "hi"})
    assert n == 2
    assert json.loads(a1.sent[0]) == {"type": "notification", "title": "hi"}
    assert json.loads(a2.sent[0])["type"] == "notification"
    assert b1.sent == []                      # cross-org isolation

    # nobody listening -> 0, no error
    assert await h.broadcast("org-c", "x") == 0


async def test_hub_drops_dead_sockets():
    h = LiveHub()
    alive, dead = FakeWS(), FakeWS(dead=True)
    h.connect("org", alive)
    h.connect("org", dead)

    n = await h.broadcast("org", "ping")
    assert n == 1                             # only the alive one got it
    assert h.count("org") == 1                # dead dropped automatically
    assert alive.sent and not dead.sent


async def test_hub_disconnect_cleanup():
    h = LiveHub()
    ws = FakeWS()
    h.connect("org", ws)
    h.disconnect("org", ws)
    assert h.count() == 0                     # empty org set removed
    h.disconnect("org", ws)                   # idempotent, no error


async def test_ws_broadcast_never_raises(monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("hub broken")

    monkeypatch.setattr(hub, "broadcast", boom)
    assert await ws_broadcast("org", "notification") == 0


# ------------------------------------------------------- notify -> push
async def _me(owner):
    """GET /auth/me through a throwaway ASGI client (fixture has no client
    handle of its own)."""
    import httpx

    from app.main import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport,
                                 base_url="http://testserver") as c:
        return await c.get("/api/v1/auth/me", headers=owner["headers"])


async def test_notify_pushes_over_websocket(owner):
    """Every notify() also goes live to that org's sockets (spec §17)."""
    org_id = (await _me(owner)).json()["organization"]["id"]

    spy = FakeWS()
    hub.connect(org_id, spy)
    try:
        from app.core.database import SessionLocal
        from app.modules.notifications import notify

        async with SessionLocal() as db:
            row = await notify(db, organization_id=org_id,
                               title="LIVE TEST", kind="info")
            assert row is not None
            await db.rollback()

        assert spy.sent, "notify() should have pushed over WS"
        ev = json.loads(spy.sent[0])
        assert ev["type"] == "notification"
        assert ev["title"] == "LIVE TEST"
        assert ev["id"] == row.id
    finally:
        hub.disconnect(org_id, spy)


# ------------------------------------------------------------- endpoint
async def test_ws_rejects_missing_token():
    client = TestClient(app)
    try:
        with client.websocket_connect("/api/v1/ws") as ws:
            ws.receive()
    except WebSocketDisconnect as exc:
        assert exc.code == 4401
    else:
        raise AssertionError("no-token connection must be closed")


async def test_ws_rejects_garbage_token():
    client = TestClient(app)
    try:
        with client.websocket_connect("/api/v1/ws?token=not-a-jwt") as ws:
            ws.receive()
    except WebSocketDisconnect as exc:
        assert exc.code == 4401
    else:
        raise AssertionError("garbage token must be closed")


async def test_ws_hello_and_pong_with_valid_token(owner):
    token = owner["tokens"]["access_token"]
    client = TestClient(app)
    with client.websocket_connect(f"/api/v1/ws?token={token}") as ws:
        hello = json.loads(ws.receive_text())
        assert hello["type"] == "hello"
        assert hello["org"]
        ws.send_text("ping")
        assert json.loads(ws.receive_text()) == {"type": "pong"}


async def test_ws_org_for_token_pure(owner):
    from app.api.v1.ws import ws_org_for_token

    assert await ws_org_for_token("") is None
    assert await ws_org_for_token("garbage") is None
    org = await ws_org_for_token(owner["tokens"]["access_token"])
    assert org, "valid access token must resolve an org"

    me = await _me(owner)
    assert org == me.json()["organization"]["id"]

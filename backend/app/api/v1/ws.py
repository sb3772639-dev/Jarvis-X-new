"""Live status WebSocket — spec §17 (real-time pushes, no polling).

Auth: browser WebSockets cannot send headers, so the access token rides
in `?token=`. Wrong/missing token -> honest close 4401 (never accepted).

Protocol (server -> client):
  {"type":"hello", "server_time": ...}            after accept
  {"type":"pong"}                                 in reply to "ping"
  {"type":"notification", id,title,kind,link}     pushed via notify()
  (any other event the hub broadcasts)

Client -> server: "ping" (keepalive) — anything else is ignored.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.security import decode_token
from app.core.ws import hub

logger = logging.getLogger(__name__)

router = APIRouter(tags=["live"])

CLOSE_UNAUTHORIZED = 4401


async def ws_org_for_token(token: str) -> str | None:
    """Access token -> org id, or None (pure, testable, no side effects)."""
    if not token:
        return None
    try:
        payload = decode_token(token, "access")
    except Exception:  # noqa: BLE001 — expired/garbage = no access
        return None
    org_id = payload.get("org")
    return org_id or None


@router.websocket("/ws")
async def live_status(ws: WebSocket) -> None:
    token = ws.query_params.get("token", "")
    org_id = await ws_org_for_token(token)
    if not org_id:
        await ws.close(code=CLOSE_UNAUTHORIZED)
        return

    await ws.accept()
    hub.connect(org_id, ws)
    logger.info("ws: org=%s connected (%d live)", org_id,
                hub.count(org_id))
    try:
        await ws.send_text(json.dumps({
            "type": "hello",
            "server_time": datetime.now(timezone.utc).isoformat(),
            "org": org_id,
        }))
        while True:
            raw = await ws.receive_text()
            if raw == "ping":
                await ws.send_text(json.dumps({"type": "pong"}))
            # other client messages are intentionally ignored
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001 — transport died (reset etc.)
        logger.debug("ws: org=%s connection error", org_id, exc_info=True)
    finally:
        hub.disconnect(org_id, ws)
        logger.info("ws: org=%s disconnected (%d live)", org_id,
                    hub.count(org_id))

"""WebSocket live-status hub (spec §17).

One process-wide hub: every connected frontend socket is registered under
its organization; `ws_broadcast(org, event, **data)` pushes JSON to that
org's sockets only (cross-org isolation). Dead sockets are dropped after
a failed send — a slow client never breaks the broadcaster.

This module is deliberately storage-free (no DB, no auth): the WS endpoint
does auth before registering; notify() hooks here as a fire-and-forget
push so a notification ALSO appears live, not just on next poll.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class LiveHub:
    """Org-keyed set of live WebSocket connections."""

    def __init__(self) -> None:
        self._orgs: dict[str, set[WebSocket]] = {}

    def connect(self, org_id: str, ws: WebSocket) -> None:
        self._orgs.setdefault(org_id, set()).add(ws)

    def disconnect(self, org_id: str, ws: WebSocket) -> None:
        conns = self._orgs.get(org_id)
        if conns is None:
            return
        conns.discard(ws)
        if not conns:
            self._orgs.pop(org_id, None)

    async def broadcast(self, org_id: str, event: str,
                        data: dict[str, Any] | None = None) -> int:
        """Push {"type": event, **data} to every socket of this org.

        Returns how many sockets received it (0 = nobody listening —
        caller's data is still persisted, this is only the live push).
        """
        conns = list(self._orgs.get(org_id, ()))
        if not conns:
            return 0
        msg = json.dumps({"type": event, **(data or {})}, default=str)
        delivered = 0
        dead: list[WebSocket] = []
        for ws in conns:
            try:
                await ws.send_text(msg)
                delivered += 1
            except Exception:  # noqa: BLE001 — closed/broken socket
                dead.append(ws)
        for ws in dead:
            self.disconnect(org_id, ws)
        if dead:
            logger.debug("ws: dropped %d dead socket(s)", len(dead))
        return delivered

    def count(self, org_id: str | None = None) -> int:
        if org_id is None:
            return sum(len(v) for v in self._orgs.values())
        return len(self._orgs.get(org_id, ()))


hub = LiveHub()


async def ws_broadcast(org_id: str, event: str, **data: Any) -> int:
    """Never-raising broadcast helper (hooks call this fire-and-forget)."""
    try:
        return await hub.broadcast(org_id, event, data)
    except Exception:  # noqa: BLE001 — live push must never break actions
        logger.exception("ws broadcast failed (%s)", event)
        return 0

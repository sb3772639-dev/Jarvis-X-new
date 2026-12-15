"""WhatsApp messaging — official Meta WhatsApp Business Cloud API.

Config (backend/.env, never exposed to the frontend):
  WHATSAPP_ACCESS_TOKEN     Meta app permanent/system-user token
  WHATSAPP_PHONE_NUMBER_ID  WhatsApp > API setup -> phone number id
  WHATSAPP_API_VERSION      optional, default v21.0

Missing config -> status=not_configured with the exact hint. We NEVER
claim a message was sent when the API was not called or returned an
error — delivery status is always the truth.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_TIMEOUT = 20


def _cfg() -> tuple[str, str, str]:
    from app.core.config import settings

    token = (getattr(settings, "whatsapp_access_token", "") or "").strip()
    phone_id = (getattr(settings, "whatsapp_phone_number_id", "") or "").strip()
    version = (getattr(settings, "whatsapp_api_version", "") or "v21.0").strip()
    return token, phone_id, version


def status() -> dict[str, Any]:
    token, phone_id, version = _cfg()
    configured = bool(token and phone_id)
    return {
        "configured": configured,
        "status": "configured" if configured else "not_configured",
        "provider": "meta_whatsapp_cloud_api",
        "phone_number_id": phone_id or None,
        "api_version": version,
        "hint": ("" if configured else
                 "Set WHATSAPP_ACCESS_TOKEN + WHATSAPP_PHONE_NUMBER_ID in "
                 "backend/.env (Meta developer app -> WhatsApp -> API "
                 "setup -> Permanent token + phone number id), then "
                 "restart. Until then WhatsApp sends honestly report "
                 "not_configured — nothing is faked."),
    }


def normalize_phone(raw: str) -> str:
    """E.164 digits only — spaces/dashes/brackets stripped, '+' dropped."""
    digits = "".join(ch for ch in (raw or "") if ch.isdigit())
    return digits


async def send_message(to: str, text: str) -> dict[str, Any]:
    """Send one WhatsApp text message. Returns honest delivery status:
    sent (with message id) | not_configured | failed (with error)."""
    st = status()
    if not st["configured"]:
        return {"status": "not_configured", **st}

    phone = normalize_phone(to)
    if len(phone) < 8:
        return {
            "status": "failed",
            "error": (f"Recipient '{to}' is not a usable phone number — "
                      "WhatsApp needs the full number with country code "
                      "(e.g. +923001234567)."),
        }
    token, phone_id, version = _cfg()
    url = f"https://graph.facebook.com/{version}/{phone_id}/messages"
    body = {
        "messaging_product": "whatsapp",
        "to": phone,
        "type": "text",
        "text": {"body": text[:4096]},
    }
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            r = await client.post(
                url, json=body,
                headers={"Authorization": f"Bearer {token}",
                         "Content-Type": "application/json"},
            )
    except httpx.HTTPError as exc:
        logger.warning("whatsapp send failed: %s", exc)
        return {"status": "failed", "error": f"network error: {exc}"}

    if r.status_code >= 400:
        # Meta's error payload — surface it, never pretend success.
        try:
            detail = r.json().get("error", {}).get("message", r.text[:300])
        except Exception:  # noqa: BLE001 — non-JSON error body
            detail = r.text[:300]
        logger.warning("whatsapp API %s: %s", r.status_code, detail)
        return {"status": "failed",
                "error": f"API {r.status_code}: {detail}"}

    try:
        message_id = r.json().get("messages", [{}])[0].get("id")
    except Exception:  # noqa: BLE001 — unexpected success body
        message_id = None
    return {"status": "sent", "to": phone, "message_id": message_id,
            "provider": st["provider"]}

"""WhatsApp — honest Cloud API status, approval gate, routing, voice replies.

Nothing here hits the network: sends are either blocked by missing keys
or go through the approval hook with a monkeypatched transport.
"""
from __future__ import annotations

import uuid

from app.core.config import settings
from app.modules.agents.orchestrator import (
    SPECIALISTS,
    ToolContext,
    _voice_instant_reply,
    heuristic_tool,
    t_whatsapp_send,
)
from app.modules.whatsapp import normalize_phone, send_message, status


# --------------------------------------------------------------- status

def test_status_not_configured_honest():
    st = status()
    assert st["configured"] is False          # test env has no keys
    assert st["status"] == "not_configured"
    assert "WHATSAPP_ACCESS_TOKEN" in st["hint"]
    assert "WHATSAPP_PHONE_NUMBER_ID" in st["hint"]
    assert st["provider"] == "meta_whatsapp_cloud_api"


async def test_send_without_keys_never_fakes(monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_access_token", "")
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "")
    out = await send_message("+923001234567", "hello")
    assert out["status"] == "not_configured"
    assert "message_id" not in out            # never a fake delivery id


def test_normalize_phone():
    assert normalize_phone("+92 (300) 123-4567") == "923001234567"
    assert normalize_phone("0300 1234567") == "03001234567"


# ------------------------------------------------------------- routing

def test_heuristic_whatsapp_message_with_name():
    h = heuristic_tool("whatsapp pe Ali ko message karo kya haal hai",
                       SPECIALISTS["crm"])
    assert h is not None
    name, args = h
    assert name == "whatsapp_send"
    assert args["to"] == "Ali"                       # command words stripped
    assert args["message"] == "kya haal hai"         # scaffold stripped


def test_heuristic_whatsapp_message_with_phone():
    goal = "whatsapp pe +92 300 1234567 ko meeting ka message bhejo"
    h = heuristic_tool(goal, SPECIALISTS["crm"])
    assert h is not None
    name, args = h
    assert name == "whatsapp_send"
    assert "+92 300 1234567" in args["to"]
    assert args["message"]                          # never empty


def test_heuristic_plain_whatsapp_open_is_not_routed():
    # "WhatsApp on karo" is handled by the desktop voice layer (opens the
    # app) — the message tool must NOT fire without message intent.
    assert heuristic_tool("whatsapp on karo", SPECIALISTS["crm"]) is None


# ----------------------------------------------------------------- tool

async def test_tool_without_keys_is_honest_not_configured():
    ctx = ToolContext(db=None, org_id="o", user_id="u", role="owner")
    out = await t_whatsapp_send(ctx, to="+923001234567", message="hello")
    assert out["status"] == "not_configured"
    assert "WHATSAPP_ACCESS_TOKEN" in out["hint"]
    assert "NOT sent" in out["message"]


async def test_tool_with_keys_creates_approval_and_sends_on_approve(
        client, owner, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_access_token", "test-token")
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "111222333")

    me = (await client.get("/api/v1/auth/me",
                           headers=owner["headers"])).json()
    org_id, user_id = me["organization"]["id"], me["user"]["id"]

    from app.core.database import SessionLocal

    async with SessionLocal() as db:
        ctx = ToolContext(db=db, org_id=org_id, user_id=user_id,
                          role="owner")
        out = await t_whatsapp_send(ctx, to="+923001234567",
                                    message="hello from test")
        assert out["status"] == "approval_required"
        approval_id = out["approval_id"]
        await db.commit()          # tool only flushes; persist for the API

    # Nothing was sent yet — decide endpoint runs the hook on approval.
    async def fake_send(to, text):
        return {"status": "sent", "to": normalize_phone(to),
                "message_id": "wamid.TEST123"}

    monkeypatch.setattr("app.modules.whatsapp.send_message", fake_send)
    r = await client.post(
        f"/api/v1/agents/approvals/{approval_id}/decide",
        json={"decision": "approved"}, headers=owner["headers"])
    assert r.status_code == 200, r.text
    executed = r.json().get("executed") or ""
    assert "whatsapp_sent" in executed
    assert "wamid.TEST123" in executed


async def test_approval_honest_when_keys_vanish_before_approve(
        client, owner, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_access_token", "test-token")
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "111222333")

    me = (await client.get("/api/v1/auth/me",
                           headers=owner["headers"])).json()
    org_id, user_id = me["organization"]["id"], me["user"]["id"]

    from app.core.database import SessionLocal

    async with SessionLocal() as db:
        ctx = ToolContext(db=db, org_id=org_id, user_id=user_id,
                          role="owner")
        out = await t_whatsapp_send(ctx, to="+923001234567",
                                    message="will fail honestly")
        approval_id = out["approval_id"]
        await db.commit()

    monkeypatch.setattr(settings, "whatsapp_access_token", "")  # keys gone
    r = await client.post(
        f"/api/v1/agents/approvals/{approval_id}/decide",
        json={"decision": "approved"}, headers=owner["headers"])
    assert r.status_code == 200, r.text
    executed = r.json().get("executed") or ""
    assert "whatsapp_not_configured" in executed   # honest, not "sent"


async def test_tool_resolves_crm_contact_phone(client, owner, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_access_token", "test-token")
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "111222333")

    me = (await client.get("/api/v1/auth/me",
                           headers=owner["headers"])).json()
    org_id, user_id = me["organization"]["id"], me["user"]["id"]

    from app.core.database import SessionLocal
    from app.models.crm import Lead

    async with SessionLocal() as db:
        db.add(Lead(id=str(uuid.uuid4()), organization_id=org_id,
                    name="Ali Hassan", company="Acme",
                    phone="+923009998877", status="new"))
        await db.commit()

        ctx = ToolContext(db=db, org_id=org_id, user_id=user_id,
                          role="owner")
        out = await t_whatsapp_send(ctx, to="Ali", message="hi Ali")
        assert out["status"] == "approval_required"
        # payload carries the real number, not the name
        import json as _json
        from app.models.work import Approval

        row = await db.get(Approval, out["approval_id"])
        payload = _json.loads(row.payload)
        assert payload["to"] == "+923009998877"
        await db.commit()


async def test_tool_unknown_contact_never_invents_number(client, owner,
                                                        monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_access_token", "test-token")
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "111222333")

    me = (await client.get("/api/v1/auth/me",
                           headers=owner["headers"])).json()
    org_id, user_id = me["organization"]["id"], me["user"]["id"]

    from app.core.database import SessionLocal

    async with SessionLocal() as db:
        ctx = ToolContext(db=db, org_id=org_id, user_id=user_id,
                          role="owner")
        out = await t_whatsapp_send(ctx, to="Koi Bhi Naam",
                                    message="hello?")
        assert out["status"] == "need_phone"
        assert "NOT sent" in out["message"]
        assert "+923001234567" in out["hint"]       # example format given


# -------------------------------------------------------- voice replies

def test_instant_reply_not_configured_en_and_roman():
    steps = [{"tool": "whatsapp_send", "status": "ok",
              "result": {"status": "not_configured"}}]
    en = _voice_instant_reply(steps, "en")
    ur = _voice_instant_reply(steps, "roman_ur")
    assert en and "NOT sent" in en
    assert "WHATSAPP_ACCESS_TOKEN" in en
    assert ur and "nahi gaya" in ur
    assert "WHATSAPP_ACCESS_TOKEN" in ur


def test_instant_reply_need_phone():
    steps = [{"tool": "whatsapp_send", "status": "ok",
              "result": {"status": "need_phone"}}]
    en = _voice_instant_reply(steps, "en")
    ur = _voice_instant_reply(steps, "roman_ur")
    assert en and "phone number" in en
    assert ur and "phone number" in ur


def test_instant_reply_approval_never_claims_sent():
    steps = [{"tool": "whatsapp_send", "status": "approval_required",
              "result": {"status": "approval_required"}}]
    en = _voice_instant_reply(steps, "en")
    ur = _voice_instant_reply(steps, "roman_ur")
    assert en and "nothing has been sent" in en     # never claims a send
    assert ur and "kuch bhi nahi bheja" in ur


# ----------------------------------------------------------- specialists

def test_specialists_cover_whatsapp_outreach_video():
    assert "whatsapp_send" in SPECIALISTS["crm"].tools
    assert "whatsapp" in SPECIALISTS["crm"].triggers
    assert "outreach" in SPECIALISTS
    assert "find_clients" in SPECIALISTS["outreach"].tools
    assert "video" in SPECIALISTS

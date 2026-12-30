"""Authentication, MFA and session lifecycle."""
from __future__ import annotations

import uuid


async def test_register_and_me(client, owner):
    r = await client.get("/api/v1/auth/me", headers=owner["headers"])
    assert r.status_code == 200
    me = r.json()
    assert me["role"] == "owner"
    assert me["user"]["email"] == owner["email"]
    assert me["organization"]["name"] == owner["org_name"]
    assert "ai.chat" in me["permissions"]
    assert "billing.manage" in me["permissions"]


async def test_register_duplicate_email(client, owner):
    r = await client.post("/api/v1/auth/register", json={
        "organization_name": "Dup Co",
        "email": owner["email"],
        "password": "Str0ng!Passw0rd",
        "full_name": "Dup",
    })
    assert r.status_code == 409


async def test_weak_password_rejected(client):
    r = await client.post("/api/v1/auth/register", json={
        "organization_name": "Weak Co",
        "email": f"w-{uuid.uuid4().hex[:8]}@example.com",
        "password": "short",
        "full_name": "Weak",
    })
    assert r.status_code == 422


async def test_login_wrong_password(client, owner):
    r = await client.post("/api/v1/auth/login", json={
        "email": owner["email"], "password": "WrongPassw0rd!",
    })
    assert r.status_code == 401


async def test_login_and_refresh(client, owner):
    r = await client.post("/api/v1/auth/login", json={
        "email": owner["email"], "password": "Str0ng!Passw0rd",
    })
    assert r.status_code == 200
    data = r.json()
    assert data["mfa_required"] is False
    assert data["access_token"]

    rr = await client.post("/api/v1/auth/refresh", json={
        "refresh_token": data["refresh_token"],
    })
    assert rr.status_code == 200
    assert rr.json()["access_token"]


async def test_logout_revokes_session(client, owner):
    r = await client.post("/api/v1/auth/logout", headers=owner["headers"])
    assert r.status_code == 200
    # token should no longer work
    r2 = await client.get("/api/v1/auth/me", headers=owner["headers"])
    assert r2.status_code == 401


async def test_mfa_full_cycle(client, owner):
    # setup
    r = await client.post("/api/v1/auth/mfa/setup", headers=owner["headers"])
    assert r.status_code == 200
    secret = r.json()["secret"]
    assert secret

    # wrong code cannot enable
    r = await client.post("/api/v1/auth/mfa/enable",
                          json={"code": "000000"}, headers=owner["headers"])
    assert r.status_code == 401

    # correct TOTP enables
    import pyotp

    code = pyotp.TOTP(secret).now()
    r = await client.post("/api/v1/auth/mfa/enable",
                          json={"code": code}, headers=owner["headers"])
    assert r.status_code == 200
    assert r.json()["mfa_required"] if False else r.json()["mfa_enabled"] is True

    # login now requires MFA
    r = await client.post("/api/v1/auth/login", json={
        "email": owner["email"], "password": "Str0ng!Passw0rd",
    })
    assert r.status_code == 200
    assert r.json()["mfa_required"] is True
    temp = r.json()["temp_token"]

    # verify with fresh code
    code2 = pyotp.TOTP(secret).now()
    r = await client.post("/api/v1/auth/mfa/verify",
                          json={"temp_token": temp, "code": code2})
    assert r.status_code == 200
    assert r.json()["access_token"]

    # cleanup: disable MFA for other tests
    code3 = pyotp.TOTP(secret).now()
    await client.post("/api/v1/auth/mfa/disable",
                      json={"code": code3}, headers=owner["headers"])


# ------------------------------------------------------- invite accept (UI flow)
async def test_invite_info_returns_invite_details(client, owner):
    """GET /auth/invite-info - /invite page early validation (public)."""
    r = await client.post("/api/v1/orgs/members/invite", json={
        "email": "invitee-info@example.com", "role": "viewer",
    }, headers=owner["headers"])
    assert r.status_code in (200, 201), r.text
    token = r.json()["invite_token"]

    r = await client.get("/api/v1/auth/invite-info",
                         params={"token": token})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["email"] == "invitee-info@example.com"
    assert body["role"] == "viewer"
    assert body["organization"] == owner["org_name"]


async def test_invite_info_rejects_garbage_token(client):
    r = await client.get("/api/v1/auth/invite-info",
                         params={"token": "not-a-jwt"})
    assert r.status_code == 401, r.text

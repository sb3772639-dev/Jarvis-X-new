"""Folder sharing (File Room ACL) — restricted folders, shares, bypass.

Rules under test:
- zero shares = open folder (classic behaviour, nothing changes)
- first share RESTRICTS: only shared users + admin/owner see the folder,
  its files and its subtree
- "view" = read only; "manage" = rename/move/upload/share
- removing the LAST share re-opens the folder
- agent tools (list_folders / search / read) honour the same ACL
"""
from __future__ import annotations

import io
import uuid


async def _member(client, owner_headers, role: str, tag: str) -> dict:
    """Invite + accept → headers for a member of the owner's org."""
    suffix = uuid.uuid4().hex[:8]
    email = f"{tag}-{suffix}@example.com"
    r = await client.post("/api/v1/orgs/members/invite",
                          json={"email": email, "role": role},
                          headers=owner_headers)
    assert r.status_code in (200, 201), r.text
    r = await client.post("/api/v1/auth/accept-invite", json={
        "invite_token": r.json()["invite_token"],
        "password": "Str0ng!Passw0rd", "full_name": tag,
    })
    assert r.status_code in (200, 201), r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def _mk_folder(client, h, name: str) -> dict:
    r = await client.post("/api/v1/documents/folders",
                          json={"name": name}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


async def _put(client, h, name: str, text: str, folder_id: str | None) -> dict:
    r = await client.post(
        "/api/v1/documents",
        files={"file": (name, io.BytesIO(text.encode()), "text/plain")},
        data=({"folder_id": folder_id} if folder_id else {}), headers=h,
    )
    assert r.status_code == 201, r.text
    return r.json()


async def test_share_view_then_manage_flow(client, owner):
    h = owner["headers"]
    folder = await _mk_folder(client, h, "Payroll")
    doc = await _put(client, h, "salaries.txt",
                     "secret payroll numbers", folder["id"])
    emp = await _member(client, h, "employee", "shareemp")

    # ---- before any share the folder is open (classic behaviour)
    r = await client.get("/api/v1/documents/folders", headers=emp)
    assert any(f["id"] == folder["id"] for f in r.json())

    # ---- owner restricts it with a VIEW share
    r = await client.post(
        f"/api/v1/documents/folders/{folder['id']}/shares",
        json={"user_email": (await client.get(
            "/api/v1/auth/me", headers=emp)).json()["user"]["email"],
            "permission": "view"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    share = r.json()
    assert share["permission"] == "view"

    # ---- employee now sees folder (flagged restricted) + the file
    r = await client.get("/api/v1/documents/folders", headers=emp)
    mine = [f for f in r.json() if f["id"] == folder["id"]]
    assert mine and mine[0]["restricted"] is True

    r = await client.get("/api/v1/documents", headers=emp)
    assert any(d["id"] == doc["id"] for d in r.json())

    r = await client.get(f"/api/v1/documents/{doc['id']}", headers=emp)
    assert r.status_code == 200, r.text

    # ---- view share = read only: writes are 403
    r = await client.patch(f"/api/v1/documents/{doc['id']}",
                           json={"name": "hacked.txt"}, headers=emp)
    assert r.status_code == 403, r.text
    r = await client.post("/api/v1/documents",
                          files={"file": ("x.txt", io.BytesIO(b"x"),
                                          "text/plain")},
                          data={"folder_id": folder["id"]}, headers=emp)
    assert r.status_code == 403, r.text
    r = await client.patch(f"/api/v1/documents/folders/{folder['id']}",
                           json={"name": "Nope"}, headers=emp)
    assert r.status_code == 403, r.text
    # share management needs a manage share too
    r = await client.get(f"/api/v1/documents/folders/{folder['id']}/shares",
                         headers=emp)
    assert r.status_code == 403, r.text

    # ---- owner upgrades the share to MANAGE (re-share = update, 201)
    r = await client.post(
        f"/api/v1/documents/folders/{folder['id']}/shares",
        json={"user_email": (await client.get(
            "/api/v1/auth/me", headers=emp)).json()["user"]["email"],
            "permission": "manage"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    assert r.json()["permission"] == "manage"

    # ---- now the employee CAN write
    r = await client.patch(f"/api/v1/documents/folders/{folder['id']}",
                           json={"name": "Payroll 2026"}, headers=emp)
    assert r.status_code == 200, r.text
    r = await client.patch(f"/api/v1/documents/{doc['id']}",
                           json={"name": "salaries-final.txt"}, headers=emp)
    assert r.status_code == 200, r.text
    r = await client.get(f"/api/v1/documents/folders/{folder['id']}/shares",
                         headers=emp)
    assert r.status_code == 200, r.text
    assert len(r.json()["shares"]) == 1

    # ---- revoke the last share → folder is open again
    r = await client.delete(
        f"/api/v1/documents/folders/{folder['id']}/shares/{share['id']}",
        headers=h,
    )
    assert r.status_code == 200, r.text
    r = await client.get("/api/v1/documents/folders", headers=emp)
    mine = [f for f in r.json() if f["id"] == folder["id"]]
    assert mine and mine[0]["restricted"] is False

    # ---- deleting the folder also cleans its share rows (no orphans)
    folder2 = await _mk_folder(client, h, "TempShelf")
    r = await client.post(
        f"/api/v1/documents/folders/{folder2['id']}/shares",
        json={"user_email": (await client.get(
            "/api/v1/auth/me", headers=emp)).json()["user"]["email"],
            "permission": "view"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    r = await client.delete(f"/api/v1/documents/folders/{folder2['id']}",
                            headers=h)
    assert r.status_code == 200, r.text
    r = await client.get(f"/api/v1/documents/folders/{folder2['id']}/shares",
                         headers=h)
    assert r.status_code == 404  # folder gone → shares gone with it


async def test_restricted_hides_everything(client, owner):
    """Restricted folder: an employee WITHOUT a share sees nothing."""
    h = owner["headers"]
    folder = await _mk_folder(client, h, "BoardOnly")
    doc = await _put(client, h, "strategy.txt", "top secret plan", folder["id"])
    emp = await _member(client, h, "employee", "hideemp")
    # folder becomes restricted by sharing it with SOMEONE ELSE
    buddy = await _member(client, h, "employee", "hidebuddy")
    buddy_email = (await client.get("/api/v1/auth/me",
                                    headers=buddy)).json()["user"]["email"]
    r = await client.post(
        f"/api/v1/documents/folders/{folder['id']}/shares",
        json={"user_email": buddy_email, "permission": "view"}, headers=h)
    assert r.status_code == 201, r.text

    # folder hidden from the tree
    r = await client.get("/api/v1/documents/folders", headers=emp)
    assert not any(f["id"] == folder["id"] for f in r.json())
    # direct folder listing → 403
    r = await client.get("/api/v1/documents",
                         params={"folder_id": folder["id"]}, headers=emp)
    assert r.status_code == 403, r.text
    # global list + content search leak nothing
    r = await client.get("/api/v1/documents", headers=emp)
    assert not any(d["id"] == doc["id"] for d in r.json())
    r = await client.get("/api/v1/documents",
                         params={"q": "top secret"}, headers=emp)
    assert not any(d["id"] == doc["id"] for d in r.json())
    # direct fetch / download → 403
    r = await client.get(f"/api/v1/documents/{doc['id']}", headers=emp)
    assert r.status_code == 403, r.text
    r = await client.get(f"/api/v1/documents/{doc['id']}/download",
                         headers=emp)
    assert r.status_code == 403, r.text
    # subfolders of a restricted folder inherit the hiding
    r = await client.post("/api/v1/documents/folders",
                          json={"name": "sub", "parent_id": folder["id"]},
                          headers=h)
    assert r.status_code == 201, r.text
    child = r.json()
    r = await client.get("/api/v1/documents/folders", headers=emp)
    assert not any(f["id"] == child["id"] for f in r.json())

    # the OWNER (admin role) still sees everything
    r = await client.get("/api/v1/documents/folders", headers=h)
    assert any(f["id"] == folder["id"] for f in r.json())
    r = await client.get("/api/v1/documents",
                         params={"folder_id": folder["id"]}, headers=h)
    assert any(d["id"] == doc["id"] for d in r.json())


async def test_admin_bypass_and_share_validation(client, owner):
    h = owner["headers"]
    folder = await _mk_folder(client, h, "AdminSee")
    doc = await _put(client, h, "admin-file.txt", "admin content", folder["id"])

    admin = await _member(client, h, "admin", "shareadm")

    # share it with an employee first (folder now restricted)
    emp = await _member(client, h, "employee", "shareemp2")
    emp_email = (await client.get("/api/v1/auth/me", headers=emp)).json()["user"]["email"]
    r = await client.post(
        f"/api/v1/documents/folders/{folder['id']}/shares",
        json={"user_email": emp_email, "permission": "view"}, headers=h)
    assert r.status_code == 201, r.text

    # admin/owner bypass: sees folder + file WITHOUT any share row
    r = await client.get("/api/v1/documents/folders", headers=admin)
    assert any(f["id"] == folder["id"] for f in r.json())
    r = await client.get("/api/v1/documents", headers=admin)
    assert any(d["id"] == doc["id"] for d in r.json())
    r = await client.patch(f"/api/v1/documents/folders/{folder['id']}",
                           json={"name": "AdminSee2"}, headers=admin)
    assert r.status_code == 200, r.text

    # validation: non-member email → 422
    r = await client.post(
        f"/api/v1/documents/folders/{folder['id']}/shares",
        json={"user_email": "stranger-not-in-org@example.com"},
        headers=h)
    assert r.status_code == 422, r.text

    # validation: bad permission → 422
    r = await client.post(
        f"/api/v1/documents/folders/{folder['id']}/shares",
        json={"user_email": emp_email, "permission": "sudo"}, headers=h)
    assert r.status_code == 422, r.text

    # validation: unknown share id → 404
    r = await client.delete(
        f"/api/v1/documents/folders/{folder['id']}/shares/nope", headers=h)
    assert r.status_code == 404

    # another org cannot touch or even see this folder's shares
    suffix = uuid.uuid4().hex[:8]
    r = await client.post("/api/v1/auth/register", json={
        "organization_name": f"Rival {suffix}",
        "email": f"rival-{suffix}@example.com",
        "password": "Str0ng!Passw0rd", "full_name": "Rival",
    })
    h2 = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = await client.get(f"/api/v1/documents/folders/{folder['id']}/shares",
                         headers=h2)
    assert r.status_code == 404, r.text
    r = await client.get("/api/v1/documents/folders", headers=h2)
    assert not any(f["id"] == folder["id"] for f in r.json())


async def test_agent_tools_respect_folder_shares(client, owner):
    """Jarvis acts as the asking user: no leaking through agent tools."""
    from app.core.database import SessionLocal
    from app.modules.agents.orchestrator import (
        ToolContext, t_list_folders, t_read_document, t_search_documents,
    )

    h = owner["headers"]
    me = (await client.get("/api/v1/auth/me", headers=h)).json()
    org_id, owner_id = me["organization"]["id"], me["user"]["id"]

    shared = await _mk_folder(client, h, "SharedShelf")
    await _put(client, h, "shared-note.txt", "alpha content", shared["id"])
    hidden = await _mk_folder(client, h, "HiddenShelf")
    await _put(client, h, "hidden-note.txt", "omega content", hidden["id"])

    emp = await _member(client, h, "employee", "agentemp")
    emp_me = (await client.get("/api/v1/auth/me", headers=emp)).json()
    emp_id = emp_me["user"]["id"]
    r = await client.post(
        f"/api/v1/documents/folders/{shared['id']}/shares",
        json={"user_email": emp_me["user"]["email"], "permission": "view"},
        headers=h)
    assert r.status_code == 201, r.text

    # restrict the other folder too — shared with a DIFFERENT member, so
    # emp's agent must not see it (zero shares would mean open folder)
    buddy = await _member(client, h, "employee", "agentbuddy")
    buddy_email = (await client.get("/api/v1/auth/me",
                                    headers=buddy)).json()["user"]["email"]
    r = await client.post(
        f"/api/v1/documents/folders/{hidden['id']}/shares",
        json={"user_email": buddy_email, "permission": "view"}, headers=h)
    assert r.status_code == 201, r.text

    async with SessionLocal() as db:
        emp_ctx = ToolContext(db=db, org_id=org_id, user_id=emp_id,
                              role="employee")
        own_ctx = ToolContext(db=db, org_id=org_id, user_id=owner_id,
                              role="owner")

        # employee agent: sees the shared folder, NOT the hidden one
        folders = await t_list_folders(emp_ctx)
        paths = [f["path"] for f in folders]
        assert "SharedShelf" in paths
        assert "HiddenShelf" not in paths

        hits = await t_search_documents(emp_ctx, "note.txt")
        names = [x["name"] for x in hits]
        assert "shared-note.txt" in names
        assert "hidden-note.txt" not in names

        out = await t_read_document(emp_ctx, name="hidden-note")
        assert out["found"] is False
        out = await t_read_document(emp_ctx, name="shared-note")
        assert out["found"] is True

        # owner agent still sees both
        folders = await t_list_folders(own_ctx)
        paths = [f["path"] for f in folders]
        assert "SharedShelf" in paths and "HiddenShelf" in paths

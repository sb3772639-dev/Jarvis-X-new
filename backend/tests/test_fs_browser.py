"""Host file browser — browse this machine's disk + ingest (no native dialog).

The embedded webview blocks the native "Choose File" dialog, so the UI
offers a server-side browser: GET /documents/fs/list navigates folders,
POST /documents/fs/ingest copies the picked file through the normal
scan/store pipeline.
"""
from __future__ import annotations

import pathlib
import tempfile


def _tmp_file(name: str, text: str) -> pathlib.Path:
    d = pathlib.Path(tempfile.mkdtemp(prefix="jarvis_fs_"))
    f = d / name
    f.write_text(text, encoding="utf-8")
    return f


async def test_fs_list_navigates_and_ingests(client, owner):
    h = owner["headers"]
    f = _tmp_file("host-note.txt", "picked straight from the host disk")

    # home screen: drives + quick-access, no path required
    r = await client.get("/api/v1/documents/fs/list", headers=h)
    assert r.status_code == 200, r.text
    home = r.json()
    assert home["path"] is None
    assert any(e["is_dir"] for e in home["entries"])

    # list the folder containing our file
    r = await client.get("/api/v1/documents/fs/list",
                         params={"path": str(f.parent)}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["path"] == str(f.parent)
    by_name = {e["name"]: e for e in body["entries"]}
    assert "host-note.txt" in by_name
    assert by_name["host-note.txt"]["is_dir"] is False
    assert by_name["host-note.txt"]["size"] > 0
    # dirs sort before files
    dirs = [e for e in body["entries"] if e["is_dir"]]
    files = [e for e in body["entries"] if not e["is_dir"]]
    assert body["entries"] == dirs + files

    # parent pointer works (up-navigation)
    r = await client.get("/api/v1/documents/fs/list",
                         params={"path": str(f.parent.parent)},
                         headers=h)
    assert r.status_code == 200
    assert any(e["path"] == str(f.parent) for e in r.json()["entries"])

    # honest 404 for a folder that doesn't exist
    r = await client.get("/api/v1/documents/fs/list",
                         params={"path": "/no/such/folder-xyz"},
                         headers=h)
    assert r.status_code == 404

    # ingest: same pipeline → scanned, stored, content-searchable
    r = await client.post("/api/v1/documents/fs/ingest",
                          json={"path": str(f)}, headers=h)
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["name"] == "host-note.txt"
    assert doc["scan_status"] == "clean"
    assert doc["has_text"] is True

    r = await client.get("/api/v1/documents",
                         params={"q": "straight from the host"}, headers=h)
    assert any(d["id"] == doc["id"] for d in r.json()), "ingested file not searchable"


async def test_fs_guards(client, owner):
    h = owner["headers"]
    f = _tmp_file("ok.txt", "hello")

    # blocked extension never ingests (same gate as upload)
    bad = f.parent / "evil.exe"
    bad.write_bytes(b"MZ\x90\x00")
    r = await client.post("/api/v1/documents/fs/ingest",
                          json={"path": str(bad)}, headers=h)
    assert r.status_code == 415
    assert r.json()["type"] == "file-blocked"

    # missing file → honest 404
    r = await client.post("/api/v1/documents/fs/ingest",
                          json={"path": str(f.parent / "ghost.txt")},
                          headers=h)
    assert r.status_code == 404

    # a folder is not ingestible
    r = await client.post("/api/v1/documents/fs/ingest",
                          json={"path": str(f.parent)}, headers=h)
    assert r.status_code == 404


async def test_fs_viewer_denied(client):
    """doc.manage is required — a viewer gets 403 on both endpoints."""
    import uuid as _uuid

    suffix = _uuid.uuid4().hex[:8]
    r = await client.post("/api/v1/auth/register", json={
        "organization_name": f"FsView {suffix}",
        "email": f"fsowner-{suffix}@example.com",
        "password": "Str0ng!Passw0rd", "full_name": "Owner",
    })
    owner_h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = await client.post("/api/v1/orgs/members/invite", json={
        "email": f"fsviewer-{suffix}@example.com", "role": "viewer",
    }, headers=owner_h)
    r = await client.post("/api/v1/auth/accept-invite", json={
        "invite_token": r.json()["invite_token"],
        "password": "Str0ng!Passw0rd", "full_name": "Viewer",
    })
    viewer_h = {"Authorization": f"Bearer {r.json()['access_token']}"}

    r = await client.get("/api/v1/documents/fs/list", headers=viewer_h)
    assert r.status_code == 403, r.text
    r = await client.post("/api/v1/documents/fs/ingest",
                          json={"path": "C:\\"}, headers=viewer_h)
    assert r.status_code == 403, r.text

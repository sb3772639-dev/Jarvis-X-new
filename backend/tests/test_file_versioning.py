"""File versioning — re-upload snapshots history, restore is reversible."""
from __future__ import annotations

import io


async def _upload(client, h, name: str, content: bytes) -> dict:
    r = await client.post(
        "/api/v1/documents",
        files={"file": (name, io.BytesIO(content), "text/plain")},
        headers=h,
    )
    assert r.status_code == 201, r.text
    return r.json()


async def test_version_lifecycle(client, owner):
    h = owner["headers"]

    # v1
    doc = await _upload(client, h, "spec.txt", b"version one content")
    assert doc["version_no"] == 1

    # same bytes again → honest duplicate, no second row, no bump
    dup = await _upload(client, h, "spec.txt", b"version one content")
    assert dup["duplicate"] is True
    assert dup["id"] == doc["id"]
    assert dup["version_no"] == 1

    # new content, same filename → version 2 on the SAME document
    v2 = await _upload(client, h, "spec.txt", b"version two content updated")
    assert v2["id"] == doc["id"]
    assert v2["version_no"] == 2
    assert v2["versioned"] is True

    # current content = the new bytes (content search proves it)
    r = await client.get("/api/v1/documents",
                         params={"q": "version two content"}, headers=h)
    assert any(d["id"] == doc["id"] for d in r.json())

    # history: one snapshot of v1 + current entry
    r = await client.get(f"/api/v1/documents/{doc['id']}/versions",
                         headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["current_version"] == 2
    hist = [i for i in body["items"] if not i["is_current"]]
    cur = [i for i in body["items"] if i["is_current"]]
    assert len(hist) == 1 and hist[0]["version_no"] == 1
    assert hist[0]["note"] == "replaced by re-upload"
    assert len(cur) == 1 and cur[0]["version_no"] == 2

    # download the old snapshot → exact old bytes
    vid = hist[0]["id"]
    r = await client.get(
        f"/api/v1/documents/{doc['id']}/versions/{vid}/download",
        headers=h)
    assert r.status_code == 200, r.text
    assert r.content == b"version one content"
    assert "spec.txt" in r.headers.get("content-disposition", "")

    # restore v1 → becomes version 3, content is back
    r = await client.post(
        f"/api/v1/documents/{doc['id']}/versions/{vid}/restore",
        headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["restored"] is True
    assert body["restored_from"] == 1
    assert body["version_no"] == 3
    r = await client.get("/api/v1/documents",
                         params={"q": "version one content"}, headers=h)
    assert any(d["id"] == doc["id"] for d in r.json()), "restore lost content"

    # restoring the SAME bytes again = honest no-op (nothing new written)
    r = await client.post(
        f"/api/v1/documents/{doc['id']}/versions/{vid}/restore",
        headers=h)
    assert r.status_code == 200
    assert r.json()["restored"] is False
    assert r.json()["version_no"] == 3

    # history grew: v1 (re-upload) + v2 (before restore) + current
    r = await client.get(f"/api/v1/documents/{doc['id']}/versions",
                         headers=h)
    body = r.json()
    hist = [i for i in body["items"] if not i["is_current"]]
    assert [i["version_no"] for i in hist] == [2, 1]
    assert hist[0]["note"] == "before restore of v1"


async def test_version_guards(client, owner):
    h = owner["headers"]
    doc = await _upload(client, h, "guarded.txt", b"first body")

    # unknown version id → 404
    r = await client.get(
        f"/api/v1/documents/{doc['id']}/versions/no-such-id/download",
        headers=h)
    assert r.status_code == 404

    # unknown document → 404
    r = await client.get("/api/v1/documents/deadbeef-0000-0000-0000-000000000000/versions",
                         headers=h)
    assert r.status_code == 404

    # another org cannot see or restore this history
    import uuid as _uuid
    suffix = _uuid.uuid4().hex[:8]
    r = await client.post("/api/v1/auth/register", json={
        "organization_name": f"Other {suffix}",
        "email": f"other-{suffix}@example.com",
        "password": "Str0ng!Passw0rd", "full_name": "Other",
    })
    h2 = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = await client.get(f"/api/v1/documents/{doc['id']}/versions",
                         headers=h2)
    assert r.status_code == 404
    # ...and re-uploading the same NAME in their own org is their own file
    r = await client.post(
        "/api/v1/documents",
        files={"file": ("guarded.txt", io.BytesIO(b"their own body"),
                        "text/plain")},
        headers=h2)
    assert r.status_code == 201
    assert r.json()["version_no"] == 1  # not versioned against our doc
    assert r.json()["id"] != doc["id"]

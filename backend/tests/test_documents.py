"""Documents — upload, security scan, isolation, meeting summaries."""
from __future__ import annotations

import io
import uuid


async def test_upload_text_and_download(client, owner):
    h = owner["headers"]
    content = b"Quarterly plan: launch in March, hire two engineers."
    r = await client.post(
        "/api/v1/documents",
        files={"file": ("plan.txt", io.BytesIO(content), "text/plain")},
        headers=h,
    )
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["scan_status"] == "clean"
    assert data["has_text"] is True
    doc_id = data["id"]

    r = await client.get(f"/api/v1/documents/{doc_id}", headers=h)
    assert r.status_code == 200
    assert "launch in March" in r.json()["extracted_text"]

    r = await client.get(f"/api/v1/documents/{doc_id}/download", headers=h)
    assert r.status_code == 200
    assert r.content == content


async def test_executable_upload_blocked(client, owner):
    h = owner["headers"]
    r = await client.post(
        "/api/v1/documents",
        files={"file": ("evil.exe", io.BytesIO(b"MZ\x90\x00 fake exe"), "application/octet-stream")},
        headers=h,
    )
    assert r.status_code == 415
    assert r.json()["type"] == "file-blocked"


async def test_pe_content_in_txt_blocked(client, owner):
    h = owner["headers"]
    r = await client.post(
        "/api/v1/documents",
        files={"file": ("fake.txt", io.BytesIO(b"MZ\x90\x00 payload"), "text/plain")},
        headers=h,
    )
    assert r.status_code == 415


async def test_document_isolation(client, owner):
    h = owner["headers"]
    r = await client.post(
        "/api/v1/documents",
        files={"file": ("private.txt", io.BytesIO(b"secret alpha content"), "text/plain")},
        headers=h,
    )
    doc_id = r.json()["id"]

    # second org
    suffix = uuid.uuid4().hex[:8]
    r = await client.post("/api/v1/auth/register", json={
        "organization_name": f"Other {suffix}",
        "email": f"other-{suffix}@example.com",
        "password": "Str0ng!Passw0rd",
        "full_name": "Other",
    })
    h2 = {"Authorization": f"Bearer {r.json()['access_token']}"}

    r = await client.get(f"/api/v1/documents/{doc_id}", headers=h2)
    assert r.status_code == 404
    r = await client.delete(f"/api/v1/documents/{doc_id}", headers=h2)
    assert r.status_code == 404


async def test_meeting_summary_extraction(client, owner):
    h = owner["headers"]
    transcript = (
        "The team discussed the product launch timeline. "
        "Ali will finalize the pricing page by Friday. "
        "Sara must follow up with the design agency next week. "
        "The budget was reviewed and approved for Q1. "
        "We will need to schedule another review meeting soon."
    )
    r = await client.post("/api/v1/documents/meetings", json={
        "title": "Launch sync", "transcript": transcript,
        "participants": ["Ali", "Sara"],
    }, headers=h)
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["summary"]
    assert len(data["action_items"]) >= 1
    assert any("Ali" in a or "Sara" in a for a in data["action_items"])

    r = await client.get("/api/v1/documents/meetings/list", headers=h)
    assert any(m["title"] == "Launch sync" for m in r.json())


async def test_soft_delete_requires_permission(client, owner):
    h = owner["headers"]
    r = await client.post(
        "/api/v1/documents",
        files={"file": ("gone.txt", io.BytesIO(b"temporary"), "text/plain")},
        headers=h,
    )
    doc_id = r.json()["id"]
    r = await client.delete(f"/api/v1/documents/{doc_id}", headers=h)
    # owner has doc.delete → immediate delete
    assert r.status_code == 200
    assert r.json()["deleted"] is True
    r = await client.get(f"/api/v1/documents/{doc_id}", headers=h)
    assert r.status_code == 404

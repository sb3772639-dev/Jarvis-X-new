"""In-app notifications — bell inbox, read state, honesty of counts."""
from __future__ import annotations


async def test_emergency_stop_creates_notification(client, owner):
    # activate -> security notification appears in the bell
    r = await client.post("/api/v1/agents/emergency-stop",
                          headers=owner["headers"],
                          json={"active": True, "reason": "test drill"})
    assert r.status_code == 200, r.text

    inbox = (await client.get("/api/v1/notifications",
                              headers=owner["headers"])).json()
    assert inbox["unread"] >= 1
    assert any("EMERGENCY STOP" in i["title"] for i in inbox["items"])
    sec = [i for i in inbox["items"] if "EMERGENCY STOP" in i["title"]][0]
    assert sec["read"] is False
    assert sec["link"] == "/dashboard/security"

    # deactivate creates another one
    await client.post("/api/v1/agents/emergency-stop",
                      headers=owner["headers"],
                      json={"active": False, "reason": None})
    inbox2 = (await client.get("/api/v1/notifications",
                               headers=owner["headers"])).json()
    assert inbox2["unread"] >= 2


async def test_unread_count_endpoint_matches_list(client, owner):
    c = (await client.get("/api/v1/notifications/unread-count",
                          headers=owner["headers"])).json()
    lst = (await client.get("/api/v1/notifications",
                            headers=owner["headers"])).json()
    assert c["unread"] == lst["unread"]


async def test_mark_all_read(client, owner):
    await client.post("/api/v1/agents/emergency-stop",
                      headers=owner["headers"],
                      json={"active": True, "reason": "for read test"})
    r = await client.post("/api/v1/notifications/read",
                          headers=owner["headers"], json={"all": True})
    assert r.status_code == 200
    assert r.json()["updated"] >= 1

    inbox = (await client.get("/api/v1/notifications?unread_only=true",
                              headers=owner["headers"])).json()
    assert inbox["unread"] == 0
    assert inbox["items"] == []

    # full list still shows history (read, not deleted)
    full = (await client.get("/api/v1/notifications",
                             headers=owner["headers"])).json()
    assert len(full["items"]) >= 1
    assert all(i["read"] for i in full["items"])

    # leave org in non-stopped state for later tests
    await client.post("/api/v1/agents/emergency-stop",
                      headers=owner["headers"],
                      json={"active": False, "reason": None})


async def test_mark_single_read(client, owner):
    await client.post("/api/v1/agents/emergency-stop",
                      headers=owner["headers"],
                      json={"active": True, "reason": "single-read test"})
    inbox = (await client.get("/api/v1/notifications",
                              headers=owner["headers"])).json()
    target = inbox["items"][0]
    r = await client.post("/api/v1/notifications/read",
                          headers=owner["headers"], json={"id": target["id"]})
    assert r.json()["updated"] == 1
    inbox2 = (await client.get("/api/v1/notifications",
                               headers=owner["headers"])).json()
    assert inbox2["unread"] == inbox["unread"] - 1
    # cleanup
    await client.post("/api/v1/agents/emergency-stop",
                      headers=owner["headers"],
                      json={"active": False, "reason": None})


async def test_read_without_id_or_all_is_noop(client, owner):
    r = await client.post("/api/v1/notifications/read",
                          headers=owner["headers"], json={})
    assert r.status_code == 200
    assert r.json()["updated"] == 0

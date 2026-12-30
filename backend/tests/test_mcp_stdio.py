"""MCP stdio — argv validation, real-subprocess client, API round trip.

The client tests spawn a real local MCP server subprocess (the fixture
`_mcp_stdio_fixture.py`) — no network, no mocking of the transport.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from app.modules.integrations.mcp_client import (
    call_tool,
    list_tools,
    validate_command,
)

FIXTURE = str(Path(__file__).parent / "_mcp_stdio_fixture.py")
CMD = [sys.executable, FIXTURE]


# ------------------------------------------------------- argv validation
def test_validate_command_accepts_normal_argv():
    assert validate_command(["npx", "-y", "server", "--flag"]) == [
        "npx", "-y", "server", "--flag",
    ]


@pytest.mark.parametrize("bad", [
    None,
    "npx server",            # string, not argv
    [],                      # empty
    [""],                    # empty entry
    ["ok", "   "],           # whitespace-only entry
    ["ok", 42],              # non-string entry
    ["ok", "bad\x00arg"],    # NUL byte
    ["x" * 501],             # oversized entry
    ["a"] * 21,              # too many entries
])
def test_validate_command_rejects_bad_argv(bad):
    with pytest.raises(ValueError):
        validate_command(bad)


# ------------------------------------------------------------ client level
async def test_stdio_list_tools_and_call_tool():
    tools = await list_tools("", None, command=CMD)
    assert {t["name"] for t in tools} == {"echo_tool", "add_numbers"}
    assert all(t.get("inputSchema", {}).get("type") == "object" for t in tools)

    result = await call_tool("", "echo_tool", {"text": "hello"}, None,
                             command=CMD)
    assert result["content"][0]["text"] == "echo:hello"

    result = await call_tool("", "add_numbers", {"a": 2, "b": 40}, None,
                             command=CMD)
    assert result["content"][0]["text"] == "42.0"


async def test_stdio_unknown_tool_is_honest_error():
    with pytest.raises(RuntimeError, match="unknown tool"):
        await call_tool("", "no_such_tool", {}, None, command=CMD)


async def test_stdio_missing_binary_fails_fast():
    with pytest.raises((ValueError, OSError)):
        await list_tools("", None, command=["definitely-not-a-real-binary-x"])


async def test_stdio_server_that_exits_immediately_fails_honestly():
    # handshake must fail (no response) — never hang, never fake success
    with pytest.raises((RuntimeError, asyncio.TimeoutError)):
        await list_tools("", None, command=[sys.executable, "-c", "pass"])


# --------------------------------------------------------------- API level
async def test_mcp_stdio_register_probe_activate_e2e(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/integrations/mcp", json={
        "name": "local fixture", "transport": "stdio", "command": CMD,
    }, headers=h)
    assert r.status_code == 201, r.text
    mcp_id = r.json()["id"]

    # list: transport + command visible, endpoint honest null, no 500
    r = await client.get("/api/v1/integrations/mcp", headers=h)
    assert r.status_code == 200, r.text
    row = next(x for x in r.json() if x["id"] == mcp_id)
    assert row["transport"] == "stdio"
    assert row["command"] == CMD
    assert row["endpoint"] is None
    assert row["connection_status"] == "not_checked"
    assert row["is_active"] is False

    # probe spawns the real subprocess and discovers the catalog
    r = await client.post(f"/api/v1/integrations/mcp/{mcp_id}/probe",
                          headers=h)
    assert r.status_code == 200, r.text
    assert {t["name"] for t in r.json()["tools"]} == {
        "echo_tool", "add_numbers",
    }

    # allowlist one tool, then activate — same flow as http servers
    r = await client.put(
        f"/api/v1/integrations/mcp/{mcp_id}/allowed-tools",
        json={"tool_names": ["echo_tool"]}, headers=h)
    assert r.status_code == 200, r.text
    r = await client.post(f"/api/v1/integrations/mcp/{mcp_id}/toggle",
                          headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["is_active"] is True

    r = await client.get("/api/v1/integrations/mcp", headers=h)
    row = next(x for x in r.json() if x["id"] == mcp_id)
    assert row["allowed_tools"] == ["echo_tool"]
    assert row["connection_status"] == "connected"


async def test_mcp_stdio_register_requires_command(client, owner):
    r = await client.post("/api/v1/integrations/mcp", json={
        "name": "missing command", "transport": "stdio",
    }, headers=owner["headers"])
    assert r.status_code == 422, r.text


async def test_mcp_stdio_register_rejects_bad_argv(client, owner):
    r = await client.post("/api/v1/integrations/mcp", json={
        "name": "bad argv", "transport": "stdio", "command": ["ok", 42],
    }, headers=owner["headers"])
    assert r.status_code == 422, r.text


async def test_mcp_http_still_requires_endpoint(client, owner):
    r = await client.post("/api/v1/integrations/mcp", json={
        "name": "no endpoint", "transport": "http",
    }, headers=owner["headers"])
    assert r.status_code == 422, r.text


async def test_mcp_http_non_https_rejected(client, owner):
    r = await client.post("/api/v1/integrations/mcp", json={
        "name": "plain http", "transport": "http",
        "endpoint": "http://example.com/mcp",
    }, headers=owner["headers"])
    assert r.status_code == 422, r.text
    assert "HTTPS" in r.json()["detail"]

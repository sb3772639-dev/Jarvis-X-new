"""Small, bounded MCP Streamable HTTP client for remote tool servers."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import socket
from urllib.parse import urlsplit

import httpx

_PROTOCOLS = ("2025-11-25", "2025-06-18")
_TIMEOUT = httpx.Timeout(15.0, connect=4.0)
_MAX_TOOLS = 100
_MAX_RESULT_CHARS = 20_000


async def validate_endpoint(endpoint: str) -> None:
    """Limit outbound targets to public HTTPS hosts to reduce SSRF exposure."""
    parsed = urlsplit(endpoint)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or parsed.fragment):
        raise ValueError("MCP endpoint must be an absolute public HTTPS URL.")
    port = parsed.port or 443
    try:
        records = await asyncio.to_thread(
            socket.getaddrinfo, parsed.hostname, port, type=socket.SOCK_STREAM
        )
    except OSError as exc:
        raise ValueError("MCP endpoint host could not be resolved.") from exc
    addresses = {record[4][0].split("%", 1)[0] for record in records}
    if not addresses or any(not ipaddress.ip_address(addr).is_global for addr in addresses):
        raise ValueError("MCP endpoint must resolve only to public IP addresses.")


def _messages(response: httpx.Response) -> list[dict]:
    content_type = response.headers.get("content-type", "")
    if "text/event-stream" in content_type:
        out = []
        for line in response.text.splitlines():
            if line.startswith("data:"):
                try:
                    value = json.loads(line[5:].strip())
                    if isinstance(value, dict):
                        out.append(value)
                except json.JSONDecodeError:
                    continue
        return out
    try:
        value = response.json()
    except (ValueError, json.JSONDecodeError):
        return []
    return [value] if isinstance(value, dict) else []


async def _open_session(endpoint: str, bearer_token: str | None):
    await validate_endpoint(endpoint)
    client = httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=False)
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"

    for version in _PROTOCOLS:
        request = {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {
                "protocolVersion": version,
                "capabilities": {},
                "clientInfo": {"name": "JarvisX", "version": "0.2.0"},
            },
        }
        try:
            response = await client.post(endpoint, json=request, headers=headers)
            if response.status_code in (400, 404, 406, 415, 426):
                continue
            response.raise_for_status()
            replies = _messages(response)
            reply = next((r for r in replies if r.get("id") == 1), None)
            if not reply or "error" in reply:
                continue
            headers = {
                **headers,
                "MCP-Protocol-Version": version,
            }
            session_id = response.headers.get("Mcp-Session-Id")
            if session_id:
                headers["Mcp-Session-Id"] = session_id
            initialized = {
                "jsonrpc": "2.0", "method": "notifications/initialized"
            }
            await client.post(endpoint, json=initialized, headers=headers)
            return client, headers
        except (httpx.HTTPError, ValueError):
            continue
    await client.aclose()
    raise RuntimeError("MCP initialization failed for supported protocol versions.")


async def _rpc(client, endpoint: str, headers: dict, request_id: int,
               method: str, params: dict) -> dict:
    response = await client.post(
        endpoint,
        json={"jsonrpc": "2.0", "id": request_id, "method": method, "params": params},
        headers=headers,
    )
    response.raise_for_status()
    reply = next((r for r in _messages(response) if r.get("id") == request_id), None)
    if not reply:
        raise RuntimeError(f"MCP server returned no response for {method}.")
    if "error" in reply:
        error = reply["error"]
        message = error.get("message", "MCP request failed") if isinstance(error, dict) else str(error)
        raise RuntimeError(message[:500])
    return reply.get("result") or {}


async def list_tools(endpoint: str, bearer_token: str | None = None) -> list[dict]:
    client, headers = await _open_session(endpoint, bearer_token)
    tools: list[dict] = []
    try:
        cursor = None
        request_id = 2
        while len(tools) < _MAX_TOOLS:
            params = {"cursor": cursor} if cursor else {}
            result = await _rpc(client, endpoint, headers, request_id, "tools/list", params)
            batch = result.get("tools", [])
            if not isinstance(batch, list):
                raise RuntimeError("MCP tools/list returned an invalid tool catalog.")
            tools.extend(t for t in batch if isinstance(t, dict))
            cursor = result.get("nextCursor")
            if not cursor:
                break
            request_id += 1
        return tools[:_MAX_TOOLS]
    finally:
        await client.aclose()


async def call_tool(endpoint: str, tool_name: str, arguments: dict,
                    bearer_token: str | None = None) -> dict:
    client, headers = await _open_session(endpoint, bearer_token)
    try:
        result = await _rpc(
            client, endpoint, headers, 2, "tools/call",
            {"name": tool_name, "arguments": arguments},
        )
        encoded = json.dumps(result, ensure_ascii=False, default=str)
        if len(encoded) > _MAX_RESULT_CHARS:
            return {"truncated": True, "content": encoded[:_MAX_RESULT_CHARS]}
        return result
    finally:
        await client.aclose()

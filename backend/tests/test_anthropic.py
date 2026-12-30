"""Anthropic provider — honest status, Messages-API translation, fallback.

No test here touches the real network: HTTP is simulated with
httpx.MockTransport and conftest clears ANTHROPIC_API_KEY so a real key
in backend/.env can never leak into the suite.
"""
from __future__ import annotations

import json

import httpx
import pytest

from app.core.config import settings
from app.modules.ai import providers as providers_mod
from app.modules.ai.providers import (
    AnthropicProvider,
    OllamaProvider,
    ProviderResult,
    complete_with_fallback,
    get_provider,
)

# Captured BEFORE any test monkeypatches httpx.AsyncClient so the mock
# factory below can still build a real client around a MockTransport.
_REAL_CLIENT = httpx.AsyncClient


def _mock_client(handler):
    """A stand-in for httpx.AsyncClient that serves `handler` offline."""

    class _CM:
        def __init__(self, *args, **kwargs):
            self._client = _REAL_CLIENT(transport=httpx.MockTransport(handler))

        async def __aenter__(self):
            return self._client

        async def __aexit__(self, *exc):
            await self._client.aclose()
            return False

    return _CM


def _sse(*events: dict) -> str:
    return "\n".join(
        f"event: {e['type']}\ndata: {json.dumps(e)}" for e in events
    ) + "\n\n"


# ------------------------------------------------------------- selection
def test_get_provider_anthropic():
    assert isinstance(get_provider("anthropic"), AnthropicProvider)
    monkey_default = settings.default_ai_provider
    try:
        settings.default_ai_provider = "anthropic"
        assert isinstance(get_provider(), AnthropicProvider)
    finally:
        settings.default_ai_provider = monkey_default


def test_test_env_has_no_real_key():
    # conftest isolation guard — a real key here would risk live calls.
    assert settings.anthropic_api_key == ""


async def test_healthy_reflects_key(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    assert await AnthropicProvider().healthy() is False
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key")
    assert await AnthropicProvider().healthy() is True


# -------------------------------------------------------------- honesty
async def test_not_configured_raises_honest_error(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        await AnthropicProvider().complete(
            [{"role": "user", "content": "hi"}])


async def test_stream_not_configured_also_honest(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        async for _ in AnthropicProvider().stream(
            [{"role": "user", "content": "hi"}]):
            pass


# ------------------------------------------------- Messages API translation
async def test_complete_translates_system_and_usage(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key")
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "content": [{"type": "text", "text": "claude says hi"}],
            "usage": {"input_tokens": 11, "output_tokens": 7},
            "stop_reason": "end_turn",
        })

    monkeypatch.setattr(providers_mod.httpx, "AsyncClient", _mock_client(handler))
    out = await AnthropicProvider().complete([
        {"role": "system", "content": "You are Jarvis."},
        {"role": "user", "content": "hi"},
    ])
    assert out.text == "claude says hi"
    assert out.provider == "anthropic"
    assert out.tokens_in == 11 and out.tokens_out == 7
    # Anthropic contract: /v1/messages, x-api-key + version headers,
    # system lifted out of messages, model + max_tokens present.
    assert seen["path"] == "/v1/messages"
    assert seen["headers"]["x-api-key"] == "test-key"
    assert seen["headers"]["anthropic-version"] == settings.anthropic_version
    assert seen["body"]["system"] == "You are Jarvis."
    assert seen["body"]["messages"] == [{"role": "user", "content": "hi"}]
    assert seen["body"]["model"] == settings.anthropic_model
    assert seen["body"]["max_tokens"] > 0
    assert out.meta["stop_reason"] == "end_turn"


async def test_tools_convert_to_input_schema(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key")
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "content": [{
                "type": "tool_use",
                "id": "toolu_1",
                "name": "create_task",
                "input": {"title": "ship"},
            }],
            "usage": {"input_tokens": 5, "output_tokens": 5},
            "stop_reason": "tool_use",
        })

    monkeypatch.setattr(providers_mod.httpx, "AsyncClient", _mock_client(handler))
    out = await AnthropicProvider().complete(
        [{"role": "user", "content": "make a task"}],
        tools=[{
            "type": "function",
            "function": {
                "name": "create_task",
                "description": "Create a task",
                "parameters": {
                    "type": "object",
                    "properties": {"title": {"type": "string"}},
                },
            },
        }],
    )
    t = seen["body"]["tools"][0]
    assert t["name"] == "create_task"
    assert t["description"] == "Create a task"
    assert t["input_schema"]["type"] == "object"
    # tool_use reply mapped back to OpenAI-style tool_calls
    assert out.meta["tool_calls"][0]["function"]["name"] == "create_task"
    assert json.loads(out.meta["tool_calls"][0]["function"]["arguments"]) == {
        "title": "ship",
    }
    assert out.text == ""


async def test_stream_yields_text_deltas(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key")

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["stream"] is True
        return httpx.Response(200, text=_sse(
            {"type": "content_block_delta",
             "delta": {"type": "text_delta", "text": "Hel"}},
            {"type": "content_block_delta",
             "delta": {"type": "text_delta", "text": "lo"}},
            {"type": "message_stop"},
        ), headers={"content-type": "text/event-stream"})

    monkeypatch.setattr(providers_mod.httpx, "AsyncClient", _mock_client(handler))
    got = ""
    async for delta in AnthropicProvider().stream(
        [{"role": "user", "content": "hi"}]):
        got += delta
    assert got == "Hello"


async def test_http_error_propagates(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"type": "rate_limit_error"}})

    monkeypatch.setattr(providers_mod.httpx, "AsyncClient", _mock_client(handler))
    with pytest.raises(httpx.HTTPStatusError) as exc:
        await AnthropicProvider().complete([{"role": "user", "content": "hi"}])
    assert exc.value.response.status_code == 429


# ------------------------------------------------------------ chain tests
async def test_chain_anthropic_down_ollama_serves(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key")

    async def cloud_boom(*a, **k):
        raise RuntimeError("cloud down")

    async def local_ok(self, messages, **k):
        return ProviderResult(text="local answer", provider="ollama",
                              model="qwen2.5:3b")

    monkeypatch.setattr(AnthropicProvider, "complete", cloud_boom)
    monkeypatch.setattr(OllamaProvider, "complete", local_ok)
    out = await complete_with_fallback(
        [{"role": "user", "content": "hi"}], provider="anthropic")
    assert out.text == "local answer"
    assert out.fallback is False
    assert out.meta.get("fallback_from") == "anthropic"
    assert "cloud down" in out.meta.get("anthropic_error", "")


async def test_chain_without_key_skips_ollama(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    called: list[int] = []

    async def local_boom(*a, **k):
        called.append(1)
        raise RuntimeError("must not be called")

    monkeypatch.setattr(OllamaProvider, "complete", local_boom)
    out = await complete_with_fallback(
        [{"role": "user", "content": "hi"}], provider="anthropic")
    assert out.fallback is True
    assert called == []                          # no key -> no cloud hop
    assert "ANTHROPIC_API_KEY" in (out.error or "")


# ----------------------------------------------------------- API status
async def test_health_reports_anthropic_honestly(client):
    r = await client.get("/api/v1/health")
    ai = r.json()["ai"]
    assert ai["anthropic"]["configured"] is False   # test env has no key
    assert ai["anthropic"]["model"] == settings.anthropic_model


async def test_providers_endpoint_has_anthropic_block(client, owner):
    r = await client.get("/api/v1/ai/providers", headers=owner["headers"])
    assert r.status_code == 200, r.text
    a = r.json()["anthropic"]
    assert a["configured"] is False
    assert a["healthy"] is False
    assert a["base_url"] == settings.anthropic_base_url
    assert "ANTHROPIC_API_KEY" in a["hint"]

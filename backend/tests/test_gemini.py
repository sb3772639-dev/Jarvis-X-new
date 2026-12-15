"""Gemini provider — honest status, 503 retry, fallback chain.

No test here touches the real network: HTTP is simulated and the
conftest clears GEMINI_API_KEY so a real key in backend/.env can never
leak into the suite.
"""
from __future__ import annotations

import httpx
import pytest

from app.core.config import settings
from app.modules.ai.providers import (
    GeminiProvider,
    OllamaProvider,
    OpenAICompatProvider,
    ProviderResult,
    complete_with_fallback,
    get_provider,
)


def _status_error(code: int) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "https://example.test/chat")
    return httpx.HTTPStatusError(
        f"HTTP {code}", request=req, response=httpx.Response(code, request=req)
    )


# ------------------------------------------------------------- selection
def test_get_provider_gemini():
    assert isinstance(get_provider("gemini"), GeminiProvider)
    monkey_default = settings.default_ai_provider
    try:
        settings.default_ai_provider = "gemini"
        assert isinstance(get_provider(), GeminiProvider)
    finally:
        settings.default_ai_provider = monkey_default


def test_test_env_has_no_real_key():
    # conftest isolation guard — a real key here would risk live calls.
    assert settings.gemini_api_key == ""


async def test_healthy_reflects_key():
    monkeypatch_key = settings.gemini_api_key
    try:
        settings.gemini_api_key = ""
        assert await GeminiProvider().healthy() is False
        settings.gemini_api_key = "test-key"
        assert await GeminiProvider().healthy() is True
    finally:
        settings.gemini_api_key = monkeypatch_key


# -------------------------------------------------------------- honesty
async def test_not_configured_raises_honest_error(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        await GeminiProvider().complete(
            [{"role": "user", "content": "hi"}])


# ------------------------------------------------------- 503 -> lite retry
async def test_503_retries_with_lite_model(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    calls: list[str | None] = []

    async def fake(self, messages, *, model=None, tools=None,
                   temperature=0.4, max_tokens=2048, timeout=None):
        calls.append(model)
        if model == settings.gemini_model:
            raise _status_error(503)
        return ProviderResult(text="lite answer", provider="gemini",
                              model=model)

    monkeypatch.setattr(OpenAICompatProvider, "complete", fake)
    out = await GeminiProvider().complete(
        [{"role": "user", "content": "hi"}])
    assert out.text == "lite answer"
    assert calls == [settings.gemini_model, settings.gemini_fallback_model]
    assert out.meta.get("retried_from") == settings.gemini_model
    assert "503" in out.meta.get("retry_reason", "")


async def test_429_also_retries(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    calls: list[str | None] = []

    async def fake(self, messages, *, model=None, tools=None,
                   temperature=0.4, max_tokens=2048, timeout=None):
        calls.append(model)
        if model == settings.gemini_model:
            raise _status_error(429)
        return ProviderResult(text="ok", provider="gemini", model=model)

    monkeypatch.setattr(OpenAICompatProvider, "complete", fake)
    out = await GeminiProvider().complete(
        [{"role": "user", "content": "hi"}])
    assert out.text == "ok"
    assert len(calls) == 2


async def test_400_does_not_retry(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    calls: list[str | None] = []

    async def fake(self, messages, *, model=None, tools=None,
                   temperature=0.4, max_tokens=2048, timeout=None):
        calls.append(model)
        raise _status_error(400)

    monkeypatch.setattr(OpenAICompatProvider, "complete", fake)
    with pytest.raises(httpx.HTTPStatusError):
        await GeminiProvider().complete(
            [{"role": "user", "content": "hi"}])
    assert calls == [settings.gemini_model]      # single attempt, honest fail


# ------------------------------------------------------------ chain tests
async def test_chain_gemini_down_ollama_down_offline(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")

    async def cloud_boom(*a, **k):
        raise RuntimeError("cloud down")

    async def local_boom(*a, **k):
        raise RuntimeError("ollama down")

    monkeypatch.setattr(GeminiProvider, "complete", cloud_boom)
    monkeypatch.setattr(OllamaProvider, "complete", local_boom)
    out = await complete_with_fallback(
        [{"role": "user", "content": "hi"}], provider="gemini")
    assert out.fallback is True                  # offline, clearly labeled
    assert "gemini" in (out.error or "")


async def test_chain_gemini_down_ollama_serves(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")

    async def cloud_boom(*a, **k):
        raise RuntimeError("cloud down")

    async def local_ok(self, messages, **k):
        return ProviderResult(text="local answer", provider="ollama",
                              model="qwen2.5:3b")

    monkeypatch.setattr(GeminiProvider, "complete", cloud_boom)
    monkeypatch.setattr(OllamaProvider, "complete", local_ok)
    out = await complete_with_fallback(
        [{"role": "user", "content": "hi"}], provider="gemini")
    assert out.text == "local answer"
    assert out.fallback is False
    assert out.meta.get("fallback_from") == "gemini"
    assert "cloud down" in out.meta.get("gemini_error", "")


async def test_chain_without_key_skips_ollama(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    called: list[int] = []

    async def local_boom(*a, **k):
        called.append(1)
        raise RuntimeError("must not be called")

    monkeypatch.setattr(OllamaProvider, "complete", local_boom)
    out = await complete_with_fallback(
        [{"role": "user", "content": "hi"}], provider="gemini")
    assert out.fallback is True
    assert called == []                          # no key -> no cloud hop
    assert "GEMINI_API_KEY" in (out.error or "")


# ----------------------------------------------------------- API status
async def test_health_reports_gemini_honestly(client):
    r = await client.get("/api/v1/health")
    ai = r.json()["ai"]
    assert ai["provider"] == "offline"           # conftest default
    assert ai["gemini"]["configured"] is False   # test env has no key
    assert "ollama" in ai


async def test_providers_endpoint_has_gemini_block(client, owner):
    r = await client.get("/api/v1/ai/providers", headers=owner["headers"])
    assert r.status_code == 200, r.text
    g = r.json()["gemini"]
    assert g["configured"] is False
    assert g["fallback_model"] == settings.gemini_fallback_model
    assert "GEMINI_API_KEY" in g["hint"]

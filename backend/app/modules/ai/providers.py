"""AI provider abstraction.

Default = Ollama (free, local). Optional cloud providers use the
OpenAI-compatible contract. If no model server is reachable the platform
stays usable via a clearly-labeled offline fallback — never pretending to
be a real model.
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

# 120s, not 60s: on CPU a cold qwen2.5:3b load + long specialist prompt
# took >60s and tripped the timeout (observed 2026-12-08, chat took 62s
# and silently fell back to offline mode).
PROVIDER_TIMEOUT = 120.0
CONNECT_TIMEOUT = 4.0


@dataclass
class ProviderResult:
    text: str
    provider: str
    model: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    fallback: bool = False
    error: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


class BaseProvider:
    name = "base"

    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        tools: list[dict] | None = None,
        temperature: float = 0.4,
        max_tokens: int = 2048,
        timeout: float | None = None,
    ) -> ProviderResult:  # pragma: no cover - interface
        raise NotImplementedError

    async def healthy(self) -> bool:
        return False

    async def list_models(self) -> list[str]:
        return []

    async def stream(
        self,
        messages: list[dict[str, str]],
        **kwargs: Any,
    ):
        """Yield reply text incrementally (spec §3 streaming).

        Default = no native streaming: run complete() and yield the whole
        text once. Providers that CAN stream override this — callers see
        the same interface either way.
        """
        result = await self.complete(messages, **kwargs)
        if result.text:
            yield result.text


class OllamaProvider(BaseProvider):
    name = "ollama"

    def __init__(self, base_url: str | None = None, default_model: str | None = None):
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.default_model = default_model or settings.ollama_model
        self._models_cache: tuple[float, list[str]] | None = None

    async def healthy(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=CONNECT_TIMEOUT) as client:
                r = await client.get(f"{self.base_url}/api/version")
                return r.status_code == 200
        except Exception:
            return False

    async def list_models(self) -> list[str]:
        try:
            async with httpx.AsyncClient(timeout=CONNECT_TIMEOUT) as client:
                r = await client.get(f"{self.base_url}/api/tags")
                if r.status_code == 200:
                    return [m.get("name", "") for m in r.json().get("models", [])]
        except Exception:
            pass
        return []

    async def _installed_models(self) -> list[str]:
        """Cached list of models that actually exist on this machine."""
        import time as _time

        now = _time.monotonic()
        if self._models_cache and now - self._models_cache[0] < 60:
            return self._models_cache[1]
        models = await self.list_models()
        self._models_cache = (now, models)
        return models

    async def resolve_model(self, requested: str | None = None) -> str | None:
        """Pick a model that is really installed.

        The configured default (e.g. ``qwen2.5:3b``) may not have been
        pulled yet. Rather than failing into the offline fallback we fall
        back to any installed model of the same family, then to the first
        installed model. Returns ``requested`` untouched when the list is
        unknown so the caller surfaces Ollama's own error.
        """
        want = requested or self.default_model
        models = await self._installed_models()
        if not models:
            return want
        if want in models:
            return want
        family = want.split(":")[0]
        for name in models:
            if name.split(":")[0] == family:
                return name
        return models[0]

    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        tools: list[dict] | None = None,
        temperature: float = 0.4,
        max_tokens: int = 2048,
        timeout: float | None = None,
    ) -> ProviderResult:
        chosen = await self.resolve_model(model)
        payload: dict[str, Any] = {
            "model": chosen,
            "messages": messages,
            "stream": False,
            # Keep the model resident for 30 minutes. Ollama's default is
            # 5 minutes; on CPU reloading qwen2.5:3b (1.9 GB) costs ~15-20s
            # on the next request, which showed up as a slow first reply.
            "keep_alive": "30m",
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
                # Long specialist prompts overflow Ollama's default 2048
                # context, and small models degenerate into repetition loops
                # without a repeat penalty — both were observed live.
                "num_ctx": 4096,
                "repeat_penalty": 1.15,
                "repeat_last_n": 64,
                "top_p": 0.9,
                "top_k": 40,
            },
        }
        if tools:
            payload["tools"] = tools
        # Per-call timeout: chat stays at PROVIDER_TIMEOUT (fail fast into the
        # offline fallback), while long batch jobs (e.g. video script writing)
        # pass a bigger budget — on this CPU qwen2.5:3b generates only
        # ~4.4 tok/s, so 1600 tokens legitimately needs ~6 minutes.
        budget = float(timeout) if timeout else PROVIDER_TIMEOUT
        async with httpx.AsyncClient(timeout=budget) as client:
            r = await client.post(f"{self.base_url}/api/chat", json=payload)
            if r.status_code in (400, 404) and chosen != (model or self.default_model):
                # Model vanished between listing and calling — retry once
                # with whatever Ollama reports as installed.
                self._models_cache = None
                payload["model"] = await self.resolve_model(model)
                r = await client.post(f"{self.base_url}/api/chat", json=payload)
            r.raise_for_status()
            data = r.json()
        msg = data.get("message", {})
        return ProviderResult(
            text=msg.get("content", ""),
            provider=self.name,
            model=payload["model"],
            tokens_in=data.get("prompt_eval_count", 0),
            tokens_out=data.get("eval_count", 0),
            meta={
                "done_reason": data.get("done_reason"),
                "tool_calls": msg.get("tool_calls", []),
            },
        )

    async def stream(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.4,
        max_tokens: int = 2048,
        timeout: float | None = None,
        **_: Any,
    ):
        """Native Ollama streaming — ndjson chunks as they are generated."""
        chosen = await self.resolve_model(model)
        payload: dict[str, Any] = {
            "model": chosen,
            "messages": messages,
            "stream": True,
            "keep_alive": "30m",
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
                "num_ctx": 4096,
                "repeat_penalty": 1.15,
                "repeat_last_n": 64,
                "top_p": 0.9,
                "top_k": 40,
            },
        }
        budget = float(timeout) if timeout else PROVIDER_TIMEOUT
        async with httpx.AsyncClient(timeout=budget) as client:
            async with client.stream(
                "POST", f"{self.base_url}/api/chat", json=payload,
            ) as r:
                r.raise_for_status()
                async for line in r.aiter_lines():
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                    except ValueError:
                        continue
                    delta = (chunk.get("message") or {}).get("content")
                    if delta:
                        yield delta
                    if chunk.get("done"):
                        break


class OpenAICompatProvider(BaseProvider):
    """Works with OpenAI, OpenRouter, Groq, Together, LM Studio, vLLM, etc."""

    name = "openai_compat"

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
    ):
        self.api_key = api_key if api_key is not None else settings.openai_api_key
        self.base_url = (base_url or settings.openai_base_url).rstrip("/")
        self.default_model = model or settings.openai_model

    async def healthy(self) -> bool:
        return bool(self.api_key)

    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        tools: list[dict] | None = None,
        temperature: float = 0.4,
        max_tokens: int = 2048,
        timeout: float | None = None,
    ) -> ProviderResult:
        if not self.api_key:
            raise RuntimeError("Cloud provider not configured (OPENAI_API_KEY empty).")
        payload: dict[str, Any] = {
            "model": model or self.default_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            payload["tools"] = tools
        headers = {"Authorization": f"Bearer {self.api_key}"}
        budget = float(timeout) if timeout else PROVIDER_TIMEOUT
        async with httpx.AsyncClient(timeout=budget) as client:
            r = await client.post(
                f"{self.base_url}/chat/completions", json=payload, headers=headers
            )
            r.raise_for_status()
            data = r.json()
        choice = (data.get("choices") or [{}])[0]
        usage = data.get("usage", {})
        return ProviderResult(
            text=choice.get("message", {}).get("content", ""),
            provider=self.name,
            model=payload["model"],
            tokens_in=usage.get("prompt_tokens", 0),
            tokens_out=usage.get("completion_tokens", 0),
            meta={"tool_calls": choice.get("message", {}).get("tool_calls", [])},
        )

    async def stream(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.4,
        max_tokens: int = 2048,
        timeout: float | None = None,
        **_: Any,
    ):
        """Native SSE streaming (OpenAI-compatible `stream: true`).

        GeminiProvider inherits this — Google's OpenAI-compatible
        endpoint serves the same `data: {...}` chunk format.
        """
        if not self.api_key:
            raise RuntimeError(
                "Cloud provider not configured (API key empty).")
        payload: dict[str, Any] = {
            "model": model or self.default_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        budget = float(timeout) if timeout else PROVIDER_TIMEOUT
        async with httpx.AsyncClient(timeout=budget) as client:
            async with client.stream(
                "POST", f"{self.base_url}/chat/completions",
                json=payload, headers=headers,
            ) as r:
                r.raise_for_status()
                async for line in r.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    choices = chunk.get("choices") or [{}]
                    delta = (choices[0].get("delta") or {}).get("content")
                    if delta:
                        yield delta


class GeminiProvider(OpenAICompatProvider):
    """Google Gemini through its official OpenAI-compatible endpoint.

    Uses the user's Google AI Studio key. Transient overload responses
    (429/5xx — Google frequently 503s `gemini-flash-latest` under demand)
    are retried once with the lite model so a voice/chat answer still
    arrives in seconds instead of failing.
    """

    name = "gemini"

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
    ):
        super().__init__(
            api_key=api_key if api_key is not None else settings.gemini_api_key,
            base_url=base_url or settings.gemini_base_url,
            model=model or settings.gemini_model,
        )

    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        tools: list[dict] | None = None,
        temperature: float = 0.4,
        max_tokens: int = 2048,
        timeout: float | None = None,
    ) -> ProviderResult:
        if not self.api_key:
            raise RuntimeError(
                "Gemini not configured (GEMINI_API_KEY empty — set it in "
                "backend/.env, see docs/AI_PROVIDERS.md)."
            )
        primary = model or self.default_model
        try:
            return await super().complete(
                messages, model=primary, tools=tools,
                temperature=temperature, max_tokens=max_tokens, timeout=timeout,
            )
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            alt = settings.gemini_fallback_model
            if code in (429, 500, 502, 503, 504) and alt and alt != primary:
                logger.warning(
                    "Gemini %s on %s — retrying with %s", code, primary, alt,
                )
                result = await super().complete(
                    messages, model=alt, tools=tools,
                    temperature=temperature, max_tokens=max_tokens,
                    timeout=timeout,
                )
                result.meta = {
                    **(result.meta or {}),
                    "retried_from": primary,
                    "retry_reason": f"HTTP {code}",
                }
                return result
            raise


class AnthropicProvider(BaseProvider):
    """Claude through the official Anthropic Messages API.

    Anthropic is NOT OpenAI-shaped: `system` is a top-level field, tools
    use `input_schema`, replies arrive as typed `content` blocks and
    streaming is `content_block_delta` SSE — this class translates all
    of it to/from the platform's OpenAI-style contract. Without a key it
    fails honestly (RuntimeError) so `complete_with_fallback` walks the
    chain; it never pretends to be Claude.
    """

    name = "anthropic"

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
    ):
        self.api_key = api_key if api_key is not None else settings.anthropic_api_key
        self.base_url = (base_url or settings.anthropic_base_url).rstrip("/")
        self.default_model = model or settings.anthropic_model

    async def healthy(self) -> bool:
        return bool(self.api_key)

    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": self.api_key,
            "anthropic-version": settings.anthropic_version,
            "content-type": "application/json",
        }

    @staticmethod
    def _split_system(
        messages: list[dict[str, str]],
    ) -> tuple[str | None, list[dict[str, str]]]:
        system = "\n".join(
            m["content"] for m in messages if m.get("role") == "system"
        )
        rest = [m for m in messages if m.get("role") != "system"]
        return (system or None), rest

    @staticmethod
    def _to_anthropic_tools(tools: list[dict]) -> list[dict]:
        """OpenAI tool spec -> Anthropic {name, description, input_schema}."""
        out: list[dict] = []
        for t in tools:
            fn = t.get("function") or {}
            out.append({
                "name": t.get("name") or fn.get("name", ""),
                "description": t.get("description") or fn.get("description", ""),
                "input_schema": (
                    t.get("input_schema")
                    or fn.get("parameters")
                    or {"type": "object", "properties": {}}
                ),
            })
        return out

    def _require_key(self) -> None:
        if not self.api_key:
            raise RuntimeError(
                "Anthropic not configured (ANTHROPIC_API_KEY empty — set it "
                "in backend/.env, see docs/AI_PROVIDERS.md)."
            )

    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        tools: list[dict] | None = None,
        temperature: float = 0.4,
        max_tokens: int = 2048,
        timeout: float | None = None,
    ) -> ProviderResult:
        self._require_key()
        system, rest = self._split_system(messages)
        payload: dict[str, Any] = {
            "model": model or self.default_model,
            "messages": rest,
            "max_tokens": max_tokens,   # required by the Messages API
            "temperature": temperature,
        }
        if system:
            payload["system"] = system
        if tools:
            payload["tools"] = self._to_anthropic_tools(tools)
        budget = float(timeout) if timeout else PROVIDER_TIMEOUT
        async with httpx.AsyncClient(timeout=budget) as client:
            r = await client.post(
                f"{self.base_url}/messages",
                json=payload,
                headers=self._headers(),
            )
            r.raise_for_status()
            data = r.json()
        content = data.get("content") or []
        text = "".join(
            b.get("text", "") for b in content if b.get("type") == "text"
        )
        # tool_use blocks -> OpenAI-style tool_calls the orchestrator
        # already understands.
        tool_calls = [
            {
                "id": b.get("id"),
                "type": "function",
                "function": {
                    "name": b.get("name"),
                    "arguments": json.dumps(b.get("input") or {}),
                },
            }
            for b in content
            if b.get("type") == "tool_use"
        ]
        usage = data.get("usage") or {}
        return ProviderResult(
            text=text,
            provider=self.name,
            model=payload["model"],
            tokens_in=usage.get("input_tokens", 0),
            tokens_out=usage.get("output_tokens", 0),
            meta={"tool_calls": tool_calls, "stop_reason": data.get("stop_reason")},
        )

    async def stream(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.4,
        max_tokens: int = 2048,
        timeout: float | None = None,
        **_: Any,
    ):
        """Native Anthropic SSE — `content_block_delta` text chunks."""
        self._require_key()
        system, rest = self._split_system(messages)
        payload: dict[str, Any] = {
            "model": model or self.default_model,
            "messages": rest,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": True,
        }
        if system:
            payload["system"] = system
        budget = float(timeout) if timeout else PROVIDER_TIMEOUT
        async with httpx.AsyncClient(timeout=budget) as client:
            async with client.stream(
                "POST", f"{self.base_url}/messages",
                json=payload, headers=self._headers(),
            ) as r:
                r.raise_for_status()
                async for line in r.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    try:
                        chunk = json.loads(line[5:].strip())
                    except ValueError:
                        continue
                    if chunk.get("type") == "content_block_delta":
                        delta = chunk.get("delta") or {}
                        if delta.get("type") == "text_delta" and delta.get("text"):
                            yield delta["text"]
                    elif chunk.get("type") == "message_stop":
                        break


class OfflineFallbackProvider(BaseProvider):
    """Deterministic, clearly-labeled offline replies.

    Keeps the platform usable (greetings, status, guidance) when no model
    server exists. It is NOT a language model and never pretends to be one.
    """

    name = "offline_fallback"

    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        tools: list[dict] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
        timeout: float | None = None,  # unused — local, instant
    ) -> ProviderResult:
        last_user = next(
            (m["content"] for m in reversed(messages) if m.get("role") == "user"), ""
        ).lower()

        if any(w in last_user for w in ("hello", "hi ", "assalam", "salam", "hey")):
            text = (
                "Wa alaikum assalam! I am Jarvis. Aan AI model connected nahi hai "
                "(Ollama install karein ya cloud key set karein), lekin platform ke "
                "sab modules kaam kar rahe hain. Bataiye kis module mein madad chahiye?"
            )
        elif any(w in last_user for w in ("status", "system", "health")):
            text = (
                "System status: backend active, database connected. "
                "AI inference: offline fallback (no model server detected). "
                "Run `ollama serve` and set OLLAMA_MODEL to enable local AI."
            )
        elif any(w in last_user for w in ("help", "kya kar", "what can you")):
            text = (
                "Main abhi offline fallback mode mein hoon. Available modules: "
                "Tasks & Projects, CRM, HR, Finance, Inventory, Documents, "
                "Workflows, Billing, Security. AI commands ke liye Ollama ya cloud "
                "provider connect karein (Settings → AI Providers)."
            )
        else:
            text = (
                "[Offline fallback — no AI model connected] "
                "Aapka paigham mil gaya lekin iska jawab dene ke liye koi model "
                "available nahi. Ollama install karein (`ollama pull qwen2.5:3b`) "
                "ya Settings > AI Providers mein cloud key add karein. "
                "Phir main poori tarah se kaam karunga."
            )
        return ProviderResult(
            text=text, provider=self.name, model=None, fallback=True,
            error="no_model_server",
        )

    async def stream(
        self,
        messages: list[dict[str, str]],
        **kwargs: Any,
    ):
        """Offline reply delivered word-by-word (honest: not a model)."""
        result = await self.complete(messages, **kwargs)
        for word in result.text.split(" "):
            yield word + " "
            await asyncio.sleep(0.01)


# ------------------------------------------------------------------ factory
def get_provider(name: str | None = None) -> BaseProvider:
    requested = (name or settings.default_ai_provider or "ollama").lower()
    if requested == "ollama":
        return OllamaProvider()
    if requested == "gemini":
        return GeminiProvider()
    if requested == "anthropic":
        return AnthropicProvider()
    if requested in ("openai_compat", "openai", "cloud"):
        return OpenAICompatProvider()
    if requested == "offline" or requested == "echo":
        return OfflineFallbackProvider()
    return OllamaProvider()


async def complete_with_fallback(
    messages: list[dict[str, str]],
    *,
    provider: str | None = None,
    **kwargs: Any,
) -> ProviderResult:
    """Try the requested provider; on failure walk the honest chain:
    cloud (Gemini/Anthropic) -> local Ollama -> deterministic offline fallback.

    The Ollama middle hop only runs when the cloud provider was actually
    configured (real key) — an unconfigured/absent key goes straight to
    offline so nothing ever stalls on a server that was not asked for.
    """
    cloud_keys = {
        "gemini": settings.gemini_api_key,
        "anthropic": settings.anthropic_api_key,
    }
    primary = get_provider(provider)
    try:
        return await primary.complete(messages, **kwargs)
    except (httpx.HTTPError, httpx.HTTPStatusError, RuntimeError, asyncio.TimeoutError, OSError) as exc:
        logger.warning("Provider %s failed (%s) — using offline fallback", primary.name, exc)
        if primary.name in cloud_keys and cloud_keys[primary.name]:
            try:
                local = await OllamaProvider().complete(messages, **kwargs)
                local.meta = {
                    **(local.meta or {}),
                    "fallback_from": primary.name,
                    f"{primary.name}_error": f"{type(exc).__name__}: {exc}",
                }
                logger.warning(
                    "%s unavailable — answer served by local Ollama",
                    primary.name.capitalize(),
                )
                return local
            except (httpx.HTTPError, httpx.HTTPStatusError, RuntimeError,
                    asyncio.TimeoutError, OSError) as exc2:
                logger.warning("Ollama fallback also failed (%s)", exc2)
        fb = await OfflineFallbackProvider().complete(messages, **kwargs)
        fb.error = f"{primary.name}: {type(exc).__name__}: {exc}"
        return fb

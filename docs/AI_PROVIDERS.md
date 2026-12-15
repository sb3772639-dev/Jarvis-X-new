# AI Providers — JARVIS X

> **Chain:** `gemini` (cloud, ~2s) → `ollama` (local, free) → `offline`
> (deterministic, clearly labeled). **Kabhi khali/jhootha jawab nahi** —
> har result par `provider` + `fallback` flag hota hai.

---

## Providers

| Provider | Kya hai | Config | Speed (is machine par) |
|---|---|---|---|
| **`gemini`** | Google Gemini — official **OpenAI-compatible** endpoint (`generativelanguage.googleapis.com/v1beta/openai`) | `GEMINI_API_KEY` (AI Studio key) | **~2 sec** ✅ |
| **`ollama`** | Local free model (`qwen2.5:3b`) — default jab tak cloud key na ho | `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | 79–184 sec (CPU) |
| **`openai_compat`** | Koi bhi OpenAI-compatible service (OpenAI, OpenRouter, Groq…) | `OPENAI_API_KEY` + `OPENAI_BASE_URL` | varies |
| **`offline_fallback`** | Deterministic replies (greetings/status) — **language model NAHI**, hamesha labeled | hamesha available | 0 sec |

`DEFAULT_AI_PROVIDER` decide karta hai primary. Failure par chain chalti hai
(`complete_with_fallback`): gemini fail → **local Ollama** (agar key
configured ho) → **offline** (labeled + `error` field me wajah).

---

## Gemini setup (jo abhi chal raha hai)

1. [aistudio.google.com](https://aistudio.google.com) → **Get API key** →
   apni key banao (free tier).
2. `backend/.env`:

```env
DEFAULT_AI_PROVIDER=gemini
GEMINI_API_KEY=YOUR_KEY_HERE
# GEMINI_MODEL=gemini-3.5-flash-lite             # default (verified)
# GEMINI_FALLBACK_MODEL=gemini-flash-lite-latest  # auto-retry on 429/503
```

3. Backend restart → `/api/v1/health` me `"ai": {"provider": "gemini",
   "gemini": {"configured": true, ...}}`.

### Model choice (verified 2026-12, is account par)

| Model | Result |
|---|---|
| `gemini-3.5-flash-lite` | ✅ **200, ~2s, tool-calling ok** ← default |
| `gemini-flash-lite-latest` | ✅ 200, ~2-10s, tools ok ← 429/503 fallback |
| `gemini-3.1-flash-lite` | ✅ 200, ~2s |
| `gemini-flash-latest`, `gemini-3.5-flash` | ❌ 503 (high demand, temporary) |
| `gemini-2.5-flash`, `gemini-2.5-flash-lite` | ❌ 404 (no longer for new users) |

**Auto-retry:** `GeminiProvider` 429/500/502/503/504 par **ek baar**
fallback model par retry karta hai (meta me `retried_from` + `retry_reason`).
400 jaise real errors par **retry nahi** — honest fail.

---

## Kaise verify karein

```bash
# status:
curl http://localhost:8000/api/v1/health
# → "ai": {"provider": "gemini", "gemini": {"configured": true, "model": "gemini-3.5-flash-lite"}, "ollama": true}

# providers detail (auth chahiye):
curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/v1/ai/providers

# tests:
cd backend && .venv\Scripts\python.exe -m pytest tests/test_gemini.py -q
# → 12 passed
```

Health dashboard → **AI Brain** card + **Gemini (cloud)** row live
dikhata hai (configured/model).

---

## Honesly rules (yehi rehte hain)

- Key nahi → `configured: false` + hint — **kabhi fake "connected" nahi**.
- Gemini down → Ollama → offline; har hop **logged**, result par
  `fallback=True` + `error`/`meta.fallback_from`.
- Tests me `GEMINI_API_KEY` conftest se **clear** hota hai — real key
  kabhi test-network me nahi jaati.
- `.env` gitignored hai; key repo me **kabhi commit nahi hoti**.

---

## Known gaps

- **Streaming** nahi (ek hi JSON response).
- **Image/audio input** nahi — sirf text + tool calls.
- Gemini **free tier quotas** (RPM/TPM) Google ke hisaab se — 429 par
  retry + Ollama hop sambhal leta hai.
- Token usage `ProviderResult.tokens_in/out` me aata hai; dashboard
  billing me aggregate nahi (billing Stripe-based hai).

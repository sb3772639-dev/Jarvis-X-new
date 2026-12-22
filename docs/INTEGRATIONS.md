# Integrations — JARVIS X (honest status)

> Every entry below was verified by reading the code and the local
> `backend/.env` (values never printed). Status vocabulary:
> **PASS** (works as documented) · **FAIL** (code path exists but is broken)
> · **BLOCKED** (key/config missing) · **NOT IMPLEMENTED** (no code)
> · **PARTIAL** (works with documented limits).
>
> Nothing here is aspirational: if a key is not in `backend/.env`, the
> feature is marked BLOCKED even if the code for it is complete.

**Checked:** 2026-12-22 · runtime probes: Ollama `localhost:11434` **open**,
Redis `localhost:6379` **closed**, `backend/.env` contains
`DEFAULT_AI_PROVIDER=gemini`, `GEMINI_API_KEY` (set, 53 chars),
`SECRET_KEY`, `JWT_SECRET_KEY`, `COMPUTER_USE_ENABLED` — and nothing else.

## Summary

| # | Integration | Status | Evidence |
|---|---|---|---|
| 1 | Gemini (cloud AI) | PASS (configured) | `backend/.env` + `core/config.py` |
| 2 | Ollama (local AI) | PASS (server reachable) | `modules/ai/providers.py`, port probe |
| 3 | Offline AI fallback | PASS | `OfflineFallbackProvider` |
| 4 | WhatsApp — desktop deep-link flow | PASS | `desktop/whatsapp.py` |
| 5 | WhatsApp — backend Cloud API | BLOCKED (keys not configured) | `modules/whatsapp/__init__.py` |
| 6 | Email / SMTP | BLOCKED (SMTP_HOST empty) | `services/email.py` (outbox fallback PASS) |
| 7 | Stripe billing | BLOCKED (STRIPE_SECRET_KEY empty) | `api/v1/billing.py` |
| 8 | JazzCash / Easypaisa | BLOCKED (merchant creds empty) | `api/v1/billing.py` |
| 9 | OAuth catalog (Gmail/Calendar/Drive/Outlook/Slack …) | BLOCKED (client ids empty) | `api/v1/integrations.py` |
| 10 | Google OAuth **sign-in** | NOT IMPLEMENTED | no route in `api/v1/auth.py` |
| 11 | Google Places + Hunter.io | BLOCKED (keys empty) | `modules/outreach/__init__.py` |
| 12 | Shopify Admin API | BLOCKED (domain/token empty) | `modules/shopify/__init__.py` |
| 13 | Social publishing (FB/IG/X/LinkedIn) | BLOCKED (tokens empty) | `modules/social/__init__.py` |
| 14 | Trading broker (live orders) | BLOCKED (broker key empty; paper works) | `modules/trading/__init__.py` |
| 15 | Redis (rate limiting) | PARTIAL — not running here, per-process fallback | `core/ratelimit.py` + port probe |
| 16 | WebSocket live status | PASS | `core/ws.py`, `api/v1/ws.py`, `useLiveStatus.ts` |
| 17 | Workflow scheduler (60 s) | PASS | `main.py`, `core/scheduler.py` |
| 18 | Desktop agent pairing | PASS (needs `COMPUTER_USE_ENABLED=true`, set in `.env`) | `api/v1/agents.py` |
| 19 | YouTube upload (OAuth) | BLOCKED (Google OAuth client empty) | `modules/video/youtube.py` |
| 20 | MCP tool servers | PASS (per-server; requires configured server) | `modules/integrations/mcp_client.py` |

---

## 1. AI providers

### Gemini — **PASS (configured)**

- Settings: `gemini_api_key`, `gemini_base_url`
  (`generativelanguage.googleapis.com/…/openai`), `gemini_model =
  "gemini-3.5-flash-lite"`, `gemini_fallback_model = "gemini-flash-lite-latest"`
  (`backend/app/core/config.py`).
- `DEFAULT_AI_PROVIDER=gemini` is set in `backend/.env`, and
  `GEMINI_API_KEY` is present (53 characters — value not read/logged).
- `GET /api/v1/health` reports
  `ai.gemini.configured = bool(gemini_api_key)` and `ai.gemini.model`
  (`api/v1/health.py`) — so health shows `configured: true, model:
  gemini-3.5-flash-lite` on this machine.
- `GeminiProvider` (subclass of the OpenAI-compatible provider) retries
  once with the lite fallback model on HTTP 429/500/502/503/504 and records
  `retried_from` / `retry_reason` in result metadata.
- Key hygiene: the key is only read from settings and sent as an
  `Authorization: Bearer` header to Google. No log line contains it
  (verified by grep for logging of `api_key`/`token`/`password`).

### Ollama (local) — **PASS (server reachable)**

- Defaults: `ollama_base_url = http://localhost:11434`,
  `ollama_model = qwen2.5:3b`, `default_ai_provider = ollama`
  (`core/config.py`).
- Runtime probe this session: **port 11434 open** → `GET /api/version`
  reachable, so `OllamaProvider.healthy()` returns True.
- `resolve_model()` picks an actually-installed model (same family, then
  first installed) instead of failing; `keep_alive: 30m`, `num_ctx: 4096`,
  `repeat_penalty: 1.15` are set per request.
- Timeout: 120 s per call (`PROVIDER_TIMEOUT`), 4 s connect.

### Offline fallback — **PASS**

- `complete_with_fallback()` walks: requested provider → (Gemini only,
  and only if a real key exists) local Ollama → deterministic offline
  reply. On failure it logs exactly
  `Provider %s failed (%s) — using offline fallback`
  (`modules/ai/providers.py`).
- `OfflineFallbackProvider` returns clearly-labelled canned replies
  (`"[Offline fallback — no AI model connected] …"`), `fallback=True`,
  `error="no_model_server"` — it never pretends to be a model.

## 2. WhatsApp

Two independent implementations exist. Both are approval-gated; neither
ever claims a send that did not happen.

### 2a. Desktop voice flow (official deep links) — **PASS**

`desktop/whatsapp.py` (documented in `docs/WHATSAPP.md`):

1. **Contact lookup** — `contacts.json` + Windows People store (+ optional
   WhatsApp Web IndexedDB read, local & read-only). 0 matches → honest
   "not found" + save hint; 2+ matches → asks which one.
2. **Draft + readback** — the message is read back:
   `Draft for <name>: '<text>'. Say 'bhej do' to send, or 'mat bhejo' to cancel.`
3. **Approval** — default DENY; an explicit approve phrase (`bhej do`,
   `send it`, …) or `--approve` is required. Approval state expires after
   180 s (`APPROVAL_TTL_S`). A user-configured trusted-contact rule
   (`whatsapp_rules.json` → `auto_send: true`) skips the question — that
   rule is created by the user, not by the agent.
4. **Send** — **official deep link only**: `whatsapp://send?phone=…&text=…`
   with fallback to `https://wa.me/…`. No auth bypass, no scraping of the
   WhatsApp session for sending.
5. **Verify** — waits for a visible WhatsApp window (8 s), focuses it and
   presses Enter; only then is it reported as sent. If no window/focus →
   FAIL and the message is saved to `pending_messages.json` for a later
   approval-gated retry.
6. **Duplicate block** — SHA-256 of `phone\0text` inside a **15-minute
   window** (`DEDUPE_WINDOW_S = 900`, `sent_log.json`, capped at 200 rows);
   a duplicate returns `duplicate — … dobara nahi bheja` and is not sent.

Honesty limits stated in code: a "sent" result means *window found + Enter
pressed* — delivery ticks are WhatsApp's own, never claimed.

### 2b. Backend Meta WhatsApp Business Cloud API — **BLOCKED (keys not configured)**

- `modules/whatsapp/__init__.py` calls
  `graph.facebook.com/{version}/{phone_number_id}/messages`.
- `WHATSAPP_ACCESS_TOKEN` / `WHATSAPP_PHONE_NUMBER_ID` are **not** in
  `backend/.env` → `status()` returns `configured: false /
  not_configured`, and `send_message()` returns
  `{"status": "not_configured"}` without calling the API.
- Agent path: `whatsapp_send` tool → Approval row → on approval the
  executor either sends (if keys exist) or reports
  `whatsapp_not_configured (keys missing — nothing was sent)`
  (`api/v1/agents.py::_execute_approved`).
- Documented gaps (`docs/WHATSAPP.md`): text only, no media, no groups,
  no inbound webhook, 24 h session-window/template limitation.

## 3. Email / SMTP — **BLOCKED (SMTP_HOST empty)**, outbox fallback **PASS**

- `services/email.py`: with `smtp_host` set it sends via SMTP+STARTTLS and
  records `sent`; without it the row is stored as
  `not_sent_no_smtp` with error `"SMTP_HOST not configured — message
  stored, NOT sent."`
- `backend/.env` has no SMTP_* keys → every send is honestly recorded as
  not-sent. The approval executor mirrors this:
  `stored_in_outbox (SMTP not configured — nothing was sent)`
  (`api/v1/agents.py`).
- Setup instructions: `docs/KEY_SETUP.md` (Priority 3).

## 4. Payments — **BLOCKED (no keys configured)**

`api/v1/billing.py` returns explicit `status: "not_configured"` payloads
(no payment attempted) when:

| Provider | Missing env | Result |
|---|---|---|
| Stripe | `STRIPE_SECRET_KEY`, `STRIPE_PRICE_ID_*` | `not_configured` + `required_env` list |
| JazzCash | `JAZZCASH_MERCHANT_ID/PASSWORD/INTEGRATOR_ID` | `not_configured` |
| Easypaisa | `EASYPAISA_MERCHANT_ID/PASSWORD` | `not_configured` |

None of these keys are present in `backend/.env`. Webhook verification
(`STRIPE_WEBHOOK_SECRET`) is likewise unconfigured. Status: **BLOCKED**.

## 5. OAuth & the integrations catalog — **BLOCKED (client ids empty)**

- `api/v1/integrations.py` ships a real catalog (Gmail, Google Calendar,
  Google Drive, Outlook/365, Slack, Dropbox, Discord, Shopify, WordPress,
  HubSpot, Xero, Jira, webhooks, MCP) with official scopes.
- `_provider_configured()` requires `GOOGLE_CLIENT_ID/SECRET`,
  `MS_CLIENT_ID/SECRET`, `SLACK_CLIENT_ID/SECRET` — **all empty** in
  `backend/.env`, so every OAuth provider reports `not_configured` and
  `connect` refuses with "OAuth console credentials missing".
- Credentials that do get stored go through the Fernet vault
  (`core/security.py::encrypt_secret`), never to the frontend.
- **Google/Microsoft/Slack *sign-in*:** NOT IMPLEMENTED — `api/v1/auth.py`
  has register/login/MFA/refresh/logout/invites only; there is no OAuth
  login route.

## 6. Client finder: Google Places + Hunter.io — **BLOCKED (keys empty)**

`modules/outreach/__init__.py` exposes `status()` with per-provider
`configured` flags; both `google_places_api_key` and `hunter_api_key` are
empty in `.env`, and the code returns `not_configured` (with the exact
hint) instead of calling the APIs. Setup: `docs/KEY_SETUP.md` Priority 5.

## 7. Shopify — **BLOCKED (domain/token empty)**

`modules/shopify/__init__.py`: official Admin API
(`{domain}/admin/api/2024-10/…` + `X-Shopify-Access-Token`). Missing
`SHOPIFY_STORE_DOMAIN` / `SHOPIFY_ADMIN_TOKEN` → `admin_call()` returns
`{"status": "not_configured"}` and nothing is faked. Docs: `docs/SHOPIFY.md`.

## 8. Social media publishing — **BLOCKED (tokens empty)**

`modules/social/__init__.py` supports Facebook Pages, Instagram, X
(API v2) and LinkedIn; `platform_status()` reports `configured: false`
per platform while `FACEBOOK_PAGE_TOKEN`, `INSTAGRAM_ACCESS_TOKEN`,
`X_BEARER_TOKEN` and `LINKEDIN_ACCESS_TOKEN` are absent from `.env`. Aggregate publish status collapses to
`not_configured` — never `published`. Scheduled publishing also checks the
emergency stop before firing. Docs: `docs/SOCIAL_MEDIA.md`
(module: `backend/app/modules/social/`, API `api/v1/social.py`).

## 9. Trading — **paper PASS / live BLOCKED**

`modules/trading/__init__.py`: paper fills are simulated and work without
keys; live orders require `risk.live_trading_enabled` **and**
`account.live_authorized`, and `BROKER_API_KEY/SECRET` are empty in
`.env` → live orders are honestly refused ("live trading disabled in risk
limits (paper only)" / "live mode not authorized"). Docs: `docs/TRADING.md`
(module: `backend/app/modules/trading/`, API `api/v1/trading.py`).

## 10. Redis — **PARTIAL (not running in this environment)**

- Used for rate limiting only (`core/ratelimit.py`): an atomic Lua
  sliding window (`ZREMRANGEBYSCORE`/`ZADD`/`PEXPIRE`) keyed
  `jarvis:ratelimit:<scope>:<ip>:<user>`.
- Runtime probe: **port 6379 closed** → the code path logs once
  `Redis rate limiter unavailable; using per-process limits: <error>`
  and falls back to an in-process sliding window (thread-locked dict of
  deques). Development stays usable; **production hard-fails** with
  HTTP 503 `rate-limiter-unavailable` instead of silently weakening
  limits (`main.py::_validate_production_settings` also rejects an empty
  `REDIS_URL`).
- Nothing else in the codebase uses Redis (no cache layer) — verified by
  grep: `redis` appears only in `core/ratelimit.py` + config.

## 11. WebSocket live status — **PASS**

- Server: `core/ws.py` `LiveHub` (org-keyed socket sets,
  `ws_broadcast(org, event, **data)`, dead sockets dropped on failed
  send) + `api/v1/ws.py` `/ws` endpoint. Auth: access token in
  `?token=` (browsers cannot set headers); invalid/expired token → close
  `4401`. Protocol: `hello`/`pong`/`notification` + arbitrary broadcasts;
  client frames other than `ping` are ignored.
- Frontend: `frontend/src/lib/useLiveStatus.ts` connects to
  `{API_BASE as ws} /ws?token=…`, auto-reconnects with backoff
  1 s → 15 s, re-reads the token each attempt. Used by
  `dashboard/page.tsx` and `dashboard/health/page.tsx`.
- Cross-org isolation is by construction: broadcast targets one org's
  socket set only.

## 12. Workflow scheduler — **PASS**

- `main.py` lifespan starts `app.core.scheduler.scheduler_loop` when
  `scheduler_enabled` (default **true**).
- Tick interval: `scheduler_interval_sec = 60` seconds (min 5 enforced in
  the loop) — logs `workflow scheduler started (every 60s)`.
- Per tick: `scheduler_max_runs_per_tick = 10` safety cap; daily summary
  at `daily_summary_hour = 9`; each run re-checks the org's emergency
  stop (`workflow %s skipped: emergency stop active`) and approvals/audit
  like a manual run. Trigger types: `manual | schedule (interval_minutes)
  | event`.

## 13. Desktop agent pairing — **PASS** (feature-flag on)

- `POST /api/v1/agents/desktop-token` (permission `computer.use`):
  issues a signed `type=desktop` JWT scoped to the caller's org, valid
  **30 days**, and writes an `agent.desktop_token.issue` audit row.
  Returns 409 `computer-use-disabled` unless `COMPUTER_USE_ENABLED=true`
  — which **is** set in this machine's `backend/.env`.
- `POST /api/v1/agents/desktop/pair`: handshake with the token
  (`X-Agent-Token`), verifies the org exists, audits
  `agent.desktop.pair`, returns `poll_seconds: 5`.
- `GET /agents/desktop-jobs`: approved `computer_control` jobs for the
  desktop agent to execute; results are posted back and audited.
- The legacy deployment-wide `DESKTOP_AGENT_TOKEN` + `X-Org-Id` header is
  still accepted (`_desktop_org_from_request`); the signed org-scoped
  token is the primary path.

## 14. YouTube upload — **BLOCKED (Google OAuth client empty)**

`modules/video/youtube.py` implements the real OAuth2 + resumable upload
flow but `configured()` requires `GOOGLE_CLIENT_ID/SECRET`, which are not
set. Docs: `docs/VIDEO_AUTOMATION.md` (module `backend/app/modules/video/`,
API `api/v1/video.py`).

## 15. MCP tool servers — **PASS (per server, after approval)**

`modules/integrations/mcp_client.py` + `/api/v1/integrations/mcp*`:
register → probe → allow-list of tools → calls run only after an
`mcp_tool` approval, re-check emergency stop, and the tool result is
wrapped as untrusted text (`injection_guard.wrap_untrusted`).

## 16. Department modules (see their own docs)

| Department | Module path | API | Doc |
|---|---|---|---|
| Social media | `backend/app/modules/social/` | `api/v1/social.py` | `docs/SOCIAL_MEDIA.md` |
| Trading | `backend/app/modules/trading/` | `api/v1/trading.py` | `docs/TRADING.md` |
| Dropshipping | `backend/app/modules/dropship/` | `api/v1/dropship.py` | `docs/DROPSHIPPING.md` |
| Outreach / client finder | `backend/app/modules/outreach/` | `api/v1/outreach.py` | `docs/OUTREACH.md` |
| Video automation | `backend/app/modules/video/` | `api/v1/video.py` | `docs/VIDEO_AUTOMATION.md` |
| Shopify | `backend/app/modules/shopify/` | via dropship/inventory | `docs/SHOPIFY.md` |
| AI providers | `backend/app/modules/ai/` | `api/v1/ai.py` | `docs/AI_PROVIDERS.md` |

All five module paths exist on disk (verified by glob). Their external
dependencies are covered by the BLOCKED rows above (broker key, social
tokens, Shopify keys, SMTP/Places/Hunter keys).

---

## Could not be verified in this session

- Whether the Gemini key **works** end-to-end (only its presence and the
  health `configured` flag were verified — no live completion call was
  made from here).
- Whether a Redis server is ever started by another service (only the
  port probe: closed now).
- Live behaviour against Meta/Stripe/Shopify/Hunter/Places APIs — all
  BLOCKED, so untestable without keys.
- `docs/KEY_SETUP.md` states "all keys not_configured" and
  `DEFAULT_AI_PROVIDER=offline` (dated 2026-12-21); the current
  `backend/.env` has since set `GEMINI_API_KEY` and
  `DEFAULT_AI_PROVIDER=gemini` — the doc is stale on those two lines.

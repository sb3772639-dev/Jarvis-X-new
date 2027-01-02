# JARVIS X — Feature Inventory (per-feature)

Audit date: 2026-12-20 (Part 1 of 4). Method: full source read of
`frontend/src`, `backend/app` (24 routers, 15 module dirs, 58 tables),
`desktop/` (voice.py, agent.py), docs, and a fresh baseline test run —
**not** a claim that every live workflow passed.

**Status vocabulary (only these):**
`PASS` = implemented + verified (test or live proof) · `FAIL` = present
but broken · `BLOCKED` = needs credentials/approval/hardware ·
`NOT IMPLEMENTED` = absent · `PARTIAL` = some paths work, some don't.

Honesty notes:
- Test baseline re-run this session: **375 passed** (10m58s) at commit
  `5283dfc`, then +23 new Phase 2/3 tests (see Tests section).
- Self-test prints **8 checks** (older docs said "6/6" — corrected).
- Department-level table from the earlier audit is superseded by the
  per-feature table below; no percentages are asserted anywhere.

---

## 1. Identity, org, security

| Feature | FE | BE | DB | API | Agent | Integration | UI | Test | Status | Remaining work |
|---|---|---|---|---|---|---|---|---|---|---|
| Register / login / sessions | P | P | users, user_sessions | 10 `/auth` | — | — | P | 7 | PASS | OAuth login absent (NOT IMPLEMENTED) |
| MFA (TOTP) | P | P | users | setup/enable/disable/verify | — | — | P | 7 | PASS | — |
| JWT refresh/rotation + desktop re-pair | P | P | user_sessions | refresh, `/agents/token` | — | — | P | PASS | live verified 2026-12-19 (64-char keys) | — |
| Invite accept | P | P | users | invite-info, accept-invite | — | — | P (`/invite` page) | 9 | PASS | SMTP absent → invite shared as link only (#5) |
| Orgs / multi-tenant / departments | P | P | organizations, memberships, departments | 15 `/orgs` | company_overview | — | P | 11 | PASS | department-scoped perms not differentiated |
| RBAC (5 roles, 51 permissions) | P | P | — | used everywhere | — | — | P | 6 | PASS | no row-level ACL beyond org scoping |
| Audit log | P | P | audit_logs | 3 `/security` | audit_tail | — | P | 6 | PASS | export/retention policy absent |
| E-stop + approvals | P | P | approvals, emergency_stops | 6 `/agents` | risk-gated tools | desktop token | P | 17 | PASS | cancellation edge cases partly covered |
| Operating modes (research/assisted/authorized) | P | P | organizations.mode | 2 `/orgs/mode` | gates orchestrator | — | P | 6 | PASS | — |
| Secrets at rest (Fernet) + injection guard | — | P | — | — | chat path | — | — | 6 | PASS | prod secret validation warning-only (main.py:170) |
| Rate limiting (Redis sliding window) | — | P | — | — | — | redis_url | — | 6 | PARTIAL | Redis = limiter only, no cache/queue; dev fallback |

## 2. AI / agents / memory

| Feature | FE | BE | DB | API | Agent | Integration | UI | Test | Status | Remaining work |
|---|---|---|---|---|---|---|---|---|---|---|
| AI chat + SSE streaming | P | P | conversations, messages | `/ai` chat, chat/stream | 15 agents | Ollama/Gemini/OpenAI-compat | P | 39 | PASS | tools NOT on stream path (KNOWN_GAPS #31) |
| Provider chain + offline fallback | — | P | — | `/ai/providers` | provider chain | gemini/anthropic keys (openai absent in .env) | — | 35 | PASS | `AnthropicProvider` implemented (official Messages API, 14 tests); live calls need `ANTHROPIC_API_KEY` (absent → honest not_configured) |
| Memory (key/value + **semantic recall**) | P | P | memory_entries (+embedding) | `/ai/memory`×4 (`GET /memory/recall`) | record_memory embeds via Gemini `gemini-embedding-001` | Gemini embeddings (live PASS 2026-12-30) | P (recall card) | 23 | PASS | keyword fallback when embeddings unavailable; relevance floor 0.6 drops gibberish |
| Agents / orchestrator (15 agents, 27 tools + MCP) | P | P | agent_runs, approvals | 15 `/agents` | orchestrator.py 2378 lines | MCP dynamic tools | P | ~40 | PASS | single sequential loop; no dependency graph/concurrency limits |
| Command registry (keyword, no-LLM fast path) | — | P | — | — | TOOLS registry | — | — | covered in voice tests | PASS | simple=local, complex=LLM wired in voice loop |
| Workflow scheduler | P | P | workflows | run/toggle | runs agent per step | — | P | 15+13 | PASS | in-process asyncio (60s tick) now backed by the **durable job queue** (DB rows survive restart, retries+backoff, idempotency); still single-process — no distributed workers; 4 event triggers only |
| Durable job queue / worker | P | P | job_queue | `GET /work/job-queue` | workflow.run handler | DB-backed (no Celery needed) | P (queue card on Workflows page) | 13 | PASS | in-process worker (scheduler drains it), at-least-once semantics, single machine; distributed workers = not planned |

## 3. Work / business departments

| Feature | FE | BE | DB | API | Agent | Integration | UI | Test | Status | Remaining work |
|---|---|---|---|---|---|---|---|---|---|---|
| Tasks / projects / workflows CRUD | P (create + project CRUD edit/delete) | P | projects, tasks, workflows | 14 `/work` | list/create_task | — | P | 26 | PARTIAL | no deps/retries/verification engine; visual builder = raw JSON; FE task edit/delete thin |
| CRM (leads/customers/deals) | P | P | leads, customers, deals | 13 `/crm` | crm_summary, list_leads | event workflows | P (DataTable create-only) | 6 | PARTIAL | logic in router (no service layer); FE edit/delete incomplete |
| Outreach / client finder | P | P | leads | 6 `/outreach` | find_clients, draft_followup | **Hunter/Places/SMTP keys absent** | P | ~8 | BLOCKED | finder → `not_configured`; follow-up = reminder only (no mail) |
| Social publishing + scheduler | P | P | social_posts | 8 `/social` | create_social_post | **FB/IG/X/LI tokens absent** | P | 55 | BLOCKED | publish/analytics `not_configured` w/o keys; IG/LI scopes limited |
| Trading (paper) | P | P | 8 trading tables | 21 `/trading` | trading_status | Yahoo (free) / broker keys absent | P | 32 | PARTIAL | paper PASS; live = BLOCKED (keys); Yahoo fail → **labeled demo candles** (data.py:122) |
| Dropshipping research | P | P | drop_* 4 tables | 24 `/dropship` | dropship_status | DummyJSON | P | 33 | PARTIAL | research = **demo catalog, source=demo always** (dropship:19) |
| Shopify sync | P | P | drop_products, orders | 5 | — | **shopify keys absent** | P | 33 | BLOCKED | `not_configured`; no inbound webhook |
| Inventory | P | P | products, stock_movements | 6 `/inventory` | list_products | — | P (create-only) | 6 | PARTIAL | no store sync; FE edit thin |
| Finance (invoices/quotations) | P | P | invoices, quotations | 8 `/finance` | financial_summary | — | P (create-only) | 6 | PARTIAL | no accounting/GL; FE edit thin |
| HR (**no payroll anywhere**) | P | P | employees, attendance, leave, candidates | 13 `/hr` | hr_summary | — | P | 6 | PARTIAL | payroll = NOT IMPLEMENTED (grep 0 hits); FE edit thin |
| Documents + meetings + **File Room** | P | P | documents, document_folders, document_versions, document_folder_shares, meeting_notes | 21 `/documents` endpoints (fs browser, versions, shares, meetings) | list/search_documents + **list_folders/read_document** (agent tools, share-aware) | local PDF/Office extract + **openpyxl** (sheet preview/export) + OCR (engine pending) | P | 6 | PASS | scan = magic-byte only (no AV engine); previews bounded 5×200×50; folder delete promotes files to root; content search covers name+text+sheet cells; upload auto-categorize = keyword heuristic (only when category left general); same-name re-upload = version bump (append-only history); folder sharing = first share restricts, admin/owner bypass, agent tools honour ACL; host file browser replaces the blocked native dialog |
| Jobs tracker + AI score | P | P | job_tracker | 5 `/jobs` | draft_job_reply | LLM | P | 9 | PASS | no external job sources / auto-apply |
| Billing / licenses / tickets | P | P | plans…ticket_replies | 15 `/billing` | — | **Stripe/JazzCash/Easypaisa absent** | P | 10 | BLOCKED | checkout `not_configured`; JazzCash/EasyPaisa = redirect+hash, no return verify |
| Email (outbound) | — | P | outbox_messages | approval-gated only | send_email tool | **SMTP absent** | — | indirect | BLOCKED | saved as `not_sent_no_smtp` |
| Marketing / campaigns | **—** | **—** | — | 0 | — | — | — | — | NOT IMPLEMENTED | would build on social + outreach |
| In-app notifications + WS | P | P | notifications | 3 + `/ws` | triggers from e-stop/approvals | — | P | 14 | PASS | no email/push channel |
| Uptime monitors + daily summary | P | P | site_monitors, checks, daily_summary_logs | 5 `/monitors` | — | HTTP probes | P | 10 | PASS | runs even during e-stop (documented); no external alerts |
| Video render (script→TTS→slides→ffmpeg) | P | P | video_jobs | 8 `/video` | video agent | edge-tts/SAPI, ffmpeg | P | 19 | PARTIAL | jobs = in-process `_TASKS`, lost on restart; ffmpeg required |
| YouTube **upload** (OAuth + resumable) | P (dedicated `/dashboard/youtube` page + nav) | P | integration_connections | 3 `/video/youtube` | video agent | **google_client_id/secret absent** | P | 19+4 | BLOCKED | flow coded, keys missing; page shows honest not-configured state + upload queue; callback redirect → `/dashboard/youtube` (2027-01-02); no analytics/scheduling |

## 4. Integrations

| Feature | FE | BE | DB | API | Agent | Integration | UI | Test | Status | Remaining work |
|---|---|---|---|---|---|---|---|---|---|---|
| Integrations catalog (14 providers) | P | P | integration_connections | 12 `/integrations` | MCP tools | google/ms/slack OAuth | P | **0** | PARTIAL | authorize-URL only for 3 providers; **no token-exchange endpoint anywhere** (grep `grant_type`=0); 7 providers `env:[]`; zero tests |
| Remote MCP servers | P | P | mcp_servers, mcp_tools | 6 | dynamic tools | Streamable HTTP **+ local stdio** | P | 19 | PASS | stdio register/probe/allowlist/activate E2E with real subprocess (2026-12-30); OAuth/prompts/resources unsupported; per-call approval unchanged |
| Browser automation | P | P | — | 4 `/browser` | web_fetch | Playwright | P | 12 | PARTIAL | read-only (open/extract/screenshot); no click/type/nav |
| Desktop agent (23 actions, pairing) | P | P | approvals, user_sessions | 6 `/agents` | computer_control (approval-gated) | desktop token | P | 19 | PASS* | *23 actions + pairing live-verified earlier; server-side pairing E2E test still absent (KNOWN_GAPS #9); no GUI/OCR |

## 5. Voice (desktop) — Phase 2 shipped this part

| Feature | FE | BE | DB | API | Agent | Integration | UI | Test | Status | Remaining work |
|---|---|---|---|---|---|---|---|---|---|---|
| Wake word "Hey Jarvis" (openwakeword) + soft-wake STT path | — | entry `/agents/voice-command` | — | 1 | local first | — | voice page static | 44 | PASS | physical mic E2E needs user |
| Push-to-talk F8, mute Ctrl+Alt+M, estop Ctrl+Alt+T, tray | — | — | — | — | local | keyboard/pystray | tray icons | 44 | PASS | hotkeys re-run green this session |
| Mic gain (config, +20dB, limiter) + mic device selection | — | — | voice_config.json | — | — | PyAudio | `--list-mics` CLI | 44 | PASS | selection honored in open_mic; live device switch = user test |
| VAD / adaptive endpoint (fluent 1s, paused 3-5s, pre-wake 5s) | — | — | endpoint_* keys | — | — | — | — | 12 | PASS (unit) | live feel test = user |
| STT: Google cascade → **offline vosk fallback** (en-IN model installed) | — | — | — | — | — | network/offline | — | 12 | PASS (unit) | offline model en-only (Urdu offline = NOT IMPLEMENTED) |
| TTS engine v2 (persistent SAPI: rate/volume/**voice** selection, VOICE cmd) | — | — | voice_settings.json | — | — | PowerShell | — | 44 | PASS | legacy fallback intact |
| **Instant ack** "Samajh gaya. Main kaam shuru kar raha hoon." + **background dispatch** (mic stays alive) | — | — | — | — | local→server thread | — | — | 12 | PASS (unit) | live latency = below |
| Latency instrumentation (`latency:` log vs targets) | — | — | voice.log | — | — | — | — | 12 | PASS (unit) | live numbers in report |
| Keyword/registry instant commands vs LLM dispatch | — | P | — | — | TOOLS | — | — | 44 | PASS | — |
| Roman Urdu / Urdu / English replies (`_say_lang`) | — | P | — | — | — | — | — | 4 | PASS | — |
| Echo guard (drain while speaking, length-based) | — | — | — | — | — | — | — | 44 | PASS (unit) | live echo test = user |

## 6. YouTube + WhatsApp voice control — Phase 3 shipped this part

| Feature | FE | BE | DB | API | Agent | Integration | UI | Test | Status | Remaining work |
|---|---|---|---|---|---|---|---|---|---|---|
| YouTube open/search/select/play (STEP 1, live PASS 2026-12-19) | — | — | — | — | local | yt-dlp | — | 1+live | PASS | — |
| Playback control: pause/resume/next/prev/volume/mute/stop (media keys) | — | — | — | — | local | VK_MEDIA_* | — | 12 | PASS (unit) | live key test = report below |
| Playback **verification** (winrt media session → window+pycaw → honest fail) | — | — | — | — | — | winrt/pycaw | — | 12 | PARTIAL | winrt session may not see browser; fallback honest-labeled |
| WhatsApp flow: contact lookup (0=ask add, 2+=ask which) | — | — | contacts.json | — | local | — | — | 14 | PASS (unit+live) | sources: contacts.json + Windows People + **WhatsApp Web local import** (2026-12-21: 99 loaded); voice se save: "contact save karo <naam> <number>" |
| WhatsApp Web **contact import** (apne laptop ka local read-only session scan, no auth bypass) | — | — | contacts.json | — | local | Chrome IndexedDB | — | 1 | PASS (live: 57 named) | names = pushname/saved-name only; jo naam na mile voice-se-save karo |
| Draft + **speak-back readback** + approval (default DENY, TTL 3min) | — | — | state | — | local | — | — | 11 | PASS (unit) | voice-turn approval live = user |
| Send via **official deep link only** (whatsapp:// → wa.me fallback), focus+Enter | — | — | — | — | local | WhatsApp desktop | — | 14 | PASS (unit+live) | live send PASS 2026-12-21 (owner +923181026110, window+Enter verified) |
| Name-based send: "<naam> ko message karo <text>" (bina whatsapp keyword) | — | — | — | — | local | — | — | 4 | PASS (unit) | gate = naam contacts me hona chahiye, warna save-phrase reply |
| Status verify (window found + Enter sent → honest label; else FAIL+pending) | — | — | — | — | — | — | — | 11 | PASS (unit) | delivery ticks = WhatsApp UI only (honest) |
| Duplicate-send block (15 min, sha256) | — | — | sent_log.json | — | — | — | — | 11 | PASS (unit) | — |
| Failed-message recovery (pending_messages.json + "whatsapp retry") | — | — | pending | — | — | — | — | 11 | PASS (unit) | — |
| Allowlist / pre-approved trusted rules (default OFF) | — | — | whatsapp_rules.json | — | — | — | — | 11 | PASS (unit) | user configures |
| Backend WhatsApp **Cloud API** (Meta) tool + approval action | P (dedicated `/dashboard/whatsapp` page + nav) | P | approval row only | via tool only | whatsapp_send | **token absent** | P (status/pending/audit display) | 15+5 | BLOCKED | outbound text only; no webhook/inbound, no delivery-status, no media; page never sends — approvals only (2027-01-02) |
| No WhatsApp policy/auth bypass | — | — | — | — | — | — | — | 11 | PASS | deep-link only, by design |

## 7. Frontend (31 routes audited)

| Area | Status | Remaining work |
|---|---|---|
| Routing/auth guard/layout (33 pages incl. auth) | PASS | — |
| API client layer | PASS | — |
| **Frontend tests** | **PASS** | 58 vitest tests across 9 files (2027-01-02) + Playwright E2E 3/3 (`npm run test:e2e`, separate script) |
| Accept-invite page | PASS | `/invite` page + invite-info endpoint (2026-12-30); 5 vitest + 2 BE tests + live browser proof |
| Project CRUD UI | PASS | create/edit/delete + status + task counts, `can("project.manage")` gated (2027-01-02, 5 vitest) |
| DataTables (CRM/HR/finance/inventory) | PARTIAL | create-only, edit/delete thin |
| Voice page | PASS | live 4s polling: mic/latency/device data real (recon 2027-01-02, no static-only gap) |
| YouTube / WhatsApp dedicated pages | PASS | `/dashboard/youtube` (channel status + upload queue + OAuth callback `?yt=`) + `/dashboard/whatsapp` (honest status + pending approvals + audit trail), nav + 9 vitest + E2E nav checks (2027-01-02) |
| Emoji nav icons | PARTIAL | kanji/geometric outliers normalized to standard emoji (2027-01-02); full monochrome icon migration still pending |
| Mock data found | none (PASS) | — |

## 8. Tests (fresh this session)

| Suite | Count | Status |
|---|---|---|
| Baseline full suite @ `5283dfc` (re-run, not trusted from checkpoint) | **375 passed** (10m58s) | PASS |
| `test_voice_controls.py` (updated for Phase 2) | 32 | PASS |
| `test_voice_phase23.py` (new: endpoint/latency/dispatch/media) | 12 | PASS |
| `test_whatsapp_flow.py` (new: approval/dedupe/recovery) | 11 | PASS |
| Frontend tests | 58 (vitest, 9 files) | PASS (2027-01-02); +workflows queue card, tasks project CRUD, YouTube page, WhatsApp page |
| E2E UI (Playwright) | 3 (`e2e/smoke.spec.ts`) | PASS (2027-01-02, 2 consecutive runs) — guard redirect, UI register→dashboard, login→nav incl. YouTube/WhatsApp; honest skip when servers down |
| Integrations/MCP tests | 19 (`test_mcp_stdio.py`) | PASS (2026-12-30) — real stdio subprocess + HTTP validation |
| Durable job queue tests | 13 (`test_job_queue.py`) | PASS (2027-01-01) — enqueue/dedupe/claim/retry/dead/stale-recovery/API |
| Full suite after Part 1 changes | see report | re-run before commit |

## 9. Config / keys honesty (backend/.env = 5 keys only)

`COMPUTER_USE_ENABLED, SECRET_KEY, JWT_SECRET_KEY, DEFAULT_AI_PROVIDER,
GEMINI_API_KEY`. Root `.env.example` documents 64 keys by feature.
Absent → feature reports `not_configured` (never fake success): payments
(Stripe/JazzCash/EasyPaisa), SMTP, social tokens, Shopify, Hunter,
Places, broker, WhatsApp Cloud API, Google OAuth (upload), OpenAI/
Anthropic, MCP OAuth. Desktop pairing uses dashboard-issued JWT.

## 10. Known corrections to older docs

- Self-test = **8 checks** (docs elsewhere still say 6/6).
- Test total = 375 baseline (older text: 358 / "371").
- Hotkeys live in `desktop/voice.py`, not `agent.py`.
- `docs/KNOWN_GAPS.md` (35 items) remains the gap register — items
  closed by Part 1: latency instrumentation, ack, adaptive endpoint,
  mic selection, STT fallback, YouTube controls, WhatsApp approval flow.

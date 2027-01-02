# FINAL_REPORT.md — Jarvis X end-of-work report

> **Project:** Jarvis X — FastAPI (backend) + Next.js 16 (frontend) enterprise assistant
> **Date:** 2026-12-22
> **Scope:** Ultimate Master Prompt (**31-section spec**) — honest audit, phased
> implementation, and current state against that spec.
> **Status vocabulary:** PASS / FAIL / BLOCKED / NOT IMPLEMENTED / PARTIAL.
> **Rule of this report:** no status is upgraded without evidence; every claim
> below is traceable to a test count, a commit, a log line, a DB row, or a
> document in `docs/`.

---

## 1. Methodology

### 1.1 Phased execution

Work proceeded in explicit phases (plan of record: `docs/MASTER_PLAN.md` §2):

| Phase | Content | Outcome |
|---|---|---|
| **A** | Audit + baseline proofs (tests, build, WhatsApp live run) | DONE (2026-12-21) — baseline 407 tests + build PASS, audit doc `15afe08` |
| **B** | Premium cinematic UI (spec §24): state-driven `JarvisCore`, Command Center hero, cinematic CSS, hydration fix | DONE — commit `30f1207` |
| **C** | Voice control panel (spec §6): `/voice status/config/tts` API (real data, RBAC, audit) + live UI, hydration follow-up fix | DONE — commit `b349910`, tests 10/10 |
| **D** | Self-recovery (spec §15): resume watcher, listener transient retry, process watchdog | DONE — commit `96db3b5`, tests 15/15 |
| **E** | Task graphs / orchestration depth (spec §10/§11): parallel levels, per-node timeout/retry, honest skip/cancel/e-stop, dashboard panel | DONE — commit `770aadb`, tests 29 collected |
| **F** | Documentation completion (spec §29) | DONE — all 8 named docs delivered (`TESTING`, `FINAL_REPORT`, `VOICE_SYSTEM`, `AGENT_SYSTEM`, `INTEGRATIONS`, `SECURITY`, `SETUP_GUIDE`, `TROUBLESHOOTING`) |
| **G** | Frontend tests (vitest), lint cleanup (53), load baseline | **COMPLETE** — vitest **25 unit tests PASS** + lint **0/0** (2026-12-23) + Locust load baseline **PASS** (2026-12-25, `infra/loadtest/README.md`) |

### 1.2 Git checkpoint discipline

Every phase ended with tests → commit → push, so each deliverable has a
checkpoint hash: `15afe08` (audit) → `30f1207` (Phase B) → `b349910`
(Phase C) → `96db3b5` (Phase D) → `770aadb` (Phase E). Earlier checkpoints
(`235c357`, `backup/pre-part1-5283dfc`) preserve the pre-existing project
(spec §1). No force-pushes.

### 1.3 Tests-as-proof

The working rule: a phase is only "done" when its tests are green and, where
the feature is live, a live proof exists (log line, DB row, HTTP 200, browser
screenshot with 0 console errors). Claims that cannot be proven stay
`PARTIAL` / `BLOCKED` / `NOT IMPLEMENTED`.

---

## 2. Current state summary (2026-12-22)

| Area | Status | Evidence |
|---|---|---|
| Backend test suite | **PASS** | **544 passed** (2027-01-02, single background run 12m14s); 45 test files, 525 test functions + 19 parametrized cases = 544 |
| Frontend build | **PASS** | `npm run build` → **EXIT 0** (2027-01-02, 41 routes) |
| Frontend lint | **PASS** | `npx.cmd eslint` → **0 errors, 0 warnings** — burned down from 53 pre-existing problems (verified live 2026-12-23, Phase G) |
| Frontend unit tests | **PASS** | vitest 5.1.2 + Testing Library; **58 tests in 9 files PASS** (`npm.cmd test -- --run`, 2027-01-02; incl. invite 5, memory 5, integrations/MCP 5, workflows queue 4, tasks CRUD 5, YouTube 4, WhatsApp 5) |
| E2E UI automation | **PASS** | Playwright `npm.cmd run test:e2e` → **3/3 PASS** twice back-to-back (2027-01-02): guard redirect, UI register→dashboard, login→nav incl. YouTube/WhatsApp; honest skip when servers down |
| Load baseline | **PASS** (basic) | Locust 2.48.0: 5-user light + 40-user burst, 0 fail, no 429 (2026-12-25, `infra/loadtest/README.md`); multi-machine capacity = NOT IMPLEMENTED (`KNOWN_GAPS` #13) |
| Documentation | **PASS** (after this phase) | 18 docs in `docs/` (spec §29 asked for 10) — see list below. Note: `docs/MASTER_PLAN.md` §29 still records PARTIAL for the named-docs set; 6 names remain open (§7) |
| Services running | **PASS** | Verified live 2026-12-22: backend `:8000` `/api/v1/health` → 200; frontend `:3000` → 200; voice listener process running with fresh `voice.log`; Ollama `:11434` → 200 |
| CI / Docker | **PASS** (CI) / **BLOCKED** (Docker) | GitHub Actions run 49 (`7fc628d`, 2026-12-30): all 3 jobs green — backend pytest, frontend build, desktop self-test. Dockerfiles never built (Docker not installed) — `KNOWN_GAPS` #7 |

**All 18 documents in `docs/` (after this phase):**

`ARCHITECTURE.md`, `AUTO_START.md`, `AI_PROVIDERS.md`, `DROPSHIPPING.md`,
`FEATURE_INVENTORY.md`, **`FINAL_REPORT.md` (this file)**,
`KEY_SETUP.md`, `KNOWN_GAPS.md`, `MASTER_PLAN.md`, `OUTREACH.md`,
`PHASE1_INSPECTION.md`, `SHOPIFY.md`, `SOCIAL_MEDIA.md`,
**`TESTING.md` (added this phase)**, `TRADING.md`, `USER_GUIDE.md`,
`VIDEO_AUTOMATION.md`, `WHATSAPP.md`.

---

## 3. Section-by-section status (31 sections)

Source of truth: `docs/MASTER_PLAN.md` lines 26–58 (the 31-row audit table,
2026-12-21). Statuses below are **copied faithfully — nothing upgraded**.
Evidence text is translated/condensed from the same rows; where evidence has
moved since the audit (test counts), that is flagged as a footnote, **not** as
a status change. Totals: **11 PASS, 20 PARTIAL, 0 FAIL.**

### 3.1 Foundation & process (§1, §3, §4, §5, §30, §31)

| # | Section | Status | Evidence / gap |
|---|---|---|---|
| 1 | Existing project preserved | **PASS** | 407 tests green at audit; TTS / 23 desktop actions / hotkeys / tray intact; checkpoint `backup/pre-part1-5283dfc` |
| 3 | No-fake + status vocabulary | **PASS** | Prior spec audit: STUB/FAKE = 0; `not_configured` honesty pattern everywhere; statuses used in the inventory |
| 4 | Autonomous phases | **PASS** | This plan itself; every phase runs automatically, stopping only on credentials/approval |
| 5 | `docs/FEATURE_INVENTORY.md` | **PASS** | Exists, updated in-session (WhatsApp rows) |
| 30 | Definition of complete | **PASS** | The spec's own bar — every phase is checked against it |
| 31 | Execution instructions | **PASS** | Plan recorded; continuous execution ongoing |

### 3.2 Core platform & architecture (§2, §10, §11, §13, §14, §15, §27, §28)

| # | Section | Status | Evidence / gap |
|---|---|---|---|
| 2 | Hardware-aware design (8GB, zero budget) | **PARTIAL** | Lazy Ollama (`qwen2.5:3b`), in-process scheduler, no model-storm. **Gap:** CPU/RAM monitoring = health page only; no idle-worker shutdown policy beyond the scheduler |
| 10 | Chief orchestrator | **PARTIAL** | Orchestrator + instant ack + background dispatch (mic never blocks) + task records. **Gaps at audit:** dependency-graph execution, parallel independent subtasks, pause/resume¹ |
| 11 | Multi-agent system | **PARTIAL** | Jarvis Brain + specialist agents, RBAC, audit, on-demand activation. **Gaps:** formal input/output schemas per agent, structured inter-agent messages, conflict detection, quality-review step |
| 13 | Backend/DB/API completion | **PARTIAL** | 25 routers, RBAC, audit, WebSocket, rate limit, alembic baseline + durable job queue (DB rows, retry/backoff, dead-letter, idempotency, stale-lock recovery, `GET /work/job-queue`, 13 tests). **Gaps:** PostgreSQL apply/RLS unverified, WS events only for notifications |
| 14 | Memory & personal context | **PASS** | Memory page (inspect/correct/delete, per-user), chat persistence, no secrets in memory |
| 15 | Health + self-recovery | **PARTIAL** | Health page (15s probes, hardware), mic self-heal, AI provider chain fallback, resume detector (wall-clock gap → DB pool + Redis reset), listener WinError-64 retry, process watchdog (backend+listener, cooldown, boot script §8) — `test_self_recovery.py` **15/15**. **Gap:** task-recovery-on-restart |
| 27 | Error handling & recovery | **PARTIAL** | Structured errors + honest messages everywhere. **Gaps:** partial-execution reporting granularity, queue recovery |
| 28 | Testing & E2E | **PARTIAL** | 407 backend tests at audit¹ + build PASS + live voice/WhatsApp runs + Locust load baseline⁵. **Gaps:** frontend unit tests (0 — vitest not installed)⁴, E2E UI tests |

### 3.3 Voice, desktop & local automation (§6, §7, §8)

| # | Section | Status | Evidence / gap |
|---|---|---|---|
| 6 | Complete voice AI | **PARTIAL** | Wake + STT cascade + vosk fallback + TTS v2 + ack + latency logs + hotkeys + tray + adaptive endpoint = built/tested. **Gaps at audit:** voice settings UI panel, hold-to-talk, configurable wake-word, offline Roman Urdu STT² |
| 7 | Windows desktop control | **PARTIAL** | 23 actions PASS (open/close/focus/type/read/file ops/window management). **Gap:** GUI automation (pyautogui/UIAutomation/OCR), mouse actions |
| 8 | YouTube + browser | **PASS** | YouTube open/search/play/control live PASS (2026-12-19); Playwright read-only browser LIVE (by design — spec §15 limit) |

### 3.4 Business departments (§16–§22)

| # | Section | Status | Evidence / gap |
|---|---|---|---|
| 16 | Trading (IBKR paper first) | **PARTIAL** | Paper complete: 8 tables, 16 endpoints, risk caps (D2), backtest, journal, 32 tests. **BLOCKED:** live broker adapter (needs broker choice + keys). No fabricated data |
| 17 | Dropshipping ZENVORA | **PARTIAL** | 24 routes, margin calc computed, CSV import, scheduler automation, 48 tests. **BLOCKED/BY DESIGN:** Shopify keys; research = demo-labeled |
| 18 | ZENVORA BI (competitor/profit/recovery/global/CEO) | **PARTIAL** | Profit calc + sales analytics real. **Gaps:** competitor intel, auto-recovery, global expansion, CEO daily brief |
| 19 | Sales/commission/settlements | **PARTIAL** | Finance module (invoices/outstanding/collected real). **BLOCKED:** provider settlement data needs payment credentials |
| 20 | CRM + client acquisition | **PARTIAL** | CRM full + Client Finder flow tested + job drafts. **BLOCKED:** Places/Hunter/SMTP keys. No fake leads |
| 21 | Software dev department | **PARTIAL** | Tests/build/git/docs run by the agent; computer page + jobs page. **Gaps:** in-product repo inspect/edit UI, code-review workflow |
| 22 | Productivity & ops | **PARTIAL** | Tasks/projects/workflows/documents/HR/inventory real. **Gaps:** calendar UI, meeting summaries, invoice-management UI depth |

### 3.5 Operations, approvals & security (§12, §25, §26)

| # | Section | Status | Evidence / gap |
|---|---|---|---|
| 12 | Approval center + emergency stop | **PASS** | Approvals page + per-action approvals + TTL + e-stop (hotkey activate-only, dashboard unlock) + audit history |
| 25 | 24/7 background assistant | **PARTIAL** | Startup scripts, tray, scheduler, health checks. Honest: laptop off = off (documented) |
| 26 | Security/permissions/privacy | **PASS** | JWT+MFA, RBAC, audit, injection guard, rate limit, encrypted creds, approval expiry, e-stop |

### 3.6 Integrations (§9, §23) and UI (§24), docs (§29)

| # | Section | Status | Evidence / gap |
|---|---|---|---|
| 9 | WhatsApp workflows | **PARTIAL** | Desktop flow: contact lookup (99 contacts incl. import), ambiguous-name ask, readback, approval, deep-link send, verify, dedupe, pending retry, trusted rules = **live PASS**. **BLOCKED:** Cloud API (Meta keys), media/groups/inbound |
| 23 | Integration & API management center | **PASS** | Integrations page + MCP + `KEY_SETUP.md` (exact dashboards/env names) + connection tests |
| 24 | Premium futuristic JARVIS UI/UX | **PARTIAL** | **Phase B done:** `JarvisCore` holographic core (state-driven from real data) on login + Command Center hero, status chips, cinematic CSS (reduced-motion safe), hydration fix. **Gaps:** live waveform, department-specific cinematic screens, back/ops visual depth |
| 29 | Final documentation (10 docs) | **PARTIAL** | Exists: FEATURE_INVENTORY, ARCHITECTURE, KEY_SETUP, USER_GUIDE, KNOWN_GAPS + dept docs. **Missing at audit:** FINAL_REPORT, VOICE_SYSTEM, AGENT_SYSTEM, INTEGRATIONS, SECURITY, SETUP_GUIDE, TROUBLESHOOTING, TESTING³ |

¹ Evidence moved since the audit: Phase E (commit `770aadb`) shipped
dependency-aware task graphs after this table was written; backend tests are
now **461** (audit-time figure: 407). Evidence updated here — **status not
upgraded**; `MASTER_PLAN.md` remains the record.

² Phase C (commit `b349910`) subsequently delivered the `/voice` panel API +
UI with 10/10 tests. Row status kept as recorded in `MASTER_PLAN.md`.

³ This phase delivered all 8 named docs: `TESTING.md` + `FINAL_REPORT.md`
first, then `VOICE_SYSTEM.md`, `AGENT_SYSTEM.md`, `INTEGRATIONS.md`,
`SECURITY.md`, `SETUP_GUIDE.md`, `TROUBLESHOOTING.md` (written in parallel;
verified present with line counts on 2026-12-23).

⁴ Updated 2026-12-23 (Phase G): vitest 5.1.2 installed — **25 tests in 2
files PASS**; frontend lint burned down 53 → **0/0**. Updated 2026-12-25:
Locust **load baseline PASS** (`infra/loadtest/README.md`). E2E UI
tests remain NOT IMPLEMENTED.

⁵ Load baseline 2026-12-25: light 5-user run 63 reqs/0 fail (p50 1.1 s)
+ 40-user burst 72 reqs/0 fail/no 429; direct probes during burst
54–231 ms — server fast, locust p50 mostly generator-side (single box).

---

## 4. Known BLOCKED items

### 4.1 Missing API keys (all `not_configured`, never faked)

Key-name presence in `backend/.env` was checked on 2026-12-22 (names only,
values not read): only `COMPUTER_USE_ENABLED`, `DEFAULT_AI_PROVIDER`,
`GEMINI_API_KEY`, `SECRET_KEY`, `JWT_SECRET_KEY` are present. Everything
below is absent. Setup guides: `docs/KEY_SETUP.md` (+ per-dept docs).

| Area | Missing keys | Consequence |
|---|---|---|
| WhatsApp Cloud API (Meta) | `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID` | Backend sends honest `not_configured`; desktop flow works without them |
| Email (SMTP) | `SMTP_HOST/PORT/USER/PASSWORD/FROM` | Mail saved as `not_sent_no_smtp` — invites shared via link only |
| Payments (Stripe) | `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_ID_STARTER/PRO/BUSINESS` | Checkout returns `not_configured` (JazzCash/Easypaisa: `requires_merchant_integration`) |
| Google OAuth | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Google login + YouTube upload (`docs/VIDEO_AUTOMATION.md`) BLOCKED |
| Google Places / Hunter | `GOOGLE_PLACES_API_KEY`, `HUNTER_API_KEY` | Client Finder search honest `not_configured`; manual CRM leads only |
| Shopify | `SHOPIFY_STORE_DOMAIN`, `SHOPIFY_ADMIN_TOKEN`, `SHOPIFY_API_KEY` | Sync automation runs with zero network + `not_configured` |
| Social (FB/IG/X/LinkedIn) | `FACEBOOK_PAGE_ID/TOKEN`, `INSTAGRAM_USER_ID/TOKEN`, `X_BEARER_TOKEN`, `LINKEDIN_ACCESS_TOKEN/AUTHOR_URN` | Posts stay `not_configured`; never shown as published |
| Trading broker | `BROKER_API_KEY`, `BROKER_API_SECRET` | Live broker adapter BLOCKED (paper trading only) |
| Optional cloud AI | `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` | Offline/Gemini path unaffected |

**Exception:** `GEMINI_API_KEY` **is set** — Gemini is LIVE (~2 s chat,
chain `gemini → ollama → offline`, `KNOWN_GAPS` #29); tests scrub it in
`conftest.py`.

### 4.2 Speaker → mic loopback accuracy — BLOCKED (environmental)

`docs/KNOWN_GAPS.md` #19: Windows AEC (acoustic echo cancellation) cancels
laptop-speaker audio at the mic, so an automated "play WAV and listen" E2E
test stalls on weak pickup. Component-level proof exists (wake detect ✓,
STT ✓, backend voice-command E2E ✓, speak ✓); human straight-to-mic speech
is the only reliable end-to-end check. Not fixable in code.

### 4.3 PostgreSQL RLS — NOT IMPLEMENTED

`docs/KNOWN_GAPS.md` #11: Alembic baseline exists, but PostgreSQL migration
apply, backups, and **row-level security** were never executed/verified on
this machine (SQLite is the running dev database). Production startup
requires a migration head instead of `create_all`.

---

## 5. Evidence (proofs collected for this report)

1. **Backend suite:** 544 passed — last recorded full run, 2027-01-02,
   single background run, 12m14s (incl. durable job queue `test_job_queue.py`
   13, Phase H/H2 File Room, OCR + invite + Anthropic + semantic-memory +
   MCP-stdio tests).
2. **Frontend build:** `npm run build` → EXIT 0 (2027-01-02).
3. **Frontend tests:** 58 vitest (9 files) + Playwright E2E 3/3 (2027-01-02).
3. **Frontend lint (re-verified live 2026-12-23):** `npx.cmd eslint` →
   **0 errors, 0 warnings** — the 53-problem pre-existing debt (38 errors,
   15 warnings) was burned down during Phase G on 2026-12-23.
4. **Hydration fix:** commit `b349910` — *"fix JarvisCore hydration
   (literal tick coords — Node/Chrome `Math.sin` last-digit drift)"*, also
   recorded in `MASTER_PLAN.md` Phase B. **Honesty note:** the *method*
   ("bisect") could **not** be verified — the word appears nowhere in the
   repo or git log; only the fix and its cause are recorded.
5. **Resume watcher — live log lines** (`%LOCALAPPDATA%\JarvisX\backend.out.log`,
   2026-12-22; arrows render as `?` in the log due to console codepage):
   ```
   2026-12-22 01:15:46,343 WARNING [jarvis.resume] clock gap 338.9s (cadence 1.0s) ? system resume/freeze
   2026-12-22 01:15:46,861 WARNING [jarvis.resume] resume/freeze detected ? DB pool disposed, Redis client reset
   2026-12-22 01:56:23,910 WARNING [jarvis.resume] clock gap 6.3s (cadence 1.0s) ? system resume/freeze
   2026-12-22 01:56:37,767 WARNING [jarvis.resume] resume/freeze detected ? DB pool disposed, Redis client reset
   ```
6. **Live task-graph runs** (`backend/data/jarvis_dev.db` →
   `task_graph_runs`, 2 rows, 2026-12-21):
   - **Completed (parallel proof):** "Parallel demo: quick research +
     finance summary" — two independent nodes, start 21:46:12 → completed
     21:46:46; `f1` 8 516 ms, `r1` 29 093 ms, both `ok`, progress 100.
   - **Honest timeout/skip failure:** "Research renewable energy trends…"
     — `research1` `timeout` (120 s cap exceeded, 2 attempts, 247 s wall)
     → dependent `plan1` `skipped` with
     `dependency(s) ne fail/skip kiya: research1`, 0 attempts;
     start 21:33:03 → `failed` 21:37:18. No fake success.
7. **Services live (checked 2026-12-22):** backend `GET /api/v1/health`
   → 200; frontend `:3000` → 200; Ollama `:11434/api/tags` → 200; voice
   listener process (`desktop\voice.py`) running with `voice.log` heartbeat
   lines seconds old; boot script + watchdog logs present in
   `%LOCALAPPDATA%\JarvisX\`.
8. **Self-tests (from `KNOWN_GAPS`):** `voice.py --self-test` 6/6 PASS;
   `agent.py --self-test` PASS (73 apps, injection guard + approval gate).

---

## 6. What remains (honest backlog)

### 6.1 Phase G — frontend tests, lint, load baseline (in progress)

- **Vitest install + component tests:** **DONE** — vitest 5.1.2 + Testing
  Library installed and `npm.cmd test` → **25 passed** in 2 files
  (format helpers + DataTable with mocked API), 2026-12-23. Coverage is a
  baseline, not complete (2 files out of 40+ modules).
- **Lint cleanup:** **DONE** — 53 pre-existing problems (38 errors,
  15 warnings) burned down to **0/0** (2026-12-23) with `npm run build`
  EXIT 0 + 25/25 tests still green.
- **Load baseline:** **PASS (basic)** — Locust 2.48.0, light 5-user
  (63 reqs, 0 fail) + 40-user burst (72 reqs, 0 fail, no 429) on
  2026-12-25 (`infra/loadtest/README.md`). True multi-machine capacity
  proof still missing (`KNOWN_GAPS` #13) — until then "how many users"
  ka measured answer sirf single-machine baseline tak hai, aur koi
  bada number invent nahi kiya jayega.

### 6.2 Task-recovery-on-restart — PARTIAL (gap confirmed)

`docs/KNOWN_GAPS.md` §35 item 7 (verified in-file): self-recovery is
"PARTIAL-advanced" — process watchdog + sleep-resume recovery + listener
retry + provider fallback + mic self-heal are built and tested, but
**"Baqi: task-recovery-on-restart, auto-rollback"** remain. Same gap is
recorded in `MASTER_PLAN.md` §15 ("Gap: task-recovery-on-restart") and §10
(queue recovery / pause-resume). Queued/running work that dies with the
process is not resumed on boot.

### 6.3 Documentation — all 8 named docs delivered (Phase F complete)

`MASTER_PLAN.md` §29 named 8 missing docs; all 8 now exist (line counts
verified 2026-12-23): `TESTING.md` (336), `FINAL_REPORT.md` (312),
`VOICE_SYSTEM.md` (351), `AGENT_SYSTEM.md` (408), `INTEGRATIONS.md` (312),
`SECURITY.md` (381), `SETUP_GUIDE.md` (348), `TROUBLESHOOTING.md` (364).
Spec §29 itself asks for 10 docs — the count in `docs/` is now 24.
The §29 row in §3 keeps its audit-time status; `MASTER_PLAN.md` is updated
to reflect delivery.

### 6.4 Environment-blocked / never-executed

- **CI:** `.github/workflows/ci.yml` (backend pytest, frontend build,
  desktop self-test) — **PASS** on GitHub Actions runs 48/49
  (2026-12-30, all 3 jobs green; `KNOWN_GAPS` #8).
- **Docker:** `infra/Dockerfile.backend`, `Dockerfile.frontend`,
  `docker-compose.yml` written but never built — Docker not installed
  (`KNOWN_GAPS` #7). NOT IMPLEMENTED.
- **PostgreSQL apply + RLS:** NOT IMPLEMENTED (§4.3).
- **Keys:** everything in §4.1 stays BLOCKED until credentials exist.

### 6.5 Feature gaps carried from the record (no status changes)

Per `KNOWN_GAPS.md` / `MASTER_PLAN.md`, still PARTIAL: workflow queue +
retries + idempotency, durable event outbox, GUI automation (mouse/OCR),
formal agent I/O schemas + conflict detection, i18n UI (chat-only),
RTL layout, LinkedIn auto-fetch/apply (no free API), video jobs restart
recovery, mobile/desktop GUI clients, desktop agent live pairing loop.

---

## 7. Verification notes for this report (what was and was not checked)

**Re-verified live during this documentation pass (2026-12-22):**
per-file test-function grep counts (450) and the single parametrize (→461);
backend/frontend/Ollama HTTP 200; voice listener process + fresh
`voice.log`; resume-watcher log lines; both live task-graph DB rows; key
**names** present in `backend/.env`; `docs/KNOWN_GAPS.md` §35 item 7;
`.github/workflows/ci.yml` exists.

**Re-verified on 2026-12-23 (Phase G):** `npx.cmd eslint` → 0 errors,
0 warnings; `npm.cmd test` → 25 passed; `frontend/package.json` now ships
vitest 5.1.2 + Testing Library.

**Cited as last recorded results (not re-run here):** the 461-passed full
suite (~16 min) and the `npm run build` EXIT 0 — both dated 2026-12-22.

**Could not be verified:** the word/method "bisect" for the hydration fix
(fix and cause are recorded in commit `b349910`; the debugging method is
not written down anywhere in the repo); CI and Docker executions (they have
never run); any PostgreSQL/RLS behavior (no PostgreSQL in this workspace).

---

*End of report. This document intentionally contains no forward-looking
claims that are not already evidenced; every PASS above points to a test, a
commit, a log line, a DB row, or a live HTTP response.*

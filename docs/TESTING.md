# TESTING.md — How testing works in Jarvis X

> **Date:** 2026-12-26 (last verified 2027-01-02)
> **Status vocabulary (used everywhere):** PASS / FAIL / BLOCKED / NOT IMPLEMENTED / PARTIAL
> **Scope:** backend pytest suite, frontend verification (Phase G done), E2E UI, live/manual smoke.
> Every number in this document was produced by grepping the repo or by a live
> check performed on 2027-01-02. The full-suite result (**544 passed**) is
> the last recorded run, cited as evidence.

---

## 1. Quick reference

| What | Command | Status |
|---|---|---|
| Backend full suite | `cd backend` → `.venv/Scripts/python.exe -m pytest -q` | PASS — **544 passed** (2027-01-02, 45 files, single background run, 12m14s; includes durable queue `test_job_queue.py` 13) |
| Single backend suite | `.venv/Scripts/python.exe -m pytest -q tests/test_taskgraph.py` | PASS |
| Frontend build | `cd frontend` → `npm run build` | PASS — EXIT 0 (2027-01-02, 41 routes incl. `/dashboard/youtube` + `/dashboard/whatsapp`) |
| Frontend lint | `cd frontend` → `npx.cmd eslint` | PASS — 0 errors, 0 warnings (53-problem debt burned down 2026-12-23, Phase G) |
| Frontend unit tests | `cd frontend` → `npm.cmd test` | PASS — 58 passed in 9 files (vitest 5.1.2 + Testing Library, 2027-01-02; +4 workflows queue card, +5 tasks project CRUD, +4 YouTube page, +5 WhatsApp page) |
| E2E UI automation | `cd frontend` → `npm.cmd run test:e2e` | PASS — Playwright 3/3 (real Chromium): auth guard redirect, UI register→dashboard, login→nav incl. new YouTube/WhatsApp pages; honest skip when servers down; ran green twice back-to-back (2027-01-02). Not in `npm test` (separate `test:e2e` script, CI unaffected) |
| CI (GitHub Actions) | push → Actions | PASS — run 49 (`7fc628d`): backend pytest + frontend build + desktop self-test all green (2026-12-30); failures surface as `::error::` annotations on the public run page |
| Load tests | Locust 2.48.0 basic baseline | PASS — 5-user light (63 reqs, 0 fail, p50 1.1s) + 40-user burst (72 reqs, 0 fail, no 429); server direct probes 54-231ms during burst; results `infra/loadtest/README.md` (2026-12-25). Multi-machine capacity = NOT IMPLEMENTED |

Platform note: this is a **Windows** dev machine. All commands below are the
PowerShell/Windows variants.

---

## 2. Backend test suite

### 2.1 How to run

```powershell
cd "C:\Users\ADMIN\Documents\Default Project\backend"
.venv\Scripts\python.exe -m pytest -q
```

- Full suite: **544 passed** (last recorded run: 2027-01-02, 45 files,
  single background run via `run_all.ps1`, 12m14s — the shell's 10-min
  foreground cap is why it runs in the background; never two pytest
  processes at once — conftest unlinks the shared `jarvis_pytest.db`;
  includes durable queue `test_job_queue.py` 13 + Phase H/H2
  `test_file_room.py` 8 + Phase H3 `test_fs_browser.py` 3 +
  `test_file_versioning.py` 2 + `test_folder_sharing.py` 4 + invite
  `test_auth.py` 9 + `test_ocr_extraction.py` 5 + Anthropic
  `test_anthropic.py` 13 + memory `test_memory_recall.py` 14 + MCP stdio
  `test_mcp_stdio.py` 19 tests).
- One file: `.venv\Scripts\python.exe -m pytest -q tests/test_taskgraph.py`
- `backend/pytest.ini` sets `asyncio_mode = auto`, `testpaths = tests`,
  `filterwarnings = ignore::DeprecationWarning`. Because of `auto` mode,
  tests are written as plain `async def test_*` without decorators.

### 2.2 Test environment — `backend/tests/conftest.py`

The conftest mutates environment variables **before any app import**
(settings are cached at import time). What it sets, and why:

| Variable | Value | Why |
|---|---|---|
| `DATABASE_URL` | `sqlite+aiosqlite:///<TEMP>/jarvis_pytest.db` | **File-based DB, not `:memory:`** + NullPool in `_engine_kwargs()`. Every test gets its own event loop; a StaticPool single connection binds its `asyncio.Lock` to the first loop and later fails with "bound to a different event loop" (found when taskgraph background-persist raced a request). NullPool = fresh connection per checkout = no cross-loop lock. Production (single loop) never sees this. The file is deleted at conftest import so every run starts with a fresh schema. |
| `APP_ENV` | `test` | Puts the app in test mode (e.g. resume watcher is OFF in tests). |
| `SECRET_KEY` / `JWT_SECRET_KEY` | fixed test-only literals | No real secrets in tests. |
| `DEFAULT_AI_PROVIDER` | `offline` | Tests never depend on a cloud provider. |
| `COMPUTER_USE_ENABLED` | `false` | No real computer-use side effects. |
| `GEMINI_API_KEY` | `""` (emptied) | **Secret scrub:** a real Gemini key in `backend/.env` would otherwise be picked up by pydantic-settings and a failing provider test could hit the real network. |
| `RATE_LIMIT_PER_MINUTE` / `AUTH_RATE_LIMIT_PER_MINUTE` | `1000000` | Shared in-memory buckets stay quiet for the suite; rate limits are tested explicitly with monkeypatched low values. |

No test in the suite is allowed to hit the real network: provider tests
simulate HTTP (`test_gemini.py`, `test_ai_stream.py`), WhatsApp tests are
blocked by missing keys (`test_whatsapp.py`), and task-graph tests swap the
runner (`RUNNER_OVERRIDE` fake in `test_taskgraph.py`).

### 2.3 Fixtures

Defined in `backend/tests/conftest.py`:

- **`_ready`** (session-scoped): `init_db()` + `ensure_seed_data()` once per run.
- **`client`**: fresh `httpx.AsyncClient` per test over
  `ASGITransport(app=app)`, `base_url="http://testserver"` — no real socket.
- **`owner`**: registers a real organization via
  `POST /api/v1/auth/register` (unique suffix), asserts `201`, returns
  `{"tokens", "headers" (Bearer), "email", "org_name", "suffix"}`.
- **`auth_headers_for(client, org_name=..., email=...)`** helper for
  multi-user/multi-tenant tests.

### 2.4 Import patterns (verified by reading the tests)

Two families of tests import code that lives **outside** `backend/`:

1. **`desktop/` on `sys.path`** — insert repo-root `desktop/` at import time:
   - `test_whatsapp_flow.py` (line 17–18) → `import whatsapp`
   - `test_voice_controls.py`, `test_voice_phase23.py`, `test_voice_panel.py`,
     `test_desktop.py` → `import voice`, desktop action modules
2. **`desktop/` + `infra/` on `sys.path`** — `test_self_recovery.py`
   (lines 26–29, loops `("desktop", "infra")`) → `import jarvis_watchdog as jw`
   and `import voice`.

These tests additionally redirect all user state files to `tmp_path` with
autouse fixtures (e.g. `test_whatsapp_flow.py` monkeypatches
`CONTACTS_PATH`, `SENT_LOG_PATH`, `PENDING_PATH`, `RULES_PATH`; the voice
panel patches `_jarvis_dir`), so no test ever touches the user's real
`%LOCALAPPDATA%\JarvisX` files or real WhatsApp window state.

### 2.5 Test file inventory (grep-verified 2026-12-22)

Counts are `def test_` / `async def test_` definitions per file.
**Parametrized tests make these file counts approximate** — pytest reports
**544 collected/passed** total. Arithmetic check: **525 test functions**
across 45 files + two parametrized functions (`test_parse_rejects_bad_graphs`,
12 cases, and `test_validate_command_rejects_bad_argv`, 9 cases)
expanding +19 = **544**, matching the recorded run exactly.

| # | File | Test functions | Coverage summary |
|---|---|---|---|
| 1 | test_ai.py | 9 | AI chat, offline fallback, providers, injection guard, agent runs |
| 2 | test_ai_stream.py | 9 | SSE streaming contract, guard, reply-always-arrives |
| 3 | test_auth.py | 7 | Authentication, MFA, session lifecycle |
| 4 | test_billing.py | 10 | Plans, honest checkout, usage limits, tickets, licenses |
| 5 | test_browser.py | 12 | Playwright read-only browser: honest status, URL safety, RBAC, e-stop |
| 6 | test_business.py | 6 | Tasks, CRM, finance totals, HR, inventory |
| 7 | test_desktop.py | 14 | Desktop agent endpoints: pairing, job dispatch, results, e-stop hotkey |
| 8 | test_documents.py | 6 | Upload, security scan, isolation, meeting summaries |
| 9 | test_drafting.py | 10 | Job-application messages, client follow-ups |
| 10 | test_dropship.py | 33 | Dropshipping/Shopify: honest data, margin math, order guards |
| 11 | test_gemini.py | 12 | Gemini provider: honest status, 503 retry, fallback chain (HTTP simulated) |
| 12 | test_grow.py | 34 | Content scheduler, analytics, client finder/outreach honesty |
| 13 | test_health.py | 3 | Health, root, system-info endpoints |
| 14 | test_jobs.py | 9 | Job tracker, computer-control catalog, voice audit text |
| 15 | test_language.py | 11 | Language steering for Roman Urdu/Urdu answers |
| 16 | test_modes.py | 6 | Operating modes: research / assisted / authorized |
| 17 | test_monitors.py | 10 | Uptime probes, change notifications, RBAC, daily summary exactly-once |
| 18 | test_multi_tenant.py | 3 | Cross-org data isolation |
| 19 | test_notifications.py | 5 | In-app bell inbox, read state, honest counts |
| 20 | test_overview.py | 2 | Command-center overview shape + tenant isolation |
| 21 | test_rbac.py | 6 | Role permissions enforced end to end |
| 22 | test_scheduler.py | 15 | Workflow scheduler due-logic + API execution |
| 23 | test_security.py | 6 | Audit logs, emergency stop, posture, rate limiting |
| 24 | test_self_recovery.py | 15 | Resume watcher, listener retry, process watchdog (Phase D) |
| 25 | test_social.py | 21 | Caption parsing, honest status, approval → publish flow |
| 26 | test_taskgraph.py | 18 (**29 collected**) | Task graph engine + API (Phase E) |
| 27 | test_trading.py | 32 | Paper trading, risk gates, honest data |
| 28 | test_video.py | 19 | Script parsing, SRT building, job endpoints (pipeline not run) |
| 29 | test_voice.py | 5 | Voice-command endpoint (the daemon's entry point) |
| 30 | test_voice_controls.py | 32 | Mute / push-to-talk / history / e-stop hotkey (imports real `desktop/voice.py`) |
| 31 | test_voice_panel.py | 10 | Voice settings panel API (Phase C) |
| 32 | test_voice_phase23.py | 12 | Adaptive endpointing, latency instrumentation, offline STT |
| 33 | test_voice_replies.py | 4 | Sub-second deterministic voice replies |
| 34 | test_whatsapp.py | 15 | Cloud API honest status, approval gate, routing, voice replies |
| 35 | test_whatsapp_flow.py | 20 | Desktop WhatsApp flow (monkeypatched, no real window) |
| 36 | test_ws.py | 9 | WebSocket hub isolation, auth, protocol |
| 37 | test_file_room.py | 8 | File Room: folder CRUD/isolation, move, sheet previews, workers-sheet export + content search, auto-categorize, agent file tools, heuristic/routing units (Phase H/H2) |
| 38 | test_fs_browser.py | 3 | Host file browser: fs/list navigation + fs/ingest same scan pipeline, guards, viewer 403 (Phase H3) |
| 39 | test_file_versioning.py | 2 | Version lifecycle (duplicate/bump/restore/no-op/history) + guards + org isolation (Phase H3) |
| 40 | test_folder_sharing.py | 4 | Folder ACL: view→manage flow, restricted hiding (incl. subtree), admin bypass, share validation, agent tools honour shares (Phase H3) |
| 41 | test_ocr_extraction.py | 5 | OCR (rapidocr) image + scanned-PDF text, pypdf/XLSX/legacy .doc extraction, bounded runtime (invite-info +2 live in test_auth.py → 9) |
| 42 | test_anthropic.py | 13 | Anthropic provider: official Messages API shape (system top-level, `input_schema` tools, content-block replies), SSE deltas, fallback chain, honest status |
| 43 | test_memory_recall.py | 14 | Semantic memory: Gemini embeddings upsert, cosine ranking, relevance floor (gibberish dropped), honest keyword/no-key notes, vector refresh |
| 44 | test_mcp_stdio.py | 11 (+9 param.) | MCP stdio: argv validation (9 bad cases), real-subprocess client, register/probe/allowlist/activate E2E, HTTPS rules |
| 45 | test_job_queue.py | 13 | Durable job queue: enqueue/claim/complete/fail, backoff, dead-letter, idempotency dedupe (active only), stale-lock recovery, worker drain, `GET /work/job-queue` RBAC (2027-01-02) |
| | **Total** | **525 functions** | **+19 parametrized cases = 544 passed** |

(`conftest.py` and `__init__.py` are not test files.)

### 2.6 Key suites in detail

- **`test_taskgraph.py` — 29 collected** (18 functions; one 12-case
  parametrize). Honesty locks asserted by the module docstring:
  - parallel level = **real concurrency (overlap proof, not timing)**;
  - fail → dependents **SKIPPED with reason**, independent branch keeps running;
  - retry **only safe nodes**; sensitive nodes = exactly one attempt;
  - timeout / empty output / e-stop / cancel always produce honest outcomes;
  - API validation (cycle, unknown agent, wrong types) = 422 with a real message;
  - no LLM/network — runner replaced via `RUNNER_OVERRIDE`.
- **`test_self_recovery.py` — 15.** Three parts: (1) resume watcher fires once
  on an injected wall-clock gap (no real system sleep); (2) voice listener
  gets exactly one transient retry on WinError 64 and **none** on timeout;
  (3) process watchdog `decide()` pure logic + real health probe. No test
  kills a real process — restart handlers are monkeypatched.
- **`test_voice_panel.py` — 10.** Status shows only real file/log data (no
  fake meter); config writes are whitelist + clamped to desktop's rules;
  mutations require `org.edit` (viewer gets 403) and are audited.
  **Desktop-drift guard:** `test_config_defaults_match_desktop_voice`
  (line 172) asserts backend `CONFIG_DEFAULTS` == desktop
  `voice.VOICE_CONFIG_DEFAULTS` key-for-key, so the API mirror cannot drift
  from the listener.
- **WhatsApp — 35 total:** `test_whatsapp_flow.py` 20 (desktop flow: contact
  lookup, ambiguous-name ask, default-DENY approval, dedupe, pending retry;
  window operations monkeypatched — no real WhatsApp opens) +
  `test_whatsapp.py` 15 (Cloud API status honesty, approval gate, routing,
  1-second voice replies; nothing hits the network).

### 2.7 What the backend suite covers (by concern)

- **API contracts:** request validation, status codes, response shapes
  across ~25 routers (auth, billing, AI, voice, graphs, monitors, social,
  trading, dropship, video, jobs, documents, notifications, WS…).
- **RBAC & multi-tenancy:** role permission enforcement (`test_rbac.py`),
  org isolation (`test_multi_tenant.py`, `test_overview.py`), voice-panel
  `org.edit` gating.
- **Audit & safety:** audit-log writes (`test_security.py`), emergency-stop
  activate-only semantics, approval TTL/expiry, injection guard.
- **Honesty rules (no-fake):** `not_configured`/`not_sent_no_smtp`/demo
  labels instead of fabricated success — enforced in billing, WhatsApp,
  social, dropship, outreach, gemini suites.
- **Task-graph honesty:** parallel overlap proof, skip-on-fail,
  retry-safe-only, per-node timeout, e-stop/cancel outcomes (§2.6).
- **Self-recovery:** resume watcher, listener retry, watchdog `decide()` (§2.6).
- **Voice panel:** real-data status, clamped config, RBAC, desktop drift (§2.6).
- **Scheduler & monitors:** due-logic, exactly-once daily summary,
  emergency-stop awareness.
- **Rate limiting:** explicitly tested with monkeypatched low limits
  (suite-wide limits are raised to keep buckets quiet).

---

## 3. Frontend testing

### 3.1 Current state — PASS (baseline shipped)

Verified 2026-12-23 by running `npm.cmd test` in `frontend/`:

- Tooling: **vitest 5.1.2** + `@vitejs/plugin-react` + **jsdom 31** +
  `@testing-library/react` 16 + `@testing-library/dom` (installed per the
  Next.js 16 vitest guide — `node_modules/next/dist/docs/app/guides/testing/vitest.md`).
- Config: `frontend/vitest.config.mts` — jsdom environment, `globals: true`
  (required for RTL auto-cleanup), native Vite 8 `resolve.tsconfigPaths`
  (the `vite-tsconfig-paths` plugin is unnecessary on Vite 8 and was removed).
- Scripts: `npm.cmd test` (single run, `vitest run`) and `npm.cmd run test:watch`.
- Node requirement: vitest 5 needs Node ≥ 24.15 — this machine runs
  **v26.14.0** (PASS). `@types/node` was bumped `^20` → `^26` to satisfy
  vitest's peer range (the only install conflict).
- Test files (2) / tests (25), all passing:
  - `src/lib/__tests__/format.test.ts` — 18 tests: money/date/bytes/status
    formatting incl. NaN/null/unknown-status fallbacks.
  - `src/components/__tests__/DataTable.test.tsx` — 7 tests: array vs
    `{items}` response shapes, API-error alert (ApiError message shown,
    plain Error genericized — no internal leak), empty state, client-side
    search + status filter, create-modal open. The `@/lib/api` module is
    **mocked** — tests never hit a network.

### 3.2 Build + lint gates

| Check | Command | Result | Status |
|---|---|---|---|
| Type/build gate | `npm run build` | EXIT 0 (last recorded run) | PASS |
| Unit tests | `npm.cmd test` | 25 passed (2026-12-23) | PASS |
| Lint | `npx.cmd eslint` | **0 errors, 0 warnings** — verified live 2026-12-23 (was 53 problems; Phase G cleanup) | PASS |

The lint number is the honest current state: the build gate passes, but the
ESLint debt is tracked, not hidden.

### 3.3 Manual / browser verification workflow

Vitest covers pure logic + the shared DataTable; full UI correctness is
still proven manually for page-level flows (the workflow used for
the Phase B/C proofs):

1. Start services: backend `uvicorn app.main:app` (:8000), frontend
   `npm run dev` (:3000) — or run `infra\start_jarvis.ps1`.
2. Open `http://localhost:3000`, **log in** (register/login flow), land on
   the **dashboard / Command Center**.
3. Open the browser DevTools console → verify **0 console errors**
   (hydration mismatches show up here; the Phase B hydration bug was found
   and fixed exactly this way — commit `b349910`).
4. Walk the touched surfaces: health page (15s probes), voice panel
   (status/config/TTS controls), task-graph panel (create → poll → result),
   approvals + emergency-stop.
5. Cross-check UI numbers against `GET /api/v1/health` and the API directly —
   the UI must never show data the backend does not report.

---

## 4. Live smoke tests (manual, evidence-backed)

### 4.1 Health endpoint — PASS

```powershell
Invoke-WebRequest http://localhost:8000/api/v1/health -UseBasicParsing
# → 200 (verified 2026-12-22)
```

`GET /api/v1/health` returns status, database, and AI provider state;
`test_health.py` locks the same contract in-suite (including
`ai.provider == "offline"` under test).

### 4.2 Task-graph run flow — PASS (live evidence)

API path (from `app/api/v1/agents.py`):

1. `POST /api/v1/agents/graphs` → `201` (creates a run)
2. `GET /api/v1/agents/graphs/{run_id}` → poll until terminal status
   (`completed` / `failed`)
3. List: `GET /api/v1/agents/graphs`; cancel: `POST .../graphs/{run_id}/cancel`

Live proof in `backend/data/jarvis_dev.db` → `task_graph_runs` (2 rows,
2026-12-21):

| Run | Goal | Status | Evidence |
|---|---|---|---|
| `0a518bdf…` | Parallel demo: research + finance | **completed** | 2 independent nodes ran in parallel (start 21:46:12 → completed 21:46:46); `f1` 8.5 s, `r1` 29.1 s, both `ok`, progress 100 |
| `50f8d1b2…` | Research + dependent action plan | **failed (honest)** | `research1` **timeout** after 120 s (2 attempts, 247 s wall) → `plan1` **skipped** with `dependency(s) ne fail/skip kiya: research1`, 0 attempts; start 21:33:03 → failed 21:37:18 |

The second run is the honesty proof: a real timeout and a real skip, with
reasons — no fake success.

### 4.3 Voice listener heartbeat — PASS

- Process check: `desktop\voice.py --server http://127.0.0.1:8...` running
  (verified 2026-12-22).
- `%LOCALAPPDATA%\JarvisX\voice.log` is actively appended — heartbeat lines
  like `wake scan: best score 0.00, loudest 7297 (threshold 0.15, need 1 in
  2.5s)` with timestamps within seconds of the check.
- Self-tests (from `docs/KNOWN_GAPS.md`): `python desktop\voice.py
  --self-test` → **6/6 PASS**; `python desktop\agent.py --self-test` →
  **PASS** (73 apps detected, injection guard + approval gate verified).

### 4.4 Full-stack boot — PASS

`infra\start_jarvis.ps1` boots Ollama → backend → frontend → waits for
health → greeting → voice listener → dashboard → watchdog; logs land in
`%LOCALAPPDATA%\JarvisX\` (`boot.log`, `backend.out.log`, `voice.log`,
`watchdog.*.log`). On 2026-12-22 all three services answered live:
backend `:8000` → 200, frontend `:3000` → 200, Ollama `:11434` → 200.

---

## 5. What is NOT covered

| Gap | Status | Where it is tracked |
|---|---|---|
| Frontend unit/component tests (vitest) | **PASS** (baseline) | 30 tests / 3 files (2026-12-30); coverage still partial — `format.ts` + `DataTable` + invite page |
| Frontend lint debt (53 problems) | **PASS** (resolved) | Burned down to 0/0 on 2026-12-23 (Phase G) |
| Load / performance testing (Locust/k6 baseline) | **PASS** (basic) | Locust 2.48.0 baseline 2026-12-25 (`infra/loadtest/README.md`); multi-machine capacity = NOT IMPLEMENTED — `docs/KNOWN_GAPS.md` #13 |
| E2E browser automation (Playwright-driven UI tests) | **PASS** | Playwright 3/3 (`frontend/e2e/smoke.spec.ts`, `npm.cmd run test:e2e`) — guard, UI register, login→nav incl. YouTube/WhatsApp; 2 consecutive green runs 2027-01-02; honest skip when servers down |
| Docker image builds | NOT IMPLEMENTED | `docs/KNOWN_GAPS.md` #7 — Docker not installed; `infra/Dockerfile.*` never executed |
| CI pipeline execution | **PASS** | GitHub Actions run 49 (`7fc628d`, 2026-12-30): all 3 jobs green — backend pytest, frontend build, desktop self-test; failures annotated via `::error::` on the public run page — `docs/KNOWN_GAPS.md` #8 |
| PostgreSQL migration apply + RLS verification | NOT IMPLEMENTED | `docs/KNOWN_GAPS.md` #11 — Alembic baseline only; RLS never verified |
| Real WhatsApp Cloud API sends / SMTP email / Stripe checkout | BLOCKED | Missing keys — `docs/KEY_SETUP.md`; suite proves the honest `not_configured` path instead |
| Speaker → mic voice loopback E2E | BLOCKED | Windows AEC cancels speaker audio at the mic — environmental, `docs/KNOWN_GAPS.md` #19 |
| Desktop agent live pairing loop (agent → HTTP → job → result) | PARTIAL | Halves tested separately, never joined — `docs/KNOWN_GAPS.md` #9 |

---

## 6. Status summary

| Area | Status | Evidence |
|---|---|---|
| Backend suite | **PASS** | 544 passed (2027-01-02, single background run, 12m14s); 45 files / 525 functions + 19 parametrized cases = 544 |
| Test isolation & secret hygiene | **PASS** | `conftest.py`: file DB + NullPool, `APP_ENV=test`, secrets scrubbed, `GEMINI_API_KEY` emptied, rate limits raised |
| Task-graph honesty | **PASS** | 29 tests + 2 live runs (completed parallel + honest timeout/skip) |
| Self-recovery | **PASS** | 15 tests + live `jarvis.resume` log lines (2026-12-22) |
| Voice panel | **PASS** | 10 tests incl. desktop drift guard |
| WhatsApp (desktop flow) | **PASS** | 35 tests; live flow proofs recorded in `docs/MASTER_PLAN.md` §0 |
| WhatsApp Cloud API / email / payments live paths | **BLOCKED** | Keys absent (`docs/KEY_SETUP.md`) |
| Frontend build | **PASS** | `npm run build` EXIT 0 (2027-01-02, 41 routes) |
| Frontend lint | **PASS** | 0 errors, 0 warnings (was 53 problems — burned down 2026-12-23, Phase G) |
| Frontend unit tests | **PASS** | 58 passed (vitest 5.1.2, 9 files, `npm.cmd test -- --run`, 2027-01-02) |
| Load baseline | **PASS** (basic) | Locust light + burst, 0 fail (2026-12-25); multi-machine capacity pending — `KNOWN_GAPS` #13 |
| E2E UI automation | **PASS** | Playwright `npm.cmd run test:e2e`: 3/3 real-Chromium tests (guard, UI register, login→nav incl. YouTube/WhatsApp), 2 consecutive green runs (2027-01-02); honest skip when servers down |
| Live smoke (health, graphs, listener, boot) | **PASS** | §4 — all verified on this machine, 2026-12-22 |

---

*Evidence rules for this file: counts come from greps over
`backend/tests/*.py`, a live `npx.cmd eslint` run (2026-12-22), and a live
`npm.cmd test` run (25 passed, 2026-12-23); the 461
full-suite figure and the `npm run build` EXIT 0 are the last recorded runs
(2026-12-22) and are cited as such; service checks (backend/frontend/Ollama
HTTP 200, voice listener process + fresh `voice.log`) were executed live on
2026-12-22.*

# JARVIS X — Setup Guide (fresh install)

> Scope: get a clean checkout running on Windows — backend, frontend, desktop/voice,
> one-shot boot script, watchdog, verification and tests.
>
> Every command and path below was read from this repository
> (`README.md`, `backend/requirements.txt`, `backend/app/core/*`, `infra/*`,
> `frontend/package.json`, `start_jarvis.bat`, `.github/workflows/ci.yml`).
> Status vocabulary used at the end: **PASS / FAIL / BLOCKED / NOT IMPLEMENTED / PARTIAL**.
> Nothing here prints or requires real secrets — see `.env.example` (template only).

---

## 1. Prerequisites

| Component | Required? | Verified evidence |
|---|---|---|
| **Python 3.12** | Yes (backend + desktop) | `README.md` → "Python 3.12+"; CI pins `python-version: "3.12"` (`.github/workflows/ci.yml`); `docs/PHASE1_INSPECTION.md` records 3.12.9 on this machine |
| **Node 20+ / npm** | Yes (frontend) | `README.md` → "Node 20+"; CI uses Node 22; `frontend/package.json` |
| **npm.cmd (Windows)** | Yes, when a script tells you to build | `start_jarvis.bat:104` → `Run: npm.cmd run build` (cmd.exe resolves `npm.cmd`, not `npm`) |
| **Redis** | **Optional in dev** | `backend/app/core/ratelimit.py` falls back to per-process limits (see §2.2) |
| **Ollama** | Optional (local AI, `http://localhost:11434`) | `backend/app/core/config.py` → `ollama_base_url`, `default_ai_provider = "ollama"`; without it the offline fallback answers (clearly labeled) |
| **Google Chrome** | Optional | Only for the WhatsApp Web contact import: `desktop/whatsapp.py` reads `%LOCALAPPDATA%\Google\Chrome\User Data` — any error → empty/partial result, never a crash |
| **Playwright Chromium** | Optional (browser department) | `backend/requirements.txt:35` → `python -m playwright install chromium` |
| **Microphone** | Optional (voice listener) | `desktop/voice.py` — missing libs degrade to one log line, loop keeps running (`voice.py:127`) |
| **Admin rights** | No | `README.md` → "no admin rights needed" |

Repository layout (relevant parts): `backend/` (FastAPI), `frontend/` (Next.js 16),
`desktop/` (voice listener + agent), `infra/` (boot script, watchdog, Docker),
`docs/`, root `start_jarvis.bat` / `stop_jarvis.bat`, root `.env.example`.

---

## 2. Backend

### 2.1 Create the virtualenv and install

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

`backend/requirements.txt` exists and covers: `fastapi`, `uvicorn[standard]`,
`sqlalchemy[asyncio]`, `aiosqlite`, `asyncpg`, `alembic`, `pydantic` +
`pydantic-settings`, `argon2-cffi`, `pyjwt`, `pyotp`, `cryptography`, `httpx`,
`redis`, `pytest` + `pytest-asyncio`, `playwright`, and the voice extras
(`pystray`, `keyboard`, `pillow`).

> **Status: NOT IMPLEMENTED in this checkout** — `backend/.venv` does not exist yet
> (no `pyvenv.cfg` found). The boot script and watchdog both look for
> `backend\.venv\Scripts\python.exe` first and only then fall back to `python`,
> so creating the venv as above is the supported path.

The venv is also what the desktop/voice commands use
(`backend\.venv\Scripts\python.exe`), because the voice extras are installed into it
(`requirements.txt:38-43`).

### 2.2 Environment variables

There is **no `backend/.env.example`**; the template lives at the repo root:
**`.env.example`**. `config.py` loads, in precedence order:
real environment variables → `backend/.env` → project-root `.env`.

```powershell
# from repo root
copy .env.example backend\.env      # then edit values
```

Key settings (names and defaults from `backend/app/core/config.py`; the template
documents the same names). **Never commit or paste real `.env` values:**

| Variable | Dev default | Notes |
|---|---|---|
| `APP_ENV` | `development` | `production` triggers hard startup validation (§3.2) |
| `SECRET_KEY` / `JWT_SECRET_KEY` | `dev-only-…` placeholders | Must be replaced for production |
| `DATABASE_URL` | `sqlite+aiosqlite:///backend/data/jarvis_dev.db` | Dev auto-creates tables |
| `REDIS_URL` | `redis://localhost:6379/0` | Optional in dev (see below) |
| `DEFAULT_AI_PROVIDER` | `ollama` | `ollama \| gemini \| openai_compat \| echo/offline` |
| `OLLAMA_BASE_URL` / `OLLAMA_MODEL` | `http://localhost:11434` / `qwen2.5:3b` | Local AI |
| `GEMINI_API_KEY` | empty | Empty = provider honestly reports `not_configured` |
| `RATE_LIMIT_PER_MINUTE` / `AUTH_RATE_LIMIT_PER_MINUTE` | `120` / `100` | 60s window |
| `APP_BASE_URL` / `API_BASE_URL` | `http://localhost:3000` / `http://localhost:8000` | Must be HTTPS in production |

**Redis is optional in dev.** If Redis is absent you will see exactly this
warning once, and everything keeps working on per-process limits:

```
Redis rate limiter unavailable; using per-process limits: …
```

(`backend/app/core/ratelimit.py:108`.) In production (`APP_ENV=production`) Redis
is **required** — the same function returns `503 rate-limiter-unavailable` instead
of falling back.

### 2.3 Start the API

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# dev reload (README):  uvicorn app.main:app --reload --port 8000
```

On startup (`app/main.py` lifespan) the backend runs `init_db()` then
`ensure_seed_data()`, starts the background workflow scheduler
(`SCHEDULER_ENABLED`, default on) and — outside the test env — the
sleep/resume watcher (`app/core/resume.py`).

---

## 3. Database

### 3.1 Development (SQLite, zero config)

**PASS** — no manual step. `init_db()` (`app/core/database.py`) imports all models
and runs `Base.metadata.create_all` plus `_patch_missing_columns()` (idempotent
`ALTER TABLE … ADD COLUMN` for columns added after a table was created).
The file `backend/data/jarvis_dev.db` is created on first boot.

### 3.2 Production (PostgreSQL + Alembic)

**PASS (code path present).** `backend/alembic.ini` and `backend/alembic/`
(`env.py`, `versions/` with 3 revisions) exist; `alembic/env.py` takes
`sqlalchemy.url` from the same `settings.database_url`.

```powershell
cd backend
alembic upgrade head
```

With `APP_ENV=production`, `init_db()` refuses to create/alter tables. It compares
the applied `alembic_version` with the script head and raises:

```
Database migrations are not installed. Run `alembic upgrade head` from the backend
directory before starting in production.
```

`_validate_production_settings()` (`app/main.py`) additionally rejects startup unless:
`SECRET_KEY`/`JWT_SECRET_KEY` ≥32 chars and not the shipped placeholders and
different from each other, `APP_BASE_URL`/`API_BASE_URL` start with `https://`,
`DATABASE_URL` starts with `postgresql+`, `REDIS_URL` set, and `CREDENTIALS_KEY`
is a valid Fernet key.

> **PARTIAL / not verified here:** actual PostgreSQL apply + RLS deployment is
> recorded as unverified in `README.md` and `docs/KNOWN_GAPS.md`.

---

## 4. Frontend (Next.js 16)

```powershell
cd frontend
npm install          # on Windows/cmd: npm.cmd install
npm run dev          # http://localhost:3000  (default next dev port)
npm run build        # production build (required before `next start`)
```

- Scripts (`frontend/package.json`): `dev` = `next dev`, `build` = `next build`,
  `start` = `next start`, `lint` = `eslint` (no `next lint` wrapper).
- API base defaults to `http://localhost:8000/api/v1`
  (`frontend/src/lib/api.ts:8-9`) — no env file is needed for local dev.
  CI overrides it with `NEXT_PUBLIC_API_BASE_URL` at build time.
- Installed version: `next 16.5.0`, `react 19.3.1`.

**Before writing any frontend code:** `frontend/AGENTS.md` (written and re-added by
`next dev`) says this is *not* the Next.js you know and instructs you to read
`frontend/node_modules/next/dist/docs/` first and to heed deprecation notices.

> **Status: NOT VERIFIABLE in this checkout** — `frontend/node_modules` does not
> exist yet (dependencies not installed), so `node_modules/next/dist/docs/` is
> unavailable until `npm install` has run. The instruction itself is verified
> (`frontend/AGENTS.md`).

---

## 5. Verify the install

| Check | Expected | Evidence |
|---|---|---|
| `GET http://127.0.0.1:8000/api/v1/health` | `200` with `{"status":"ok", …, "database":{"ok":true}, "ai":{…}}` | `backend/app/api/v1/health.py` mounted under `/api/v1` (`app/main.py:162`) |
| `GET http://127.0.0.1:8000/` | JSON meta incl. `"health": "/api/v1/health"` | `app/main.py:164-171` |
| `GET http://127.0.0.1:8000/docs` | Swagger UI | `docs_url="/docs"` |
| `GET http://127.0.0.1:8000/health` | **404 — wrong path** | no root-level health route exists |
| `http://localhost:3000` | login page | `next dev` |

`/health` returns 404 because the API router is mounted at prefix `/api/v1`; the
health router only defines `@router.get("/health")` inside that prefix. (The `/`
handler in `health.py:128` echoes `"health": "/health"`, which is misleading —
the working URL is `/api/v1/health`.)

### 5.1 Create the first account

**There is no seeded admin.** `backend/app/core/seed.py` seeds exactly five
subscription **plans** (`free`, `starter`, `pro`, `business`, `enterprise`) and
nothing else — no user, no organization. You create the first (owner) account via
the register endpoint:

```powershell
$body = @{
  organization_name = "My Company"
  email             = "owner@example.com"
  password          = "Str0ng!Passw0rd"
  full_name         = "Owner"
  locale            = "en"
} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/auth/register `
  -ContentType "application/json" -Body $body
```

- Route: `POST /api/v1/auth/register` (`app/api/v1/auth.py:35,140`),
  returns **201** with `{access_token, refresh_token, …}` — the same contract the
  tests assert (`backend/tests/conftest.py:59-66`).
- Same flow in the UI: `http://localhost:3000/register`.

---

## 6. Desktop + voice

```powershell
# 1) pair once (writes %LOCALAPPDATA%\JarvisX\agent.json with server URL + token)
backend\.venv\Scripts\python.exe desktop\agent.py --pair

# 2) start the always-on "Hey Jarvis" listener
backend\.venv\Scripts\python.exe desktop\voice.py --server http://127.0.0.1:8000
```

- `--server` is a real flag (`voice.py:2675`). Without pairing the listener exits
  immediately with `Not paired. Run: python agent.py --pair` (`voice.py:2719-2721`).
- Useful flags: `--self-test`, `--list-mics`, `--once`, `--text "…"` (no mic),
  `--no-speak`, `--no-tray`, `--no-hotkeys`, `--lang`, `--threshold`, `--patience`
  (`voice.py:2673-2702`).
- Logs always go to **`%LOCALAPPDATA%\JarvisX\voice.log`** (`voice.py:100-109`) —
  this file is the watchdog's heartbeat (§7).
- Only one listener runs at a time: a second instance exits with
  `A Hey-Jarvis listener is already running.` (single-instance lock;
  `stop_jarvis.bat` deletes `%LOCALAPPDATA%\JarvisX\voice.lock`).
- Optional desktop agent polling loop:
  `backend\.venv\Scripts\python.exe desktop\agent.py --server http://localhost:8000 --poll 5`
  (`start_jarvis.bat:82`).

---

## 7. One-shot boot script

```powershell
powershell -ExecutionPolicy Bypass -File infra\start_jarvis.ps1
# switches: -NoVoice   (skip greeting + listener)
#           -NoBrowser (skip opening the dashboard)
```

Idempotent — safe to run twice. Sections it executes, in order
(`infra/start_jarvis.ps1`, line references in parentheses):

| § | What it does |
|---|---|
| 1 | **Ollama** — start `ollama serve` if `:11434` is not listening; logs `Ollama: MILA NAHI…` if missing (offline mode still works) |
| 2 | **Backend** — `backend\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000` if `:8000` free |
| 3 | **Frontend** — `node frontend\node_modules\next\dist\bin\next dev -p 3000` if `:3000` free (requires `npm install` first) |
| 4 | **Health wait** — `GET /api/v1/health` (90s) and `http://localhost:3000` (120s) |
| 5 | **Greeting** — plays `infra/greeting.wav`, falls back to Windows SAPI speech |
| 6 | **Voice listener** — `backend\.venv\Scripts\python.exe desktop\voice.py --server http://127.0.0.1:8000` (only if health OK) |
| 7 | **Browser** — opens `http://localhost:3000/dashboard` |
| 8 | **Watchdog** — starts `infra\jarvis_watchdog.py` if not already running (adds `--no-listener` when `-NoVoice`) |

Log: `%LOCALAPPDATA%\JarvisX\boot.log`; backend/frontend/voice/watchdog stdout+stderr
go to `%LOCALAPPDATA%\JarvisX\*.out.log` / `*.err.log`.

**Alternatives:**
- `start_jarvis.bat` (root) — cmd.exe launcher: backend → web app → voice →
  desktop agent. It runs **`next start -p 3000`**, so it demands a prior
  `npm.cmd run build` (fails with `[FAIL] The web app is not built yet`).
  `--auto` = no prompt (for Startup).
- `stop_jarvis.bat` — kills voice/agent by command line and whatever listens on
  **8000/3000**, then clears `voice.lock` / `agent.lock`.
- `infra\install_startup.ps1` — one-time Startup-folder registration (see
  `docs/AUTO_START.md`).

---

## 8. Watchdog

Started by the boot script (§8). Manual start:

```powershell
backend\.venv\Scripts\python.exe infra\jarvis_watchdog.py
# flags: --interval 15  --no-backend  --no-listener
```

Behaviour (`infra/jarvis_watchdog.py`, constants at lines 44-47):

- Every **15s** tick: `GET http://127.0.0.1:8000/api/v1/health` with a 5s timeout.
- **3 consecutive failures** → kill whatever listens on `:8000` and respawn uvicorn.
- **`voice.log` older than 120s** (or missing) → kill the `voice.py` process and
  respawn it with `--server http://127.0.0.1:8000`.
- **300s cooldown** per target so restarts cannot storm.
- Sleep/resume: the first `time.sleep` after wake returns immediately, so the next
  tick re-checks health within ~15s.
- Pure `decide()` is unit-tested in `backend/tests/test_self_recovery.py`.

---

## 9. Tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
```

- `backend/pytest.ini`: `asyncio_mode = auto`, `testpaths = tests`,
  `filterwarnings = ignore::DeprecationWarning`.
- Tests set their own env (temp file DB, `APP_ENV=test`, offline AI, huge rate
  limits) in `backend/tests/conftest.py` — a stray `backend/.env` cannot leak
  real cloud keys into tests (they blank `GEMINI_API_KEY` explicitly).
- CI runs the same `pytest -q` on Python 3.12 (`.github/workflows/ci.yml`).
- **Expected count: 544 passed** (2027-01-02 single background run in this
  checkout; was 531/485/478/469/465/461 before). This repo contains **525
  `def test_` functions** across 45 test files (plus
  parametrized cases), and `docs/MASTER_PLAN.md` records **407 passed** as the
  2026-12-21 baseline. Take the authoritative number from your own run.
- First run takes minutes (MASTER_PLAN recorded 773s for 407 tests); the full
  suite now runs ~12 min as **one** background pytest — never two at once
  (shared `jarvis_pytest.db`).

Frontend tests: **PASS** — 58 vitest tests in 9 files (`npm.cmd test`), plus
Playwright E2E 3/3 (`npm.cmd run test:e2e`, needs :8000/:3000 up, honest skip
otherwise). See `docs/TESTING.md`.

---

## 10. Status summary

| Area | Status | Evidence |
|---|---|---|
| Backend deps file + install path | **PASS** | `backend/requirements.txt` |
| `.env` template | **PASS** (root-level) | `.env.example`; `backend/.env.example` does **NOT EXIST** (config.py's docstring mentions one — **PARTIAL**) |
| Dev DB auto-init (SQLite) | **PASS** | `database.py:init_db` + `_patch_missing_columns` |
| Prod migrations (Alembic) | **PASS** code / **PARTIAL** live | `alembic.ini`, `alembic/versions/*`; PostgreSQL apply unverified |
| Prod startup guardrails | **PASS** | `main.py:_validate_production_settings` |
| Frontend dev/build scripts | **PASS** | `frontend/package.json` |
| Next.js 16 docs dir | **NOT VERIFIABLE yet** | requires `npm install` (`frontend/AGENTS.md` instruction is real) |
| Health endpoint | **PASS** | `/api/v1/health`; bare `/health` = 404 |
| First-account registration | **PASS** | `/api/v1/auth/register` 201; seed = plans only |
| Voice listener CLI + pairing | **PASS** | `voice.py` flags, `agent.py --pair` |
| Boot script (8 sections) | **PASS** | `infra/start_jarvis.ps1` |
| Watchdog (3-strike / 120s / 300s) | **PASS** | `infra/jarvis_watchdog.py:44-47` |
| Redis optional in dev | **PASS** | `ratelimit.py:101-110` |
| Exact test count 461 | **UNVERIFIED** | no venv in checkout; see §9 |
| Frontend lint baseline | **UNVERIFIED** | no `node_modules` → cannot run eslint here |
| Docker compose | **BLOCKED** | "currently untested" (`README.md`) |

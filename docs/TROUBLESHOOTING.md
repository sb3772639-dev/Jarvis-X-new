# JARVIS X — Troubleshooting

> Real symptoms, real causes, real fixes — every path, flag and log string below
> was read from this repository. Status vocabulary: **PASS / FAIL / BLOCKED /
> NOT IMPLEMENTED / PARTIAL**, plus **FIXED** where an issue is already resolved
> in code. Items that could not be reproduced in this checkout are marked
> **UNVERIFIED** explicitly.

Quick triage: `%LOCALAPPDATA%\JarvisX\` holds `boot.log`, `backend.*.log`,
`frontend.*.log`, `voice.log`, `voice.*.log`, `watchdog.*.log`.
`stop_jarvis.bat` stops everything; `start_jarvis.bat` / `infra\start_jarvis.ps1`
start everything.

---

## 1. React hydration mismatch from the Jarvis core animation

**Status: FIXED** (`frontend/src/components/JarvisCore.tsx`, Phase B, commit `30f1207`).

**Symptom** — browser console shows a hydration error (server-rendered HTML does
not match client render) on the login page / Command Center hero, React falls back
to a client-only render, and the dev overlay points at `JarvisCore.tsx`.

**Cause** — the 24 outer-ring tick marks were computed at render time with
`Math.cos` / `Math.sin`. Node (SSR) and Chrome (hydration) can differ in the last
floating-point digit, so the generated SVG coordinates differ → mismatch.
The code documents this at `JarvisCore.tsx:21-22`
("*Math.cos/sin server/client engine me last-digit alag dete hain*") and again at
lines 130-133.

**Fix (already applied)** — coordinates are precomputed **literal** constants in
the `TICKS` array (`JarvisCore.tsx:23-48`), and the JSX only maps over them
(`TICKS.map(...)`, line 133). `docs/MASTER_PLAN.md:75-76` records the same fix.

**Regression warning** — do **not** reintroduce `Math.sin`/`Math.cos` (or any
value derived from them) into server-rendered JSX output. Any computed number in
the rendered tree can diverge between Node and the browser. If you need new
geometry, precompute it once (module scope, identical on both sides) or keep it
out of the SSR path (e.g. `useMemo` after mount / `useEffect`).

---

## 2. Backend feels slow / whole machine under memory pressure

**Status: PARTIAL** — diagnosis exists, mitigation is manual.

**Symptom** — API requests take 30–60s, PowerShell feels hung, the dashboard
stalls; sometimes the voice reply is late too.

**Cause** — this machine is a documented **8 GB RAM, no-GPU** laptop
(`docs/PHASE1_INSPECTION.md:11,44`). The usual RAM/CPU consumers stacking up:
Chrome tabs, Ollama (`qwen2.5:3b` default), video work
(`ffmpeg`/Pillow saturate the CPU — noted in `desktop/voice.py:2159-2163`), plus
backend + frontend + voice listener + watchdog. There is **no idle-worker
shutdown policy** yet (`docs/MASTER_PLAN.md` §2 gap: "CPU/RAM memory monitoring =
health page only").

**Fix**

1. Check free RAM and the biggest processes:
   ```powershell
   Get-Process | Sort-Object WS -Descending | Select-Object -First 15 Name, @{n='MB';e={[int]($_.WS/1MB)}}
   ```
   or open the built-in health page / `GET http://127.0.0.1:8000/api/v1/system-info`
   (returns `ram_gb`, `gpu`, `recommended_models`, `ollama_installed` —
   `backend/app/api/v1/health.py:56`).
2. Close browser tabs / quit Chrome (it is only needed for the optional WhatsApp
   contact import, §8 of `docs/SETUP_GUIDE.md`).
3. Stop Ollama if you are not using local AI (`ollama serve` holds model memory);
   the platform then answers through the offline fallback, clearly labeled.
4. Restart the stack cleanly:
   ```powershell
   .\stop_jarvis.bat            # kills voice/agent + anything on :8000 and :3000
   powershell -ExecutionPolicy Bypass -File infra\start_jarvis.ps1
   ```
5. Expect honest latency: `docs/MASTER_PLAN.md:118-122` records AI replies of
   **6–16s** (network-bound) as the measured baseline — 30–60s is *not* normal,
   that is resource starvation.

---

## 3. `RuntimeError: ... bound to a different event loop` (tests only)

**Status: FIXED (test-only)** — never reproducible in production.

**Symptom** — after adding an async test (or a background task that grabs a DB
session), pytest fails/hangs with
`RuntimeError: ... is bound to a different event loop`.

**Cause** — cross-test `asyncio.Lock` living on a **shared pooled connection**.
pytest gives every test a fresh event loop; a pooled connection's execute-mutex
was bound to the previous loop and the next test contends on it. The exact
scenario is written down in `backend/tests/conftest.py:7-13`
("taskgraph background-persist vs request ne ye pakda tha").

**Fix (already applied, two halves)**

- `backend/tests/conftest.py:17-20` — tests run against a **file DB**
  (`%TEMP%\jarvis_pytest.db`, deleted at the start of every run) with
  `APP_ENV=test`, not `:memory:`.
- `backend/app/core/database.py:_engine_kwargs()` lines 38-43 — when
  `APP_ENV == "test"` the engine gets `poolclass = NullPool`: every checkout is a
  fresh connection, so no lock ever crosses event loops. (`:memory:` URLs still
  get `StaticPool` in dev, lines 36-37.)

**Production** runs a single event loop for the process lifetime, so this state
is never created — the comment says exactly that ("Prod single loop = ye state
kabhi banti hi nahi").

**How to run the suite**

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
```

`backend/pytest.ini` sets `asyncio_mode = auto` and `testpaths = tests`.
Expected result: **544 passed** (2027-01-02 single background run; earlier
checkpoints expected 531/485/478/469/465/461). The repo contains
525 `def test_` functions across 45 files, and `docs/MASTER_PLAN.md` records the
2026-12-21 baseline as 407 passed. Trust your own run's summary line.
If your shell caps foreground commands at 10 minutes, run the suite as **one
background process** (e.g. `powershell -File run_all.ps1`) — never two pytest
processes at once (they share `jarvis_pytest.db`).

If tests hang right after you added one: confirm you did not set `APP_ENV` or
`DATABASE_URL` yourself — `conftest.py` must set them **before any app import**
(lines 7-23) because `settings` is cached at import time.

---

## 4. Backend wedged after sleep/resume

**Status: FIXED** (`backend/app/core/resume.py`, Phase D).

**Symptom** — after closing the lid /hibernating, the API stops answering or
every request errors (`WinError 64` class: "specified network name is no longer
available"), voice says it cannot reach the server.

**Cause** — pooled DB connections and the Redis client keep a TCP session that
died during sleep; the event-loop timers freeze while the wall clock advances.

**Fix (automatic)** — `resume_watcher` runs in the lifespan (started in
`app/main.py:49-54`, **disabled when `APP_ENV=test`** so it cannot dispose the
test DB mid-run). It ticks every `1.0s` and treats a wall-clock gap of
`interval + gap` = **≥6s** as a sleep/freeze signal, then calls
`recover_after_resume()` → `ratelimit.drop_redis_client()` +
`engine.dispose()` (fresh connections on next use).

**Log lines to grep** (exact strings):

```
clock gap 12.3s (cadence 1.0s) — system resume/freeze
resume/freeze detected — DB pool disposed, Redis client reset
```

(`resume.py:64-66` and `resume.py:35-36`; failures log
`resume recovery failed: …`.) Nothing is lost — recovery only resets connections.

**If it still wedges:** the listener side has its own retry
(`desktop/voice.py:2175-2199`): one transient retry after `_RETRY_DELAY_S = 1.5s`
for connection errors (timeouts and HTTP errors are deliberately **not** retried).
Kill the stale process and restart: `stop_jarvis.bat` → `start_jarvis.ps1`, or
let the watchdog handle it (§5).

---

## 5. "Hey Jarvis" voice listener not responding

**Status: PARTIAL (self-healing exists; mic/deps degrade honestly).**

**Check in this order**

1. **Is the log fresh?** `%LOCALAPPDATA%\JarvisX\voice.log` — the watchdog treats
   a file older than **120s** (or missing) as a dead listener and restarts it
   (`infra/jarvis_watchdog.py:45`, `LISTENER_STALE_S = 120.0`). The heartbeat is
   the periodic `wake scan: best score …` line (`voice.py:896`) written every
   **5 seconds of captured audio** (`log_every = max(1, int(5 * rate / CHUNK))`,
   `voice.py:869`). *Note: the watchdog module docstring says "~2.5s"; the code
   says 5s of audio — either way it is far below the 120s threshold.*
   No wake-scan lines at all ⇒ the mic loop is not running (mic missing/denied,
   or the process never got that far).
2. **Is it paired?** An unpaired listener exits immediately with
   `Not paired. Run: python agent.py --pair` (`voice.py:2719-2721`). Pairing
   writes `%LOCALAPPDATA%\JarvisX\agent.json`; re-run:
   `backend\.venv\Scripts\python.exe desktop\agent.py --pair`.
3. **Is a second instance blocked?** Single-instance lock — the second start
   prints `A Hey-Jarvis listener is already running.` (`voice.py:2757-2759`).
   `stop_jarvis.bat` deletes `%LOCALAPPDATA%\JarvisX\voice.lock`.
4. **Server unreachable / transient error?** `run_command_on_server` retries once
   after `_RETRY_DELAY_S = 1.5` (`voice.py:2152`, attempts = 2 at line 2179),
   logging `server unreachable (attempt 1/2): … — retrying in 1.5s`. This exists
   precisely for the first post-sleep connection.
5. **HTTP 401/403** → the listener answers *"I am not paired with the JARVIS X
   server any more. Run pairing again."* (`voice.py:2186-2188`) — re-pair.
6. **Diagnostics:** `voice.py --self-test`, `voice.py --list-mics`, and set
   `mic_device` in `%LOCALAPPDATA%\JarvisX\voice_config.json`.

Watchdog restart logs: `restarting voice listener` and `acted: restart_listener`
(`jarvis_watchdog.py:149,181`), cooldown **300s** between restarts.

---

## 6. `Redis rate limiter unavailable; using per-process limits`

**Status: PASS — expected behaviour, not a failure.**

This single warning (`backend/app/core/ratelimit.py:108`, logged once per process
via `_redis_warned`) means Redis is not reachable and dev has fallen back to
in-memory per-process sliding windows. Rate limiting still works; only the
cross-process/shared guarantee is gone.

- Dev: ignore it, or install/start Redis and set `REDIS_URL` in `backend/.env`
  (template: root `.env.example`) if you want shared limits.
- **Production** is different: with `APP_ENV=production` the same code path raises
  `503 rate-limiter-unavailable` instead of falling back (`ratelimit.py:76-78`
  and `101-106`), and startup validation requires `REDIS_URL`
  (`app/main.py:207-208`).

---

## 7. Gemini DNS failure / provider errors

**Status: PASS (honest fallback chain by design).**

**Symptom** — log line:

```
Provider gemini failed (…) — using offline fallback
```

exact format from `backend/app/modules/ai/providers.py:514`.

**What happens next** (`providers.py:515-530`):

- If `GEMINI_API_KEY` **is** set → it tries local Ollama next and logs
  `Gemini unavailable — answer served by local Ollama` (response carries
  `meta.fallback_from = "gemini"` / `gemini_error`).
- If Ollama also fails → `Ollama fallback also failed (…)` then the deterministic
  offline provider answers (labeled, never blank).
- If the key is **not** set, the request never goes to Gemini at all.

**Fix**

1. Check network/DNS first (`Invoke-WebRequest https://generativelanguage.googleapis.com`).
2. Check `GEMINI_API_KEY` in `backend/.env` — empty means `not_configured`
   (health endpoint reports `ai.gemini.configured`).
3. Model tier matters: `config.py:57-62` records that `-latest`/non-lite flash
   tiers return **503** and `gemini-2.5-*` returns **404** for new accounts —
   the shipped default is `gemini-3.5-flash-lite` with
   `gemini_fallback_model = gemini-flash-lite-latest` auto-retried on 429/503.
4. Verify locally: `GET http://127.0.0.1:8000/api/v1/health` → `ai.ollama`
   tells you whether the local hop is even up.

---

## 8. Port already in use (8000 or 3000)

**Status: PASS (detection + kill both exist).**

**Symptom** — uvicorn logs `error while attempting to bind on address … 8000`
(or Next.js `port 3000 is already in use`), or a stale instance keeps serving old code.

**Find and kill**

```powershell
Get-NetTCPConnection -LocalPort 8000 -State Listen | Select-Object -ExpandProperty OwningProcess | ForEach-Object { Stop-Process -Id $_ -Force }
Get-NetTCPConnection -LocalPort 3000 -State Listen | Select-Object -ExpandProperty OwningProcess | ForEach-Object { Stop-Process -Id $_ -Force }
```

or simply `.\stop_jarvis.bat`, which kills voice/agent by command line plus
whatever listens on **8000 and 3000**, and clears `voice.lock`/`agent.lock`
(`stop_jarvis.bat:12-19`).

**Prevention** — the boot script is idempotent: `infra/start_jarvis.ps1` checks
`Test-Port 8000` / `Test-Port 3000` and logs `pehle se chal raha hai` instead of
starting a duplicate (lines 66, 84). The watchdog does the same kind of
port-kill before respawning the backend (`jarvis_watchdog.py:133-144`).

---

## 9. 401s in the browser after restarting the backend

**Status: PASS (self-healing) → re-login if the refresh also fails.**

**Mechanism** — `frontend/src/lib/api.ts`:

- Sends `Bearer` from localStorage (`jx_access`, `jx_refresh`).
- On any **401** it transparently POSTs `/auth/refresh` with the stored refresh
  token (single-flight, `api.ts:5,64-67`).
- If the refresh call itself returns 401 → `tokens.clear()` (`api.ts:123`) and
  the app shows login again.

**Typical triggers after a restart** — the refresh token is no longer valid:
the database file was recreated/moved, `JWT_SECRET_KEY` changed in `backend/.env`,
or the token expired (refresh TTL default 14 days, `jwt_refresh_ttl_days`).

**Fix** — log in again. If the UI keeps flapping on 401, clear the stored tokens
and reload:

```powershell
# in the browser console on localhost:3000
localStorage.removeItem("jx_access"); localStorage.removeItem("jx_refresh"); location.reload()
```

Voice-side 401/403 is different: the listener tells you to re-pair (§5.5).

---

## 10. `GET /health` returns 404

**Status: PASS — you are using the wrong path.**

The API router is mounted with prefix `/api/v1` (`app/main.py:162`) and the health
router only defines `@router.get("/health")` inside it. Correct URL:

```
http://127.0.0.1:8000/api/v1/health
```

Verified by `backend/tests/test_health.py`, the boot script
(`start_jarvis.ps1:104`), the watchdog (`jarvis_watchdog.py:40`) and
`start_jarvis.bat:19`. A root `/health` 404s. (Traps: the `/` handler in
`health.py:128-135` echoes `"health": "/health"`, and `health.py`'s own route is
`/health` *inside* the `/api/v1` prefix — both are easy to misread.)

---

## 11. Frontend lint noise / `next lint --file` no longer works

**Status: PARTIAL — lint runs, baseline number UNVERIFIED.**

- Lint is plain ESLint now: `frontend/package.json` → `"lint": "eslint"`, config
  `frontend/eslint.config.mjs`, `eslint ^10` + `eslint-config-next 16.5.0`.
- On Windows (cmd/npm), invoke it through the `.cmd` shim:
  ```powershell
  cd frontend
  npx.cmd eslint src\components\JarvisCore.tsx
  npm.cmd run lint          # whole project
  ```
- **Lint baseline (updated 2026-12-23):** the old 53-problem debt was
  burned down to **0 errors / 0 warnings** in Phase G. If you introduce new
  problems, fix your own file first — don't mass-reformat.
- **Phase G status (2026-12-23):** vitest component tests are **DONE**
  (`npm.cmd test` → 30 passed as of 2026-12-30, incl. invite page); the
  Locust load baseline is **PASS (basic)** since 2026-12-25
  (`infra/loadtest/README.md`; multi-machine capacity still pending).
- The claim that `next lint --file` was removed in Next 16 is **UNVERIFIED here**
  (needs `node_modules/next/dist/docs/`). Follow `frontend/AGENTS.md`: read
  `frontend/node_modules/next/dist/docs/` before any frontend change.

---

## 12. Where to look before anything else

| Question | File |
|---|---|
| What is running / what failed at boot | `%LOCALAPPDATA%\JarvisX\boot.log` |
| Backend stdout/stderr | `%LOCALAPPDATA%\JarvisX\backend.out.log` / `.err.log` |
| Voice heartbeat + wake/STT debug | `%LOCALAPPDATA%\JarvisX\voice.log` |
| Voice knobs (threshold, mic, endpointing) | `%LOCALAPPDATA%\JarvisX\voice_config.json` |
| Watchdog actions | `%LOCALAPPDATA%\JarvisX\watchdog.out.log` (`acted: …`, `restarting …`) |
| What is honestly not finished | `docs/KNOWN_GAPS.md`, `docs/MASTER_PLAN.md` |
| Environment variable names (never paste real values) | `.env.example` |

Backend request timing is logged per API call as
`METHOD /path -> status (12.3ms)` (`app/main.py:156-158`) — use it to confirm
whether a slow request is genuinely slow server-side or the browser/network.

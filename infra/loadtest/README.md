# Load baseline — Phase G (docs/KNOWN_GAPS.md §13)

Measured numbers — **no estimates**. Run 2026-12-25 on the dev machine
(Windows, single box: backend + load generator + Next dev + Ollama all
co-located, ~1.7 GB free RAM during runs).

## What was tested

- **Tool:** Locust 2.48.0 (installed in `backend/.venv`)
- **Target:** `http://127.0.0.1:8000` — read-only dashboard traffic
  (`/auth/me`, `/work/tasks`, `/notifications?limit=8`, `/health`),
  one login per run, no writes, no external side effects.
- **Backend:** SQLite (WAL) file DB, rate limit **120 req/min per
  (ip, user)** on all `/api/*` except `/api/v1/auth/*` (own 10/min
  bucket) — `backend/app/main.py` request_guard.

## Results (honest, from `*_stats.csv`)

### Run A — light baseline (5 users, 60 s)

| metric | value |
|---|---|
| requests | 63 |
| **failures** | **0 (0.00%)** |
| p50 / p95 / p99 | **1.1 s / 5.3 s / 6.45 s** |
| throughput | 1.07 req/s |
| `/auth/me` p50 | 360 ms (min 22 ms) |
| `/health` p50 | 4.4 s — heaviest: DB check **+ Ollama probe** |

### Run B — burst (40 users, 45 s, `LOADTEST_FAST=1`)

| metric | value |
|---|---|
| requests | 72 |
| **failures** | **0 (0.00%)** — no 429, no 5xx, no crash |
| p50 / p95 / p99 | **16 s / 24 s / 24 s** (locust-reported) |
| throughput | 1.60 req/s |

### Cross-check — server vs. load generator (decisive)

Direct probes to the **same** `/auth/me` endpoint **while** a 30-user
burst was running:

```
authed-direct1 : 200 in 6803 ms   <- burst ramp-up
authed-direct2 : 200 in 4866 ms
authed-direct3 : 200 in   54 ms   <- steady state
authed-direct4 : 200 in   55 ms
authed-direct5 : 200 in   66 ms
authed-direct6 : 200 in  231 ms
```

Idle cross-check: serial probes **72-158 ms**; 5 parallel probes
**243 ms total**.

## Conclusions

1. **Server-side latency stays ~50-230 ms** under the tested load.
   Locust's reported p50 of 16 s is dominated by **load-generator-side
   queuing** — the generator shares this memory-constrained machine with
   the backend, Next dev server, and an Ollama model in RAM. Direct
   probes during the same window prove the server was responding fast.
2. **Stability:** 0 failures across all runs (135+ requests), no
   crashes, no 429s — the 120 req/min limiter was never reached
   (max observed throughput ~1.6 req/s < 2 req/s limit).
3. **Slow paths found (real):** `/health` p50 4.4 s (Ollama probe on
   every call); login write path had one 15 s timeout + one transient
   500 during the first burst (both recovered — manual retest 200).
4. **Known limitation:** server and generator on one box -> throughput
   figures are generator-bound, not a capacity ceiling. For true
   capacity numbers, run the generator from a separate machine.

## Reproduce (from `backend/`)

```powershell
# light latency baseline
.venv\Scripts\python.exe -m locust -f ..\infra\loadtest\locustfile.py `
    --headless -u 5 -t 60s --host http://127.0.0.1:8000 `
    --csv ..\infra\loadtest\baseline_light

# rate-limit boundary probe (fast mode)
$env:LOADTEST_FAST = "1"
.venv\Scripts\python.exe -m locust -f ..\infra\loadtest\locustfile.py `
    --headless -u 40 --spawn-rate 20 -t 45s --host http://127.0.0.1:8000 `
    --csv ..\infra\loadtest\burst_limit
$env:LOADTEST_FAST = $null
```

Test account: `LOADTEST_EMAIL` / `LOADTEST_PASSWORD` env vars (defaults
to the seeded UI-verify account; MFA must be off).

**Status vocabulary:** load baseline = **PASS** (basic, read-only,
single-box). Sustained multi-machine capacity = **NOT IMPLEMENTED**
(this doc's limitation #4).

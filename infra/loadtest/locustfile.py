"""JARVIS X — load baseline (Phase G, docs/KNOWN_GAPS.md #13).

Answers "how many users / how fast" with MEASURED numbers — no guesses.

Facts encoded here (verified in source):
- All /api/ traffic is rate-limited to `rate_limit_per_minute` (default 120)
  per (ip, user) except /api/v1/auth/* which has its own 10/min bucket
  (backend/app/main.py request_guard, backend/app/core/ratelimit.py).
  One shared session therefore caps at ~2 rps — run 2 measures that boundary.
- Login happens ONCE per run (test_start) so the auth bucket is not burned.
- Reads only: no writes, no external side effects, localhost only.

Runs (from backend/):
  # latency baseline (light)
  .venv\\Scripts\\python.exe -m locust -f ..\\infra\\loadtest\\locustfile.py ^
      --headless -u 5 -t 60s --host http://127.0.0.1:8000 --csv ..\\infra\\loadtest\\baseline_light
  # rate-limit boundary probe (fast mode)
  set LOADTEST_FAST=1  (PowerShell: $env:LOADTEST_FAST="1")
  .venv\\Scripts\\python.exe -m locust -f ..\\infra\\loadtest\\locustfile.py ^
      --headless -u 20 --spawn-rate 10 -t 30s --host http://127.0.0.1:8000 --csv ..\\infra\\loadtest\\burst_limit
"""
import os

import requests
from locust import HttpUser, between, events, task

EMAIL = os.environ.get("LOADTEST_EMAIL", "uiverify-997255@example.com")
PASSWORD = os.environ.get("LOADTEST_PASSWORD", "Str0ng!Passw0rd")
# LOADTEST_FAST=1 → short waits so a burst can actually reach the
# 120 req/min per-(ip,user) limiter and document where 429s begin.
FAST = os.environ.get("LOADTEST_FAST") == "1"

TOKEN: str | None = None


@events.test_start.add_listener
def _login_once(environment, **kwargs):  # noqa: ANN001 — locust passes environment
    """One login per run: /auth/* has its own 10/min bucket; don't waste it."""
    global TOKEN
    host = environment.host or "http://127.0.0.1:8000"
    resp = requests.post(
        f"{host}/api/v1/auth/login",
        json={"email": EMAIL, "password": PASSWORD},
        timeout=10,
    )
    if resp.status_code != 200:
        raise SystemExit(
            f"[loadtest] login failed HTTP {resp.status_code}: {resp.text[:300]}"
        )
    data = resp.json()
    if data.get("mfa_required"):
        raise SystemExit("[loadtest] account has MFA enabled — use an MFA-free test account")
    TOKEN = data.get("access_token")
    if not TOKEN:
        raise SystemExit(f"[loadtest] no access_token in login response: {list(data)}")
    print(f"[loadtest] logged in once as {EMAIL}; token acquired")


class JarvisReadUser(HttpUser):
    """Read-only dashboard traffic: what the UI actually polls."""

    wait_time = between(0.1, 0.4) if FAST else between(1.5, 4.0)

    def _h(self) -> dict:
        return {"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}

    @task(5)
    def auth_me(self):
        self.client.get("/api/v1/auth/me", headers=self._h(), name="/auth/me [authed]")

    @task(4)
    def work_tasks(self):
        self.client.get("/api/v1/work/tasks", headers=self._h(), name="/work/tasks [authed]")

    @task(3)
    def notifications(self):
        self.client.get(
            "/api/v1/notifications?limit=8", headers=self._h(), name="/notifications [authed]"
        )

    @task(1)
    def health(self):
        # Heavier: DB check + Ollama probe — keep weight low on purpose.
        self.client.get("/api/v1/health", name="/health")

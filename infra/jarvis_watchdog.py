"""Process watchdog (spec §15) — backend aur voice listener ko zinda rakhta hai.

Har tick (default 15s):
- backend health: GET :8000/api/v1/health (5s timeout) — 3 lagatar fail
  = backend restart (port wala process kill + uvicorn dobara). Wedged
  backend bhi isi tarah theek hota hai: health jawab nahi deta → kill.
- listener heartbeat: %LOCALAPPDATA%/JarvisX/voice.log mtime — 120s stale
  ya file hi nahi = listener restart (listener har ~2.5s wake-scan line
  likhta hai, toh healthy listener ka mtime hamesha fresh hota hai).
- restart har target par cooldown (300s) — restart-storm nahi.

Sleep-resume yahan khud handle hota hai: system wake ke baad pehla
`time.sleep` turant khatam hota hai aur agla tick health check karta hai
— backend/listener jo sleep me mare hon, 15s me dobara chalu.

`decide()` pure hai (inputs → actions) taake pytest bina kisi process
kill kiye logic lock kare. File ka naam `jarvis_watchdog.py` hai taake
pip ka `watchdog` package na takraye. start_jarvis.ps1 isse start karta
hai.
"""
from __future__ import annotations

import argparse
import logging
import math
import os
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger("jarvis.watchdog")

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
DESKTOP_DIR = ROOT / "desktop"
VENV_PY = BACKEND_DIR / ".venv" / "Scripts" / "python.exe"
HEALTH_URL = "http://127.0.0.1:8000/api/v1/health"
JARVIS_DIR = Path(os.environ.get("LOCALAPPDATA", "")) / "JarvisX"
LISTENER_LOG = JARVIS_DIR / "voice.log"

FAIL_THRESHOLD = 3        # lagatar health fails = restart
LISTENER_STALE_S = 120.0  # voice.log itni der purani = listener mara
RESTART_COOLDOWN_S = 300.0
HEALTH_TIMEOUT_S = 5.0


# ------------------------------------------------------------- decisions
@dataclass
class WatchState:
    backend_fails: int = 0
    last_backend_restart: float | None = None
    last_listener_restart: float | None = None
    actions_done: list[str] = field(default_factory=list)


def decide(state: WatchState, *, backend_ok: bool,
           listener_age: float | None, now: float) -> list[str]:
    """Inputs se actions — pure, no I/O. Caller I/O + restart karta hai.

    `listener_age=None` matlab listener check disabled (NoVoice setup).
    Missing log file = `math.inf` (listener bilkul nahi chal raha).
    `last_*_restart=None` = abhi tak koi restart nahi hua (pehla restart
    hamesha allowed; cooldown sirf do restarts ke beech).
    """
    actions: list[str] = []
    if backend_ok:
        state.backend_fails = 0
    else:
        state.backend_fails += 1
        cooled = (state.last_backend_restart is None
                  or now - state.last_backend_restart >= RESTART_COOLDOWN_S)
        if state.backend_fails >= FAIL_THRESHOLD and cooled:
            actions.append("restart_backend")
            state.backend_fails = 0
            state.last_backend_restart = now
    if listener_age is not None and listener_age >= LISTENER_STALE_S:
        cooled = (state.last_listener_restart is None
                  or now - state.last_listener_restart >= RESTART_COOLDOWN_S)
        if cooled:
            actions.append("restart_listener")
            state.last_listener_restart = now
    return actions


# ------------------------------------------------------------------ I/O
def health_check(url: str = HEALTH_URL,
                 timeout: float = HEALTH_TIMEOUT_S) -> bool:
    """True = backend ne 2xx/200 jawab diya warna False (koi exception
    yahan bahar nahi jata — watchdog ka poora kaam isi par tikta hai)."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:  # noqa: BLE001 — down/timeout/wedge = sab False
        return False


def heartbeat_age(path: Path = LISTENER_LOG,
                  now: float | None = None) -> float | None:
    """voice.log ki age (seconds). File hi nahi = math.inf (listener nahi
    chal raha). Caller `None` disable ke liye alag pass karta hai."""
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return math.inf
    return (time.time() if now is None else now) - mtime


# -------------------------------------------------------------- restarts
def _run_ps(command: str) -> None:
    """PowerShell ek command — kill/port-find wale sab isse jaate hain."""
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
         command],
        capture_output=True, timeout=30, check=False,
    )


def _spawn(args: list[str], cwd: Path, log: Path) -> None:
    """Detached process start (boot script wala hi pattern) — stdout/err
    file par jaate hain taake watchdog restart ka bhi trail rahe."""
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as fh:
        subprocess.Popen(
            args, cwd=str(cwd), stdout=fh, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP
            | getattr(subprocess, "DETACHED_PROCESS", 0),
        )


def restart_backend() -> None:
    """Port 8000 (chaho wedge ho) kill → uvicorn dobara start."""
    logger.warning("restarting backend (:8000)")
    _run_ps(
        "$c = Get-NetTCPConnection -LocalPort 8000 -State Listen "
        "-ErrorAction SilentlyContinue; if ($c) { "
        "Stop-Process -Id $c[0].OwningProcess -Force }")
    time.sleep(1.0)
    py = str(VENV_PY) if VENV_PY.exists() else sys.executable
    _spawn([py, "-m", "uvicorn", "app.main:app",
            "--host", "127.0.0.1", "--port", "8000"],
           BACKEND_DIR, JARVIS_DIR / "backend.out.log")


def restart_listener() -> None:
    """voice.py wala process kill (agar ho) → listener dobara start."""
    logger.warning("restarting voice listener")
    _run_ps(
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        "Where-Object { $_.CommandLine -like '*voice.py*' } | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")
    time.sleep(1.0)
    py = str(VENV_PY) if VENV_PY.exists() else sys.executable
    _spawn([py, str(DESKTOP_DIR / "voice.py"),
            "--server", "http://127.0.0.1:8000"],
           DESKTOP_DIR, JARVIS_DIR / "voice.out.log")


_HANDLERS = {
    "restart_backend": restart_backend,
    "restart_listener": restart_listener,
}


# ----------------------------------------------------------------- loop
def run_once(state: WatchState, *, check_listener: bool = True,
             check_backend: bool = True, now: float | None = None) -> list[str]:
    """Ek tick: check → decide → act. Tests yahan ko monkeypatch karte hain
    (health_check / _HANDLERS) — decide() phir bhi pure rehta hai."""
    ts = time.time() if now is None else now
    backend_ok = health_check() if check_backend else True
    age = heartbeat_age(now=ts) if check_listener else None
    actions = decide(state, backend_ok=backend_ok, listener_age=age, now=ts)
    for action in actions:
        handler = _HANDLERS.get(action)
        if handler:
            handler()
        state.actions_done.append(action)
        logger.warning("acted: %s", action)
    return actions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="JARVIS X process watchdog")
    parser.add_argument("--interval", type=float, default=15.0)
    parser.add_argument("--no-backend", action="store_true",
                        help="backend restart mat karo (sirf listener)")
    parser.add_argument("--no-listener", action="store_true",
                        help="listener restart mat karo (NoVoice setup)")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    logger.info("watchdog up: interval=%.0fs backend=%s listener=%s",
                args.interval, not args.no_backend,
                not args.no_listener)

    state = WatchState()
    while True:
        try:
            run_once(state,
                     check_listener=not args.no_listener,
                     check_backend=not args.no_backend)
        except KeyboardInterrupt:
            logger.info("watchdog stopped")
            return 0
        except Exception as exc:  # noqa: BLE001 — watchdog khud kabhi na mare
            logger.error("watchdog tick failed: %s", exc)
        try:
            time.sleep(args.interval)
        except KeyboardInterrupt:
            logger.info("watchdog stopped")
            return 0


if __name__ == "__main__":
    raise SystemExit(main())

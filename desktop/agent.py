"""JARVIS X — Windows Desktop Agent (secure local controller).

Runs on the user's Windows PC, pairs with the JARVIS X backend using a
shared token, and executes ONLY approved computer-control actions.

Safety model:
  1. COMPUTER_USE_ENABLED must be true on the server.
  2. Every action requires an approval id issued by the backend.
  3. The local operator can pre-approve categories or approve per action.
  4. An emergency stop on the server stops dispatch immediately.
  5. Actions are logged locally AND audited on the server.

Usage:
  python agent.py --server http://localhost:8000 --token <DESKTOP_AGENT_TOKEN>
  python agent.py --pair            # interactive pairing
  python agent.py --self-test       # verify permissions without server
"""
from __future__ import annotations

import argparse
import argparse as _ap
import json
import logging
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [agent] %(message)s",
)
logger = logging.getLogger("jarvis.desktop")

IS_WINDOWS = sys.platform == "win32"
CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "JarvisX"
CONFIG_PATH = CONFIG_DIR / "agent.json"
LOG_PATH = CONFIG_DIR / "agent.log"

# Category-based local policy: which action classes the operator allows.
DEFAULT_POLICY = {
    "open_app": "ask",       # ask = require backend approval each time
    "open_file": "ask",
    "type_text": "deny",     # dangerous by default
    "screenshot": "ask",
    "list_apps": "allow",
    "system_info": "allow",
}


@dataclass
class AgentConfig:
    server_url: str = ""
    token: str = ""
    machine_id: str = field(default_factory=lambda: uuid.getnode().hex)
    policy: dict = field(default_factory=lambda: dict(DEFAULT_POLICY))
    poll_seconds: int = 5
    paired_at: str | None = None

    @classmethod
    def load(cls) -> "AgentConfig":
        if CONFIG_PATH.exists():
            try:
                data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                cfg = cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
                cfg.policy = {**DEFAULT_POLICY, **(data.get("policy") or {})}
                return cfg
            except Exception as exc:
                logger.warning("config corrupt (%s) — using defaults", exc)
        return cls()

    def save(self) -> None:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(
            json.dumps(self.__dict__, indent=2), encoding="utf-8"
        )


# ------------------------------------------------------------------ helpers
def _post_json(url: str, payload: dict, token: str, timeout: int = 15) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json",
            "X-Agent-Token": token,
            "X-Machine-Id": CONFIG.load().machine_id,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def _get_json(url: str, token: str, timeout: int = 15) -> dict:
    req = urllib.request.Request(
        url, headers={"X-Agent-Token": token}, method="GET"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


# ------------------------------------------------------------------ actions
def action_system_info() -> dict:
    import platform

    info = {
        "os": platform.platform(),
        "node": platform.node(),
        "python": platform.python_version(),
        "is_windows": IS_WINDOWS,
    }
    if IS_WINDOWS:
        try:
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
            info["ram_gb"] = round(stat.ullTotalPhys / (1024 ** 3), 1)
        except Exception:
            pass
    return info


def action_list_apps() -> dict:
    """Enumerate installed/start-menu applications (read-only)."""
    apps: list[dict] = []
    if IS_WINDOWS:
        patterns = [
            Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
            Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
        ]
        seen = set()
        for root in patterns:
            if not root.exists():
                continue
            for lnk in root.rglob("*.lnk"):
                name = lnk.stem.strip()
                if name and name.lower() not in seen:
                    seen.add(name.lower())
                    apps.append({"name": name, "path": str(lnk)})
                if len(apps) >= 200:
                    break
    return {"count": len(apps), "apps": apps[:200]}


def action_open_app(target: str) -> dict:
    """Open an application by name/path. Uses Start-Process, no shell injection."""
    if not target or not target.strip():
        return {"ok": False, "error": "empty target"}
    if not IS_WINDOWS:
        return {"ok": False, "error": "only supported on Windows"}

    # Disallow shell metacharacters outright
    if any(c in target for c in ";|&`$><\n\r"):
        return {"ok": False, "error": "target contains forbidden characters"}

    # Try direct path first, then registered app name via PowerShell Start-Process
    p = Path(target)
    if p.exists() and p.suffix.lower() in (".exe", ".bat", ".cmd", ".lnk", ".msc"):
        subprocess.Popen([str(p)], shell=False)
        return {"ok": True, "method": "direct", "target": str(p)}

    ps = (
        "$ErrorActionPreference='Stop'; "
        "Start-Process -FilePath $args[0] -ErrorAction Stop"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps, "x", target],
            check=True, timeout=20, capture_output=True, shell=False,
        )
        return {"ok": True, "method": "start_process", "target": target}
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def action_open_file(target: str) -> os.PathLike | dict:
    if not target:
        return {"ok": False, "error": "empty path"}
    path = Path(target).expanduser()
    # Restrict to user profile + common document dirs (no system dirs)
    allowed_roots = [
        Path.home(),
        Path(os.environ.get("USERPROFILE", Path.home())),
        Path(os.environ.get("OneDrive", "")) if os.environ.get("OneDrive") else None,
        Path(os.environ.get("PUBLIC", "")) / "Documents" if os.environ.get("PUBLIC") else None,
    ]
    allowed_roots = [r for r in allowed_roots if r]
    resolved = path.resolve() if path.exists() else path
    if not any(str(resolved).startswith(str(r.resolve())) for r in allowed_roots if r.exists()):
        return {"ok": False, "error": f"path outside allowed folders: {resolved}"}
    if not path.exists():
        return {"ok": False, "error": "file not found"}
    os.startfile(str(path))  # noqa: S606 - validated path, Windows only
    return {"ok": True, "method": "startfile", "target": str(path)}


def action_screenshot(target: str = "") -> dict:
    """Capture screen to a local file (requires permission each time)."""
    out_dir = CONFIG_DIR / "screenshots"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"shot-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.png"
    try:
        from PIL import ImageGrab  # optional dependency
    except ImportError:
        # Fallback: PowerShell screen capture
        ps = (
            "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
            "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen; "
            "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height; "
            "$g=[System.Drawing.Graphics]::FromImage($bmp); "
            "$g.CopyFromScreen($b.Left,$b.Top,0,0,$bmp.Size); "
            f"$bmp.Save('{out}')"
        )
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                check=True, timeout=30, capture_output=True,
            )
            return {"ok": True, "path": str(out)}
        except subprocess.CalledProcessError as exc:
            return {"ok": False, "error": exc.stderr.decode(errors="replace")[:300]}
    try:
        img = ImageGrab.grab(all_screens=True)
        img.save(out)
        return {"ok": True, "path": str(out)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def action_type_text(target: str) -> dict:
    """Type text via clipboard paste (requires explicit allow policy)."""
    if not IS_WINDOWS:
        return {"ok": False, "error": "Windows only"}
    if not target:
        return {"ok": False, "error": "no text"}
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Set-Clipboard -Value $args[0]", "x", target],
            check=True, timeout=15, capture_output=True,
        )
        # Ctrl+V via SendKeys
        subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Add-Type -AssemblyName System.Windows.Forms; "
             "[System.Windows.Forms.SendKeys]::SendWait('^v')"],
            check=True, timeout=15, capture_output=True,
        )
        return {"ok": True, "note": "text pasted at current cursor position"}
    except subprocess.CalledProcessError as exc:
        return {"ok": False, "error": str(exc)}


ACTIONS = {
    "system_info": lambda t: action_system_info(),
    "list_apps": lambda t: action_list_apps(),
    "open_app": action_open_app,
    "open_file": action_open_file,
    "screenshot": lambda t: action_screenshot(t),
    "type_text": action_type_text,
}


# ------------------------------------------------------------------ approval flow
def local_policy_verdict(action: str) -> str:
    """allow | ask | deny — local operator policy on top of server approvals."""
    return DEFAULT_POLICY.get(action, "ask")


def execute(action: str, target: str, approval_id: str | None) -> dict:
    started = datetime.now(timezone.utc).isoformat()
    if action not in ACTIONS:
        return {"ok": False, "error": f"unknown action '{action}'"}
    if not approval_id and local_policy_verdict(action) in ("ask", "deny"):
        return {
            "ok": False,
            "error": f"action '{action}' requires an approval_id from the server",
        }
    try:
        result = ACTIONS[action](target or "")
    except Exception as exc:
        logger.exception("action %s failed", action)
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    log_event({
        "ts": started, "action": action, "target": target,
        "approval_id": approval_id, "result_ok": bool(result.get("ok")),
    })
    return result


def log_event(event: dict) -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, default=str) + "\n")
    except Exception:
        pass


# ------------------------------------------------------------------ server loop
def pair_interactively(server: str) -> None:
    print("JARVIS X Desktop Agent — pairing")
    token = input("Paste DESKTOP_AGENT_TOKEN from server .env: ").strip()
    if not token:
        print("No token provided — aborting.")
        return
    cfg = AgentConfig.load()
    cfg.server_url = server.rstrip("/")
    cfg.token = token
    cfg.paired_at = datetime.now(timezone.utc).isoformat()
    cfg.save()
    try:
        info = _get_json(f"{cfg.server_url}/api/v1/health", token)
        print(f"✅ Paired. Server status: {info.get('status')} ({info.get('app')})")
    except urllib.error.HTTPError as exc:
        print(f"⚠️ Server reachable but rejected token: HTTP {exc.code}")
    except Exception as exc:
        print(f"⚠️ Could not reach server: {exc}")


def run_loop(cfg: AgentConfig) -> None:
    print(f"Agent polling {cfg.server_url} every {cfg.poll_seconds}s "
          f"(machine={cfg.machine_id[:8]}…) Ctrl+C to stop.")
    failures = 0
    while True:
        try:
            _poll_once(cfg)
            failures = 0
        except KeyboardInterrupt:
            print("\nAgent stopped by user.")
            return
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                print("❌ Token rejected — re-run --pair.")
                return
            failures += 1
            logger.warning("HTTP %s (%s)", exc.code, failures)
        except Exception as exc:
            failures += 1
            logger.warning("poll failed (%s): %s", failures, exc)
        time.sleep(min(cfg.poll_seconds * (2 ** min(failures, 4)), 60))


def _poll_once(cfg: AgentConfig) -> None:
    """Fetch pending approved jobs from the server and execute them.

    Server endpoint contract: GET /api/v1/agents/desktop-jobs
    returns {"jobs": [{"approval_id", "action", "target"}], "emergency_stop": bool}
    """
    jobs = _get_json(
        f"{cfg.server_url}/api/v1/agents/desktop-jobs", cfg.token
    )
    if jobs.get("emergency_stop"):
        logger.info("emergency stop active — not executing anything")
        return
    for job in jobs.get("jobs", []):
        action = job.get("action", "")
        policy = local_policy_verdict(action)
        if policy == "deny":
            logger.info("locally denied: %s", action)
            continue
        if policy == "ask":
            print(f"\n⚠️  Approval required: {action} → {job.get('target')}")
            answer = input("Allow? [y/N] ").strip().lower()
            if answer not in ("y", "yes"):
                continue
        result = execute(action, job.get("target", ""), job.get("approval_id"))
        logger.info("executed %s -> %s", action, result)
        try:
            _post_json(
                f"{cfg.server_url}/api/v1/agents/desktop-jobs/{job['approval_id']}/result",
                {"result": result}, cfg.token,
            )
        except Exception as exc:
            logger.warning("could not report result: %s", exc)


def self_test() -> int:
    print("== Jarvis X Desktop Agent self-test ==")
    print(f"platform      : {sys.platform}")
    print(f"config        : {CONFIG_PATH}")
    print(f"system_info   : {action_system_info()}")
    apps = action_list_apps()
    print(f"list_apps     : {apps['count']} applications found")
    # denied by default
    r = action_open_app("notepad.exe; rm -rf /")
    assert not r.get("ok"), "shell metacharacters must be rejected"
    print("injection guard: OK (metacharacters rejected)")
    r = execute("open_app", "", None)
    assert not r.get("ok")
    print("approval gate  : OK (no approval_id -> refused)")
    print("SELF-TEST PASSED")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _ap.ArgumentParser(description="JARVIS X Windows Desktop Agent")
    parser.add_argument("--server", default="http://localhost:8000")
    parser.add_argument("--token", default="")
    parser.add_argument("--pair", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--poll", type=int, default=5)
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()

    cfg = AgentConfig.load()
    if args.pair:
        pair_interactively(args.server)
        return 0
    if args.token:
        cfg.server_url = args.server.rstrip("/")
        cfg.token = args.token
        cfg.save()
    if not cfg.token or not cfg.server_url:
        print("Not paired. Run: python agent.py --pair")
        return 2
    cfg.poll_seconds = args.poll
    run_loop(cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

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
import fnmatch
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import locks

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [agent] %(message)s",
)
logger = logging.getLogger("jarvis.desktop")

IS_WINDOWS = sys.platform == "win32"
CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "JarvisX"

# Kept alive for the whole process so the OS cannot drop the single-instance lock.
_LOCK_HANDLE = None
CONFIG_PATH = CONFIG_DIR / "agent.json"
LOG_PATH = CONFIG_DIR / "agent.log"

# Category-based local policy: which action classes the operator allows.
# ask   = require backend approval each time (and a local confirm prompt)
# allow = backend approval still required, but no local prompt
# deny  = never execute, even with a server approval
DEFAULT_POLICY = {
    "open_app": "ask",
    "open_file": "ask",
    "type_text": "deny",     # dangerous by default
    "screenshot": "ask",
    "list_apps": "allow",
    "system_info": "allow",
    # --- expanded laptop control ---
    "list_dir": "allow",       # read-only
    "search_files": "allow",   # read-only
    "preview_organize_files": "allow",  # read-only plan; server approval still required
    "organize_files": "ask",  # moves top-level files; server approval required
    "read_file": "ask",        # reads content -> confirm locally
    "create_folder": "ask",
    "move_file": "ask",
    "copy_file": "ask",
    "delete_file": "deny",     # dangerous by default
    "open_url": "ask",
    "close_app": "ask",
    "run_command": "deny",     # dangerous by default — opt-in only
    # --- window management ---
    "list_windows": "allow",   # read-only
    "focus_window": "ask",
    "minimize_window": "ask",
    "maximize_window": "ask",
    "close_window": "ask",
}


@dataclass
class AgentConfig:
    server_url: str = ""
    token: str = ""
    # uuid.getnode() returns an int MAC address — format it as hex ourselves.
    machine_id: str = field(default_factory=lambda: format(uuid.getnode(), "x"))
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
        try:
            return cls()
        except Exception as exc:  # noqa: BLE001 — never let config kill the agent
            logger.warning("config defaults failed (%s) — using empty config", exc)
            return cls(machine_id="unknown", policy=dict(DEFAULT_POLICY))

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

    # NOTE: `powershell -Command "..." extra args` does NOT fill $args -
    # trailing tokens are parsed as part of the command (live-verified).
    # Embed the (metachar-guarded, quote-escaped) target in the script.
    quoted = target.replace("'", "''")
    ps = (
        "$ErrorActionPreference='Stop'; "
        f"Start-Process -FilePath '{quoted}' -ErrorAction Stop"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            check=True, timeout=20, capture_output=True, shell=False,
        )
        return {"ok": True, "method": "start_process", "target": target}
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _allowed_roots() -> list[Path]:
    """User-owned folders the agent may touch (read/write). No system dirs."""
    roots = [
        Path.home(),
        Path(os.environ.get("USERPROFILE", "")) if os.environ.get("USERPROFILE") else None,
        Path(os.environ.get("OneDrive", "")) if os.environ.get("OneDrive") else None,
        (Path(os.environ.get("PUBLIC", "")) / "Documents") if os.environ.get("PUBLIC") else None,
    ]
    return [r for r in roots if r]


def _guard_path(target: str, *, must_exist: bool = True) -> Path | dict:
    """Resolve a path and ensure it stays inside the allowed user folders."""
    if not target or not str(target).strip():
        return {"ok": False, "error": "empty path"}
    path = Path(str(target)).expanduser()
    try:
        # resolve() also neutralises symlinks; abspath normalises '..'
        # even when the path does not exist yet.
        resolved = path.resolve() if path.exists() else Path(os.path.abspath(str(path)))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"invalid path: {exc}"}
    roots = [r for r in _allowed_roots() if r.exists()]
    resolved_s = str(resolved)
    for r in roots:
        rs = str(r.resolve())
        if resolved_s == rs or resolved_s.startswith(rs + os.sep):
            break
    else:
        return {"ok": False, "error": f"path outside allowed folders: {resolved}"}
    if must_exist and not path.exists():
        return {"ok": False, "error": "path not found"}
    return resolved


def action_open_file(target: str) -> dict:
    guard = _guard_path(target)
    if isinstance(guard, dict):
        return guard
    if not IS_WINDOWS:
        return {"ok": False, "error": "only supported on Windows"}
    try:
        os.startfile(str(guard))  # noqa: S606 - validated path, Windows only
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "method": "startfile", "target": str(guard)}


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
        # $args trick doesn't work with -Command (see action_open_app);
        # single-quoted PS literal + '' escape = injection-safe for any text.
        subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"Set-Clipboard -Value '{target.replace(chr(39), chr(39) * 2)}'"],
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


# ------------------------------------------------------- expanded laptop control
def action_list_dir(target: str) -> dict:
    """List a directory inside the allowed user folders (read-only)."""
    guard = _guard_path(target or str(Path.home()))
    if isinstance(guard, dict):
        return guard
    if not guard.is_dir():
        return {"ok": False, "error": "not a directory"}
    entries = []
    try:
        for child in sorted(guard.iterdir(), key=lambda p: p.name.lower()):
            try:
                size = child.stat().st_size if child.is_file() else None
            except OSError:
                size = None
            entries.append({"name": child.name, "dir": child.is_dir(), "size": size})
            if len(entries) >= 500:
                break
    except PermissionError:
        return {"ok": False, "error": "permission denied"}
    return {"ok": True, "path": str(guard), "count": len(entries), "entries": entries}


def action_read_file(target: str) -> dict:
    """Read a text file (<=1 MB) from the allowed user folders."""
    guard = _guard_path(target)
    if isinstance(guard, dict):
        return guard
    if not guard.is_file():
        return {"ok": False, "error": "not a file"}
    try:
        if guard.stat().st_size > 1_000_000:
            return {"ok": False, "error": "file too large (1 MB max)"}
        data = guard.read_bytes()
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    if b"\x00" in data[:4096]:
        return {"ok": False, "error": "binary file — use open_file instead"}
    text = data.decode("utf-8", errors="replace")
    return {"ok": True, "path": str(guard), "content": text[:20000],
            "truncated": len(text) > 20000}


def action_search_files(target: str) -> dict:
    """Find files by name pattern: 'pattern' or 'dir::pattern' (read-only)."""
    if "::" in target:
        root_s, pattern = target.split("::", 1)
    else:
        root_s, pattern = str(Path.home()), target
    guard = _guard_path(root_s)
    if isinstance(guard, dict):
        return guard
    if not guard.is_dir():
        return {"ok": False, "error": "not a directory"}
    pattern = (pattern or "*").strip()
    if any(c in pattern for c in ";|&`$><\n\r"):
        return {"ok": False, "error": "forbidden characters in pattern"}
    skip = {"appdata", "node_modules", ".git", "__pycache__", "$recycle.bin",
            "windows", ".venv", "site-packages"}
    matches: list[str] = []
    for dirpath, dirnames, filenames in os.walk(guard):
        dirnames[:] = [d for d in dirnames if d.lower() not in skip
                       and not d.startswith("$")]
        # Keep the walk shallow enough to stay fast on a laptop.
        if dirpath.count(os.sep) - str(guard).count(os.sep) > 8:
            dirnames[:] = []
            continue
        for fn in filenames:
            if fnmatch.fnmatch(fn.lower(), pattern.lower()):
                matches.append(os.path.join(dirpath, fn))
                if len(matches) >= 200:
                    return {"ok": True, "path": str(guard), "pattern": pattern,
                            "count": len(matches), "matches": matches,
                            "truncated": True}
    return {"ok": True, "path": str(guard), "pattern": pattern,
            "count": len(matches), "matches": matches}


_ORGANIZE_EXTENSIONS = {
    **{ext: "Images" for ext in (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".svg", ".webp", ".tif", ".tiff")},
    **{ext: "Spreadsheets" for ext in (".xls", ".xlsx", ".xlsm", ".csv", ".ods")},
    **{ext: "Presentations" for ext in (".ppt", ".pptx", ".odp")},
    **{ext: "Audio and Video" for ext in (".mp3", ".wav", ".ogg", ".m4a", ".aac", ".flac", ".mp4", ".mov", ".avi", ".mkv", ".wmv", ".webm")},
    **{ext: "Archives" for ext in (".zip", ".rar", ".7z", ".tar", ".gz")},
    **{ext: "Code" for ext in (".py", ".js", ".ts", ".html", ".css", ".json", ".xml", ".sql")},
    **{ext: "Documents" for ext in (".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".md")},
}


def _organization_plan(target: str) -> tuple[Path | None, list[tuple[Path, Path]] | dict]:
    """Plan shallow, extension-based moves without changing the filesystem."""
    folder = _guard_path(target)
    if isinstance(folder, dict):
        return None, folder
    if not folder.is_dir():
        return None, {"ok": False, "error": "not a directory"}

    plan: list[tuple[Path, Path]] = []
    def is_hidden(path: Path) -> bool:
        if path.name.startswith("."):
            return True
        try:
            attributes = getattr(path.stat(), "st_file_attributes", 0)
            hidden_flag = getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0x2)
            return bool(attributes & hidden_flag)
        except OSError:
            return False

    files = sorted(
        (path for path in folder.iterdir()
         if path.is_file() and not is_hidden(path)),
        key=lambda path: path.name.casefold(),
    )
    for source in files:
        category = _ORGANIZE_EXTENSIONS.get(source.suffix.lower(), "Other")
        destination_folder = folder / category
        candidate = destination_folder / source.name
        if candidate.exists():
            original = Path(source.name)
            number = 1
            while True:
                candidate = destination_folder / f"{original.stem} ({number}){original.suffix}"
                if not candidate.exists():
                    break
                number += 1
        safe_candidate = _guard_path(str(candidate), must_exist=False)
        if isinstance(safe_candidate, dict):
            return None, safe_candidate
        candidate = safe_candidate
        plan.append((source, candidate))
    return folder, plan


def action_preview_organize_files(target: str) -> dict:
    """Show where direct child files would go; this action never moves files."""
    folder, result = _organization_plan(target)
    if isinstance(result, dict):
        return result
    return {
        "ok": True,
        "preview_only": True,
        "path": str(folder),
        "count": len(result),
        "items": [{"from": str(src), "to": str(dst)} for src, dst in result],
        "note": "Preview only. No files or folders were changed.",
    }


def action_organize_files(target: str) -> dict:
    """Move direct child files into type folders after server approval.

    Hidden files and subfolders are left alone. Existing names are preserved
    by adding a numeric suffix; nothing is overwritten or deleted.
    """
    folder, result = _organization_plan(target)
    if isinstance(result, dict):
        return result

    moved: list[dict[str, str]] = []
    failed: list[dict[str, str]] = []
    for source, planned in result:
        try:
            planned.parent.mkdir(parents=True, exist_ok=True)
            safe_parent = _guard_path(str(planned.parent))
            if isinstance(safe_parent, dict):
                raise PermissionError(safe_parent["error"])
            # Recalculate in case a destination was added after preview.
            destination = safe_parent / planned.name
            if destination.exists():
                original = Path(source.name)
                number = 1
                while True:
                    destination = planned.parent / f"{original.stem} ({number}){original.suffix}"
                    if not destination.exists():
                        break
                    number += 1
            shutil.move(str(source), str(destination))
            moved.append({"from": str(source), "to": str(destination)})
        except OSError as exc:
            failed.append({"from": str(source), "to": str(planned), "error": str(exc)})
    return {
        "ok": not failed,
        "path": str(folder),
        "moved_count": len(moved),
        "moved": moved,
        "failed": failed,
    }


def action_create_folder(target: str) -> dict:
    """Create a folder (parents included) inside the allowed user folders."""
    guard = _guard_path(target, must_exist=False)
    if isinstance(guard, dict):
        return guard
    try:
        guard.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "path": str(guard), "created": not guard.exists()}


def _split_src_dst(target: str) -> tuple[str, str] | dict:
    """Move/copy target: JSON {"src":..,"dst":..} or 'src -> dst'."""
    t = (target or "").strip()
    if t.startswith("{"):
        try:
            data = json.loads(t)
            return str(data.get("src", "")), str(data.get("dst", ""))
        except (json.JSONDecodeError, AttributeError):
            return {"ok": False, "error": "invalid JSON for src/dst"}
    if " -> " in t:
        src, dst = t.split(" -> ", 1)
        return src.strip(), dst.strip()
    return {"ok": False, "error": 'expected {"src":...,"dst":...} or "src -> dst"'}


def action_move_file(target: str) -> dict:
    pair = _split_src_dst(target)
    if isinstance(pair, dict):
        return pair
    src = _guard_path(pair[0])
    if isinstance(src, dict):
        return src
    dst = _guard_path(pair[1], must_exist=False)
    if isinstance(dst, dict):
        return dst
    if dst.is_dir():
        dst = dst / src.name
    try:
        shutil.move(str(src), str(dst))
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "src": str(src), "dst": str(dst)}


def action_copy_file(target: str) -> dict:
    pair = _split_src_dst(target)
    if isinstance(pair, dict):
        return pair
    src = _guard_path(pair[0])
    if isinstance(src, dict):
        return src
    dst = _guard_path(pair[1], must_exist=False)
    if isinstance(dst, dict):
        return dst
    if dst.is_dir():
        dst = dst / src.name
    try:
        shutil.copy2(str(src), str(dst))
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "src": str(src), "dst": str(dst)}


def action_delete_file(target: str) -> dict:
    """Delete a file/folder. Refuses allowed roots and their top level."""
    guard = _guard_path(target)
    if isinstance(guard, dict):
        return guard
    roots = [r.resolve() for r in _allowed_roots() if r.exists()]
    resolved = guard.resolve()
    if resolved in roots:
        return {"ok": False, "error": "refusing to delete a root folder"}
    if resolved.is_dir() and resolved.parent in roots:
        return {"ok": False,
                "error": "refusing to delete a top-level folder (delete its contents instead)"}
    try:
        if resolved.is_dir():
            shutil.rmtree(resolved)
        else:
            resolved.unlink()
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "deleted": str(resolved)}


def action_open_url(target: str) -> dict:
    """Open an http/https URL in the default browser."""
    url = (target or "").strip()
    if not re.match(r"^https?://", url, re.I):
        return {"ok": False, "error": "only http/https URLs are allowed"}
    if len(url) > 2000:
        return {"ok": False, "error": "URL too long"}
    try:
        import webbrowser

        webbrowser.open(url)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "url": url}


# Processes the agent must never kill, even with an approval.
_PROTECTED_PROCESSES = {
    "csrss.exe", "lsass.exe", "services.exe", "wininit.exe", "winlogon.exe",
    "smss.exe", "system", "svchost.exe", "fontdrvhost.exe", "memcompression",
}


def action_close_app(target: str) -> dict:
    """Close an application by image name (e.g. 'notepad.exe')."""
    name = (target or "").strip()
    if not name or any(c in name for c in ";|&`$><\n\r/\\"):
        return {"ok": False, "error": "invalid app name"}
    if not re.match(r"^[A-Za-z0-9 _.-]+(\.exe)?$", name):
        return {"ok": False, "error": "invalid app name"}
    if not IS_WINDOWS:
        return {"ok": False, "error": "only supported on Windows"}
    if not name.lower().endswith(".exe"):
        name += ".exe"
    if name.lower() in _PROTECTED_PROCESSES:
        return {"ok": False, "error": f"protected process: {name}"}
    try:
        r = subprocess.run(
            ["taskkill", "/IM", name, "/F"],
            capture_output=True, timeout=20, shell=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return {"ok": False, "error": str(exc)}
    if r.returncode != 0:
        err = r.stderr.decode(errors="replace").strip()[:300]
        return {"ok": False, "error": err or "not found / could not close"}
    return {"ok": True, "closed": name}


def action_run_command(target: str) -> dict:
    """Run a program WITHOUT a shell (JSON cmd/args or 'prog arg1 arg2').

    Default policy is deny: the operator must opt in locally AND approve
    server-side. Output is captured and truncated.
    """
    import shlex

    t = (target or "").strip()
    if not t:
        return {"ok": False, "error": "empty command"}
    if t.startswith("{"):
        try:
            data = json.loads(t)
            cmd = str(data.get("cmd", ""))
            args = [str(a) for a in data.get("args", [])]
        except (json.JSONDecodeError, AttributeError):
            return {"ok": False, "error": "invalid JSON for cmd/args"}
    else:
        try:
            parts = shlex.split(t, posix=False)
        except ValueError as exc:
            return {"ok": False, "error": f"cannot parse command: {exc}"}
        parts = [p[1:-1] if len(p) >= 2 and p[0] == p[-1] == '"' else p
                 for p in parts]
        if not parts:
            return {"ok": False, "error": "empty command"}
        cmd, args = parts[0], parts[1:]
    if not cmd or any(c in cmd for c in ";|&`$><\n\r"):
        return {"ok": False, "error": "forbidden characters in command"}
    try:
        r = subprocess.run(
            [cmd, *args], capture_output=True, timeout=60, shell=False,
            text=True, errors="replace",
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "command timed out (60s)"}
    except FileNotFoundError:
        return {"ok": False, "error": f"program not found: {cmd}"}
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": r.returncode == 0, "exit_code": r.returncode,
            "stdout": (r.stdout or "")[:4000],
            "stderr": (r.stderr or "")[:2000]}


# ------------------------------------------------------- window management
def _user32():
    """user32 handle with HWND-safe argtypes (plain ints truncate on 64-bit)."""
    import ctypes
    from ctypes import wintypes

    u = ctypes.windll.user32
    u.EnumWindows.argtypes = (ctypes.c_void_p, wintypes.LPARAM)
    u.EnumWindows.restype = wintypes.BOOL
    u.IsWindow.argtypes = (wintypes.HWND,)
    u.IsWindow.restype = wintypes.BOOL
    u.IsWindowVisible.argtypes = (wintypes.HWND,)
    u.IsWindowVisible.restype = wintypes.BOOL
    u.IsIconic.argtypes = (wintypes.HWND,)
    u.IsIconic.restype = wintypes.BOOL
    u.IsZoomed.argtypes = (wintypes.HWND,)
    u.IsZoomed.restype = wintypes.BOOL
    u.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
    u.GetWindowTextLengthW.restype = ctypes.c_int
    u.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    u.GetWindowTextW.restype = ctypes.c_int
    u.GetWindowThreadProcessId.argtypes = (
        wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    u.GetWindowThreadProcessId.restype = wintypes.DWORD
    u.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    u.ShowWindow.restype = wintypes.BOOL
    u.SetForegroundWindow.argtypes = (wintypes.HWND,)
    u.SetForegroundWindow.restype = wintypes.BOOL
    u.GetForegroundWindow.argtypes = ()
    u.GetForegroundWindow.restype = wintypes.HWND
    u.PostMessageW.argtypes = (
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    u.PostMessageW.restype = wintypes.BOOL
    return u


def _iter_windows() -> list[dict]:
    """Visible top-level windows with a title: [{hwnd, title, pid}]."""
    import ctypes
    from ctypes import wintypes

    u = _user32()
    found: list[dict] = []
    enum_cb = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _on_window(hwnd, _lparam):
        length = u.GetWindowTextLengthW(hwnd)
        if u.IsWindowVisible(hwnd) and length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            u.GetWindowTextW(hwnd, buf, len(buf))
            pid = wintypes.DWORD(0)
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            found.append({"hwnd": int(hwnd), "title": buf.value,
                          "pid": int(pid.value)})
        return True

    u.EnumWindows(enum_cb(_on_window), 0)
    return found


def _process_name(pid: int) -> str:
    """Image name for a PID via QueryFullProcessImageNameW (no psutil)."""
    if not IS_WINDOWS or pid <= 0:
        return ""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.argtypes = (
        wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = (
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD))
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFO
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(260)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf,
                                               ctypes.byref(size)):
            return buf.value.rsplit("\\", 1)[-1]
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _resolve_window(target: str) -> tuple[int | None, dict]:
    """Match ONE visible window by title substring (case-insensitive).

    Ambiguity and misses never act — the operator gets the candidate
    list and must narrow the target (honest, no guessing).
    """
    if not IS_WINDOWS:
        return None, {"ok": False, "error": "only supported on Windows"}
    needle = (target or "").strip().lower()
    if not needle:
        return None, {"ok": False,
                      "error": "empty window title — run list_windows first"}
    matches = [w for w in _iter_windows() if needle in w["title"].lower()]
    if not matches:
        titles = [w["title"] for w in _iter_windows()][:15]
        return None, {"ok": False,
                      "error": f"no visible window matches '{target}'",
                      "visible_windows": titles}
    if len(matches) > 1:
        return None, {"ok": False,
                      "error": (f"{len(matches)} windows match '{target}' "
                                "— narrow the title"),
                      "matches": [{"title": w["title"], "pid": w["pid"]}
                                  for w in matches[:10]]}
    return matches[0]["hwnd"], {"ok": True, "window": matches[0]}


def action_list_windows(target: str = "") -> dict:
    """List visible top-level windows with title, process and pid."""
    if not IS_WINDOWS:
        return {"ok": False, "error": "only supported on Windows"}
    windows = _iter_windows()
    for w in windows:
        w["process"] = _process_name(w["pid"])
    return {"ok": True, "count": len(windows), "windows": windows}


def action_focus_window(target: str) -> dict:
    """Bring ONE window to the foreground (restores it if minimized)."""
    hwnd, base = _resolve_window(target)
    if hwnd is None:
        return base
    u = _user32()
    if u.IsIconic(hwnd):
        u.ShowWindow(hwnd, 9)  # SW_RESTORE
    u.SetForegroundWindow(hwnd)
    time.sleep(0.15)
    focused = bool(u.GetForegroundWindow() == hwnd)
    result = {"ok": focused, "window": base["window"]["title"]}
    if not focused:
        result["error"] = ("window restored but Windows denied foreground "
                           "focus (OS foreground-lock — click it once)")
    return result


def action_minimize_window(target: str) -> dict:
    """Minimize ONE window; verifies the minimized state honestly."""
    hwnd, base = _resolve_window(target)
    if hwnd is None:
        return base
    u = _user32()
    u.ShowWindow(hwnd, 6)  # SW_MINIMIZE
    time.sleep(0.1)
    return {"ok": bool(u.IsIconic(hwnd)), "window": base["window"]["title"]}


def action_maximize_window(target: str) -> dict:
    """Maximize ONE window; verifies the maximized state honestly."""
    hwnd, base = _resolve_window(target)
    if hwnd is None:
        return base
    u = _user32()
    u.ShowWindow(hwnd, 3)  # SW_MAXIMIZE
    time.sleep(0.1)
    return {"ok": bool(u.IsZoomed(hwnd)), "window": base["window"]["title"]}


def action_close_window(target: str) -> dict:
    """Ask ONE window to close gracefully (WM_CLOSE), then verify."""
    hwnd, base = _resolve_window(target)
    if hwnd is None:
        return base
    u = _user32()
    title = base["window"]["title"]
    if not u.PostMessageW(hwnd, 0x0010, 0, 0):  # WM_CLOSE
        return {"ok": False, "window": title, "error": "PostMessageW failed"}
    for _ in range(20):  # up to ~2s for a graceful close
        time.sleep(0.1)
        if not u.IsWindow(hwnd):
            return {"ok": True, "window": title, "closed": True}
    return {"ok": False, "window": title, "closed": False,
            "error": ("window still open after 2s — the app may be asking "
                      "to save; close it manually or approve close_app")}


ACTIONS = {
    "system_info": lambda t: action_system_info(),
    "list_apps": lambda t: action_list_apps(),
    "open_app": action_open_app,
    "open_file": action_open_file,
    "screenshot": lambda t: action_screenshot(t),
    "type_text": action_type_text,
    # expanded laptop control
    "list_dir": action_list_dir,
    "read_file": action_read_file,
    "search_files": action_search_files,
    "preview_organize_files": action_preview_organize_files,
    "organize_files": action_organize_files,
    "create_folder": action_create_folder,
    "move_file": action_move_file,
    "copy_file": action_copy_file,
    "delete_file": action_delete_file,
    "open_url": action_open_url,
    "close_app": action_close_app,
    "run_command": action_run_command,
    # window management (title substring match, never guesses)
    "list_windows": lambda t: action_list_windows(),
    "focus_window": action_focus_window,
    "minimize_window": action_minimize_window,
    "maximize_window": action_maximize_window,
    "close_window": action_close_window,
}


# ------------------------------------------------------------------ approval flow
def local_policy_verdict(action: str, cfg: AgentConfig | None = None) -> str:
    """Return the local policy; unknown actions and invalid values fail closed."""
    policy = cfg.policy if cfg is not None else DEFAULT_POLICY
    verdict = policy.get(action, "deny")
    return verdict if verdict in {"allow", "ask", "deny"} else "deny"


def execute(action: str, target: str, approval_id: str | None,
            cfg: AgentConfig | None = None) -> dict:
    started = datetime.now(timezone.utc).isoformat()
    if action not in ACTIONS:
        return {"ok": False, "error": f"unknown action '{action}'"}
    verdict = local_policy_verdict(action, cfg)
    if verdict == "deny":
        # Local deny is final — even a server approval cannot override it.
        return {
            "ok": False,
            "error": f"action '{action}' is denied by local policy",
        }
    # Even locally pre-approved actions must have a matching server approval.
    if not approval_id:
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


def acquire_single_instance(name: str) -> bool:
    """Two agents polling would both execute the same approved action.

    OS-level lock (see ``locks.py``) — a PID file alone is unsafe because a
    dead PID can be re-issued to an unrelated process.
    """
    global _LOCK_HANDLE
    ok, fh = locks.acquire(name, CONFIG_DIR)
    _LOCK_HANDLE = fh
    return ok


def run_loop(cfg: AgentConfig) -> None:
    if not acquire_single_instance("agent"):
        print("Another desktop agent is already running — not starting a second one.")
        return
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
        policy = local_policy_verdict(action, cfg)
        if policy == "deny":
            logger.info("locally denied: %s", action)
            result = {"ok": False, "declined": True,
                      "error": "action denied by local policy"}
            _report_job_result(cfg, job, result)
            continue
        if policy == "ask":
            print(f"\n⚠️  Approval required: {action} → {job.get('target')}")
            answer = input("Allow? [y/N] ").strip().lower()
            if answer not in ("y", "yes"):
                _report_job_result(cfg, job, {
                    "ok": False, "declined": True,
                    "error": "declined by local operator",
                })
                continue
        result = execute(action, job.get("target", ""),
                         job.get("approval_id"), cfg)
        logger.info("executed %s -> %s", action, result)
        _report_job_result(cfg, job, result)


def _report_job_result(cfg: AgentConfig, job: dict, result: dict) -> None:
    approval_id = job.get("approval_id")
    if not approval_id:
        logger.warning("job had no approval id; result was not reported")
        return
    try:
        _post_json(
            f"{cfg.server_url}/api/v1/agents/desktop-jobs/{approval_id}/result",
            {"result": result}, cfg.token,
        )
    except Exception as exc:
        logger.warning("could not report result for approval %s: %s", approval_id, exc)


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

    # --- expanded laptop control guards ---
    r = action_list_dir(str(Path.home()))
    assert r.get("ok"), f"list_dir on home must work: {r}"
    print(f"list_dir      : OK ({r.get('count')} entries)")

    outside = "C:\\Windows\\System32" if IS_WINDOWS else "/etc"
    r = action_read_file(outside)
    assert not r.get("ok"), "reads outside allowed folders must be rejected"
    r = action_delete_file(outside)
    assert not r.get("ok"), "deletes outside allowed folders must be rejected"
    r = action_delete_file(str(Path.home()))
    assert not r.get("ok"), "deleting a root folder must be rejected"
    print("path guard    : OK (outside/root deletes rejected)")

    r = action_open_url("javascript:alert(1)")
    assert not r.get("ok"), "non-http URLs must be rejected"
    print("url guard     : OK (javascript: rejected)")

    r = action_close_app("lsass")
    assert not r.get("ok"), "protected processes must be refused"
    print("process guard  : OK (protected process refused)")

    # deny-by-default actions refuse without server approval
    for dangerous in ("delete_file", "type_text", "run_command"):
        r = execute(dangerous, str(Path.home()), None)
        assert not r.get("ok"), f"{dangerous} must require approval"
    print("deny policy   : OK (delete/type/run refused without approval)")

    r = action_run_command("")
    assert not r.get("ok")
    print("run_command   : OK (empty command rejected)")

    # auto-start helpers must round-trip without touching the real entry
    st = autostart_status()
    assert autostart_path().name == "JarvisXAgent.bat"
    assert isinstance(st["installed"], bool) and "paired" in st
    body = autostart_content("http://localhost:8000", sys.executable,
                             str(Path(__file__).resolve()),
                             str(Path(__file__).resolve().with_name("voice.py")))
    body.encode("ascii")  # cmd.exe would mangle non-ASCII batch files
    assert "--poll 5" in body and body.startswith("@echo off")
    assert "voice.py" in body and "--lang en-US" in body
    print(f"autostart     : OK (installed={st['installed']}, paired={st['paired']}, ascii=yes, voice=yes)")

    print("SELF-TEST PASSED")
    return 0


def startup_dir() -> Path:
    """The per-user Startup folder (needs NO admin rights)."""
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData/Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def autostart_path() -> Path:
    return startup_dir() / "JarvisXAgent.bat"


def autostart_content(server: str, runner: str, agent_file: str,
                      voice_file: str | None = None) -> str:
    """Build the .bat body. Pure ASCII on purpose: cmd.exe reads batch files
    in the OEM codepage, so a UTF-8 em dash can corrupt the file."""
    srv = server.rstrip("/")
    lines = [
        "@echo off",
        "rem JARVIS X desktop agent - starts at login (installed by agent.py)",
        f'if not exist "{startup_dir()}" mkdir "{startup_dir()}"',
    ]
    # The always-on "Hey Jarvis" listener starts first, in the background.
    if voice_file:
        lines.append(f'start "" /b "{runner}" "{voice_file}" --server {srv} --lang en-US')
    lines += [
        f'"{runner}" "{agent_file}" --server {srv} --poll 5',
        "",
    ]
    text = "\r\n".join(lines)
    text.encode("ascii")  # raises if anything non-ASCII sneaks in
    return text


def install_autostart(server: str | None = None) -> Path:
    """Create a Startup entry so the agent runs at Windows login.

    Written as a plain .bat in the user's own Startup folder — no admin,
    no service, no registry hack. Hidden window via pythonw when available.
    """
    cfg = AgentConfig.load()
    srv = (server or cfg.server_url or "http://localhost:8000").rstrip("/")
    py = sys.executable
    # pythonw.exe keeps the console hidden; fall back to python.exe.
    pyw = py.replace("python.exe", "pythonw.exe")
    runner = pyw if Path(pyw).exists() else py
    agent_file = str(Path(__file__).resolve())
    voice_path = Path(__file__).resolve().with_name("voice.py")
    voice_file = str(voice_path) if voice_path.exists() else None
    path = autostart_path()
    path.write_text(autostart_content(srv, runner, agent_file, voice_file),
                    encoding="ascii", errors="strict")
    logger.info("autostart installed: %s", path)
    return path


def uninstall_autostart() -> bool:
    path = autostart_path()
    if path.exists():
        path.unlink()
        logger.info("autostart removed: %s", path)
        return True
    return False


def autostart_status() -> dict:
    path = autostart_path()
    cfg = AgentConfig.load()
    return {
        "installed": path.exists(),
        "path": str(path),
        "paired": bool(cfg.token),
        "server_url": cfg.server_url,
        "poll_seconds": cfg.poll_seconds,
    }


def main(argv: list[str] | None = None) -> int:
    # Windows consoles (cp1252) crash on emoji/Urdu prints with
    # UnicodeEncodeError — degrade unencodable chars instead of dying
    # (observed: --pair saved the token then traceback-dumped on ✅).
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(errors="replace")
        except (AttributeError, OSError, ValueError):  # noqa: S110
            pass
    parser = _ap.ArgumentParser(description="JARVIS X Windows Desktop Agent")
    parser.add_argument("--server", default="http://localhost:8000")
    parser.add_argument("--token", default="")
    parser.add_argument("--pair", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--poll", type=int, default=5)
    parser.add_argument("--install-autostart", action="store_true",
                        help="run automatically at Windows login")
    parser.add_argument("--uninstall-autostart", action="store_true",
                        help="remove the login auto-start entry")
    parser.add_argument("--status", action="store_true",
                        help="show pairing + auto-start status as JSON")
    parser.add_argument("--voice", action="store_true",
                        help="run the always-on 'Hey Jarvis' voice listener")
    parser.add_argument("--lang", default="en-US",
                        help="voice transcription language (en-US or ur-PK)")
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()

    if args.status:
        print(json.dumps(autostart_status(), indent=2))
        return 0
    if args.uninstall_autostart:
        removed = uninstall_autostart()
        print("autostart removed" if removed else "autostart was not installed")
        return 0
    if args.install_autostart:
        if args.token:
            cfg = AgentConfig.load()
            cfg.server_url = args.server.rstrip("/")
            cfg.token = args.token
            cfg.save()
        path = install_autostart(args.server)
        st = autostart_status()
        print(f"Installed: {path}")
        print(f"Paired   : {st['paired']}  server={st['server_url']}")
        if not st["paired"]:
            print("NOTE: agent is NOT paired yet. Run: python agent.py --pair")
        return 0

    cfg = AgentConfig.load()
    if args.pair:
        pair_interactively(args.server)
        return 0
    if args.token:
        cfg.server_url = args.server.rstrip("/")
        cfg.token = args.token
        cfg.save()
    if args.voice:
        # The always-on listener shares the pairing, so `--pair` covers both.
        import voice  # noqa: PLC0415 — local to the desktop folder

        return voice.main(["--server", cfg.server_url or args.server,
                           "--lang", args.lang])
    if not cfg.token or not cfg.server_url:
        print("Not paired. Run: python agent.py --pair")
        return 2
    cfg.poll_seconds = args.poll
    run_loop(cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

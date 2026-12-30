"""Health, system info and API meta endpoints (public)."""
from __future__ import annotations

import platform
import sys
from datetime import datetime, timezone

from fastapi import APIRouter
from sqlalchemy import text

from app.core.config import settings
from app.core.database import engine

router = APIRouter(tags=["meta"])


@router.get("/health")
async def health() -> dict:
    db_ok = True
    db_error = None
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover
        db_ok = False
        db_error = f"{type(exc).__name__}: {exc}"

    ai = {
        "provider": settings.default_ai_provider,
        "gemini": {
            "configured": bool(settings.gemini_api_key),
            "model": settings.gemini_model,
        },
        "anthropic": {
            "configured": bool(settings.anthropic_api_key),
            "model": settings.anthropic_model,
        },
    }
    try:
        import httpx

        async with httpx.AsyncClient(timeout=2.0) as client:
            r = await client.get(f"{settings.ollama_base_url}/api/version")
            ai["ollama"] = r.status_code == 200
    except Exception:
        ai["ollama"] = False

    status = "ok" if db_ok else "degraded"
    return {
        "status": status,
        "app": settings.app_name,
        "version": "0.1.0",
        "env": settings.app_env,
        "time": datetime.now(timezone.utc).isoformat(),
        "database": {"ok": db_ok, "error": db_error},
        "ai": ai,
    }


@router.get("/system-info")
async def system_info() -> dict:
    """Hardware/software detection used by the AI model recommender."""
    import os

    ram_gb = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / (1024 ** 3), 1) \
        if hasattr(os, "sysconf") else None
    if ram_gb is None:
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
            ram_gb = round(stat.ullTotalPhys / (1024 ** 3), 1)
        except Exception:
            ram_gb = None

    recommended = []
    if ram_gb:
        if ram_gb >= 32:
            recommended = ["qwen2.5:14b", "llama3.1:8b"]
        elif ram_gb >= 16:
            recommended = ["qwen2.5:7b", "llama3.2:3b"]
        elif ram_gb >= 8:
            recommended = ["qwen2.5:3b", "llama3.2:1b", "qwen2.5:0.5b"]
        else:
            recommended = ["qwen2.5:0.5b"]

    return {
        "os": platform.platform(),
        "python": sys.version.split()[0],
        "ram_gb": ram_gb,
        "gpu": _gpu_name(),
        "recommended_models": recommended,
        "ollama_installed": _which("ollama") is not None,
    }


def _gpu_name() -> str | None:
    try:
        import subprocess

        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_VideoController | Select-Object -First 1 -ExpandProperty Name)"],
            capture_output=True, text=True, timeout=10,
        )
        name = out.stdout.strip()
        return name or None
    except Exception:
        return None


def _which(cmd: str) -> str | None:
    import shutil

    return shutil.which(cmd)


@router.get("/")
async def root() -> dict:
    return {
        "name": settings.app_name,
        "api": "v1",
        "docs": "/docs",
        "health": "/health",
    }

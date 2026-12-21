"""Voice control panel API (spec §6) — desktop listener ka asli config aur
log-based live diagnostics.

- GET /voice/status  = koi bhi signed-in user: config + TTS settings +
  mic devices + LIVE input level (voice.log ke wake-scan RMS) + last
  measured latency + listener freshness. Koi fake meter nahi — jo dikhta
  hai wo asli log/file data hai.
- PUT /voice/config  = org.edit: voice_config.json (whitelist + clamp,
  desktop ke load_voice_config() jaisa hi) + audit.
- PUT /voice/tts     = org.edit: voice_settings.json (rate/volume/voice)
  + audit.

Wake/endpoint settings listener ke next restart par apply hoti hain
(honest note response me); mic_device/gain desktop loop khud per-use
re-read karta hai.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.audit import record_audit
from app.core.deps import CurrentUser, CurrentUserDep, DbSession, require_permission
from app.core.errors import ValidationFailed

router = APIRouter(prefix="/voice", tags=["voice"])

ViewDep = CurrentUserDep
ManageDep = Annotated[CurrentUser, Depends(require_permission("org.edit"))]

# Desktop (desktop/voice.py) ke VOICE_CONFIG_DEFAULTS ka mirror — same
# keys, same clamps. Drift ke khilaf test (test_voice_panel.py) dono
# taraf ka expected shape lock karta hai.
CONFIG_DEFAULTS: dict[str, Any] = {
    "wake_threshold": 0.15,
    "wake_need": 1,
    "stt_language": "en-IN",
    "ptt_hotkey": "f8",
    "mic_gain_db": 20.0,
    "mic_device": "",
    "endpoint_pre_s": 5.0,
    "endpoint_fluent_s": 1.0,
    "endpoint_pause_s": 4.5,
}
CONFIG_RANGES: dict[str, tuple[float, float]] = {
    "wake_threshold": (0.05, 0.95),
    "wake_need": (1, 5),
    "mic_gain_db": (0.0, 40.0),
    "endpoint_pre_s": (2.0, 8.0),
    "endpoint_fluent_s": (0.5, 3.0),
    "endpoint_pause_s": (2.0, 6.0),
}
TTS_DEFAULTS: dict[str, Any] = {"rate": 0, "volume": 100, "voice": ""}
TTS_RANGES: dict[str, tuple[float, float]] = {"rate": (-10, 10), "volume": (0, 100)}

_RE_WAKE_SCAN = re.compile(
    r"wake scan: best score (?P<score>[\d.]+), loudest (?P<loudest>[\d.]+)")
_RE_LATENCY = re.compile(r"latency: (?P<body>.+?)(?:\s*\[.*)?$")
_RE_LATENCY_PAIR = re.compile(r"(?P<k>[a-z_0-9]+)=(?P<v>\d+)ms")


def _jarvis_dir() -> Path:
    """%LOCALAPPDATA%/JarvisX — tests monkeypatch isi ko karte hain."""
    return Path(os.environ.get("LOCALAPPDATA", "")) / "JarvisX"


def _read_json(path: Path, defaults: dict) -> dict:
    out = dict(defaults)
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for k in defaults:
                    if k in data:
                        out[k] = data[k]
    except (OSError, json.JSONDecodeError):
        pass
    return out


def _clean_config(raw: dict) -> dict:
    """Whitelist + clamp — desktop load_voice_config() ka hi pattern."""
    unknown = [k for k in raw if k not in CONFIG_DEFAULTS]
    if unknown:
        raise ValidationFailed(
            f"Unknown voice config keys: {', '.join(sorted(unknown))}")
    cfg = dict(CONFIG_DEFAULTS)
    cfg.update(raw)
    for key, (lo, hi) in CONFIG_RANGES.items():
        try:
            cfg[key] = max(lo, min(hi, float(cfg[key])))
        except (TypeError, ValueError):
            cfg[key] = CONFIG_DEFAULTS[key]
    try:
        cfg["wake_need"] = int(cfg["wake_need"])
    except (TypeError, ValueError):
        cfg["wake_need"] = CONFIG_DEFAULTS["wake_need"]
    cfg["stt_language"] = str(cfg.get("stt_language") or "").strip()[:16] or "en-IN"
    cfg["ptt_hotkey"] = str(cfg.get("ptt_hotkey") or "").strip().lower()[:24] or "f8"
    cfg["mic_device"] = str(cfg.get("mic_device") or "").strip()[:80]
    # pause hamesha fluent se ≥0.5s zyada (desktop rule)
    cfg["endpoint_pause_s"] = max(cfg["endpoint_pause_s"],
                                  cfg["endpoint_fluent_s"] + 0.5)
    return cfg


def _clean_tts(raw: dict) -> dict:
    unknown = [k for k in raw if k not in TTS_DEFAULTS]
    if unknown:
        raise ValidationFailed(
            f"Unknown TTS settings keys: {', '.join(sorted(unknown))}")
    out = dict(TTS_DEFAULTS)
    out.update(raw)
    for key, (lo, hi) in TTS_RANGES.items():
        try:
            out[key] = int(max(lo, min(hi, float(out[key]))))
        except (TypeError, ValueError):
            out[key] = TTS_DEFAULTS[key]
    out["voice"] = str(out.get("voice") or "").strip()[:64]
    return out


def _log_tail(path: Path, max_bytes: int = 200_000) -> str:
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _parse_diagnostics() -> dict:
    """voice.log se asli numbers: LIVE mic level + last latency + age."""
    log_path = _jarvis_dir() / "voice.log"
    diag: dict[str, Any] = {
        "listener": {"alive": False, "age_seconds": None,
                     "last_activity_at": None},
        "mic_level": None,
        "latency": None,
    }
    if not log_path.exists():
        return diag
    try:
        age = time.time() - log_path.stat().st_mtime
        diag["listener"] = {
            # wake-scan ~2.5s me ek line likhta hai — 60s ka gap matlab
            # listener ya to band hai ya atka hua (honest, andaza nahi).
            "alive": age < 60,
            "age_seconds": round(age, 1),
            "last_activity_at": time.strftime(
                "%Y-%m-%dT%H:%M:%S", time.localtime(log_path.stat().st_mtime)),
        }
    except OSError:
        pass
    tail = _log_tail(log_path)
    if not tail:
        return diag
    lines = tail.splitlines()
    for line in reversed(lines):
        if diag["mic_level"] is None:
            m = _RE_WAKE_SCAN.search(line)
            if m:
                diag["mic_level"] = {
                    "score": float(m.group("score")),
                    "loudest": float(m.group("loudest")),
                    "at": line[:19] if line[:4].isdigit() else None,
                }
        if diag["latency"] is None:
            m = _RE_LATENCY.search(line)
            if m:
                pairs = {k: int(v) for k, v in
                         _RE_LATENCY_PAIR.findall(m.group("body"))}
                if pairs:
                    diag["latency"] = {**pairs, "raw": line.strip()[:200]}
        if diag["mic_level"] is not None and diag["latency"] is not None:
            break
    return diag


def _mic_devices() -> dict:
    """PyAudio input devices (lazy, guarded — server par na ho to honest)."""
    try:
        import pyaudio  # backend venv = desktop venv (local-first setup)
    except Exception as exc:  # noqa: BLE001 — honest degrade
        return {"available": False, "reason": type(exc).__name__, "devices": []}
    pa = None
    try:
        pa = pyaudio.PyAudio()
        default_name = ""
        try:
            default_name = str(pa.get_default_input_device_info()
                               .get("name", ""))
        except Exception:  # noqa: BLE001
            pass
        devices = []
        for i in range(pa.get_device_count()):
            try:
                info = pa.get_device_info_by_index(i)
            except Exception:  # noqa: BLE001
                continue
            if int(info.get("maxInputChannels", 0) or 0) > 0:
                devices.append({
                    "index": i,
                    "name": str(info.get("name", ""))[:120],
                    "channels": int(info.get("maxInputChannels", 0)),
                    "is_default": bool(default_name)
                    and str(info.get("name", "")) == default_name,
                })
        return {"available": True, "devices": devices,
                "default": default_name[:120]}
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "reason": type(exc).__name__, "devices": []}
    finally:
        if pa is not None:
            try:
                pa.terminate()
            except Exception:  # noqa: BLE001
                pass


class ConfigIn(BaseModel):
    # partial update — sirf diye hue keys badlen. Bounds jaan-boojh ke
    # wide: asli clamp desktop rules ka (_clean_config) yahi karta hai
    # (jaise desktop khud clamp karta hai, waise hi).
    wake_threshold: float | None = None
    wake_need: int | None = Field(default=None, ge=1, le=99)
    stt_language: str | None = Field(default=None, max_length=16)
    ptt_hotkey: str | None = Field(default=None, max_length=24)
    mic_gain_db: float | None = None
    mic_device: str | None = Field(default=None, max_length=80)
    endpoint_pre_s: float | None = None
    endpoint_fluent_s: float | None = None
    endpoint_pause_s: float | None = None


class TtsIn(BaseModel):
    # clamp ranges bhi desktop ke rules se (_clean_tts)
    rate: int | None = None
    volume: int | None = None
    voice: str | None = Field(default=None, max_length=64)


@router.get("/status")
async def voice_status(user: ViewDep) -> dict:
    """Asli config + live log diagnostics (koi simulated value nahi)."""
    d = _jarvis_dir()
    cfg = _clean_config(_read_json(d / "voice_config.json", CONFIG_DEFAULTS))
    tts = _clean_tts(_read_json(d / "voice_settings.json", TTS_DEFAULTS))
    diag = _parse_diagnostics()

    # Offline STT fallback (vosk) ka model folder — asli disk check
    vosk_dir = Path(os.environ.get("LOCALAPPDATA", "")) / "JarvisX" / "models"
    has_offline = any(vosk_dir.glob("vosk*")) if vosk_dir.is_dir() else False

    return {
        "config": cfg,
        "tts": tts,
        "listener": diag["listener"],
        "mic_level": diag["mic_level"],
        "latency": diag["latency"],
        "mic": _mic_devices(),
        "stt": {
            "chain": ["Google Web Speech (en-US/en-PK/ur-PK/hi-IN)",
                      "vosk offline (fallback)"],
            "offline_model": has_offline,
            "language": cfg["stt_language"],
            "note": "Google STT internet mangta hai; offline fallback "
                    "vosk sirf English par.",
        },
        "tts_engine": {
            "engine": "Windows SAPI (local, free)",
            "voice": tts.get("voice") or "(system default)",
        },
        "apply_note": "Wake/endpoint settings agle listener restart par "
                      "apply hoti hain; mic_device/gain live apply hote hain.",
    }


@router.put("/config")
async def update_config(body: ConfigIn, user: ManageDep, db: DbSession) -> dict:
    d = _jarvis_dir()
    d.mkdir(parents=True, exist_ok=True)
    path = d / "voice_config.json"
    current = _clean_config(_read_json(path, CONFIG_DEFAULTS))
    patch = {k: v for k, v in body.model_dump(exclude_none=True).items()}
    if not patch:
        raise ValidationFailed("Koi setting nahi di gayi.")
    merged = _clean_config({**current, **patch})
    path.write_text(json.dumps(merged, indent=2, ensure_ascii=False),
                    encoding="utf-8")
    await record_audit(
        db, organization_id=user.org_id, action="voice.config_updated",
        actor_user_id=user.user_id, entity="voice_config",
        detail={k: merged[k] for k in patch},
    )
    await db.commit()
    return {"config": merged, "updated": sorted(patch),
            "apply_note": "Wake/endpoint settings listener ke next restart "
                          "par apply hongi."}


@router.put("/tts")
async def update_tts(body: TtsIn, user: ManageDep, db: DbSession) -> dict:
    d = _jarvis_dir()
    d.mkdir(parents=True, exist_ok=True)
    path = d / "voice_settings.json"
    current = _clean_tts(_read_json(path, TTS_DEFAULTS))
    patch = {k: v for k, v in body.model_dump(exclude_none=True).items()}
    if not patch:
        raise ValidationFailed("Koi TTS setting nahi di gayi.")
    merged = _clean_tts({**current, **patch})
    path.write_text(json.dumps(merged), encoding="utf-8")
    await record_audit(
        db, organization_id=user.org_id, action="voice.tts_updated",
        actor_user_id=user.user_id, entity="voice_settings",
        detail={k: merged[k] for k in patch},
    )
    await db.commit()
    return {"tts": merged, "updated": sorted(patch),
            "apply_note": "Nayi TTS settings agle bol-ne par apply hongi."}

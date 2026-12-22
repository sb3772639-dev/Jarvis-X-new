# Voice System — "Hey Jarvis" pipeline

Evidence-based documentation: every claim below was verified by reading the code at the
cited file/line reference (line numbers as of this writing). Nothing here is aspirational —
if a capability is missing it is marked **NOT IMPLEMENTED**.

Status vocabulary used in this document: **PASS / FAIL / BLOCKED / NOT IMPLEMENTED / PARTIAL**.

---

## 1. Overview

| Stage | Where it runs | Code |
|---|---|---|
| Wake word (local, offline) | Desktop listener | `desktop/voice.py:792-947` |
| Command capture (adaptive endpoint) | Desktop listener | `desktop/voice.py:721-788` |
| STT (Google cascade + vosk fallback) | Desktop listener | `desktop/voice.py:1538-1579` |
| Local fast path (apps / URLs / chitchat) | Desktop listener | `desktop/voice.py:2010` |
| Orchestrator (guard → tools → reply) | FastAPI backend | `backend/app/api/v1/agents.py:532-618` |
| TTS out (Windows SAPI) | Desktop listener | `desktop/voice.py:1381-1437` |
| Live control panel | Next.js dashboard | `frontend/src/app/dashboard/voice/page.tsx` |

The desktop listener is a separate process from the backend. It pairs with the backend
(`agent.json`, written by `desktop/agent.py --pair`) and authenticates every server call
with an `X-Agent-Token` header (`desktop/voice.py:2169-2174`).

---

## 2. End-to-end data flow

```
microphone (pyaudio, 16 kHz, 80 ms chunks)
   │  desktop/voice.py:87-88 (SAMPLE_RATE, CHUNK), open_mic() :592-678
   ▼
wake scan  — openWakeWord "hey_jarvis" model, local onnxruntime
   │  load_wake_model() :792-802 · wait_for_wake() :834-947
   │  gates: score ≥ wake_threshold (0.15) AND loudest RMS ≥ 50 (:66, :904)
   │  soft-wake path: loud speech + low score → 4 s STT confirmation (:915-947)
   ▼
chime + command capture (adaptive endpoint, max 8 s)
   │  chime() :1440 · record_command() :721-788
   ▼
speech-to-text
   │  transcribe() :1538-1579 — Google Web Speech cascade, then vosk offline
   ▼
┌───────────────────────────────┬──────────────────────────────────────────────┐
│ local fast path (0 LLM calls) │ server dispatch (background thread)          │
│ local_command() :2010-2150    │ _dispatch_bg() :2247 → run_command_on_server │
│ open app/URL, chitchat,       │   :2155 POST /api/v1/agents/voice-command    │
│ media keys, WhatsApp-open     │ backend: agents.py:532 → run_agent()         │
└───────────────┬───────────────┴──────────────────┬───────────────────────────┘
                ▼                                  ▼
        speak(reply)  ◄──── _REPLY_Q / _flush_replies() :2224-2244 (queued reply)
                │
                ▼
        echo guard: drain the mic for the length of the reply (:2244)
```

Server dispatch is non-blocking: the ack ("Samajh gaya…", `desktop/voice.py:2442`) is
spoken while the real work runs in a daemon thread; the reply is queued in `_REPLY_Q`
and flushed inside the wake scan (`wait_for_wake` checks `_REPLY_Q` at `:876`).

---

## 3. Desktop listener — `desktop/voice.py` (~2,700 lines)

### 3.1 Wake word — **PASS**

- Model: `openWakeWord` `hey_jarvis`, ONNX framework; downloaded on first run
  (`:792-802`). Nothing is sent over the network before the wake word (`:5-6` docstring).
- Hard gate: a hit must also be **audible** — `WAKE_MIN_RMS = 50.0` (`:66`) to reject the
  model firing on fan hum. Hits are counted in a sliding **~2.5 s window** instead of
  strictly consecutive frames, because Windows mic buffers drop frames (`:855-861`).
- **Soft wake**: score ≥ `WAKE_SOFT_SCORE` (0.08) with RMS ≥ `WAKE_SOFT_RMS` (80) triggers
  a 4 s audio capture transcribed by STT; the wake is accepted only if the transcript
  contains "jarvis" (Latin or Urdu script) (`:72-78`, `:915-947`). Failures are saved to
  `debug_clips/` (last 20 files, `:1609-1635`).
- Ambient noise floor = median RMS of the last ~48 s of scanning, measured **before** the
  command, so post-wake calibration cannot inflate the threshold (`:843-849`, `:911`).
- Diagnostics: best score/loudest logged every 5 s (`log_every` at `:869`, emitted
  `:895-899`) — this is what the dashboard's "input level" reads (see §5).
- Mic stall self-heal: 8 s of digital zeros raises `MicStalled` (`:82-86`, `:881-885`);
  the loop reopens the microphone up to 5 times with 3 s gaps, else exits with code 4
  (`:2468-2490`).

### 3.2 Microphone open + warm-up — **PASS**

- `open_mic()` probes each candidate device with `_mic_live()` (1.5 s read, peak ≥ 10
  required) because a wedged endpoint can open fine and return exact zeros (`:550-589`).
- Device preference `voice_config.json → mic_device` (index or name substring) is probed
  first, then default input, then all inputs (`:610-641`).
- Start-up retry: 10 attempts × 5 s before giving up (`:2293-2303`, exit code 3).
- `_warmup()` discards the up-to-30 s of digital silence a fresh WASAPI stream delivers
  (`:701-718`).

### 3.3 Command capture (adaptive endpoint) — **PASS**

`record_command()` (`:721-788`) records until the speaker pauses:

| Parameter | Default | Clamp (desktop `load_voice_config`, `:448-458`) |
|---|---|---|
| `endpoint_pre_s` (wait for speech to start) | 5.0 s | 2.0–8.0 |
| `endpoint_fluent_s` (pause after fluent speech) | 1.0 s | 0.5–3.0 |
| `endpoint_pause_s` (max pause, fragmented speech) | 4.5 s | 2.0–6.0, always ≥ fluent + 0.5 |

- Speech threshold = `max(60, noise × 3)` (`:755`) — floor 60 because this mic measures a
  speaking voice at RMS ~50–200 and room noise at 4–30 (comment `:740-745`).
- A capture with < 0.4 s of detected speech is skipped (no STT round trip) and spoken back
  as "Sorry, I did not catch that." (`:2370-2386`).
- Every capture is dumped to `wake_audio/` (last 10 WAVs, `:1583-1606`) for diagnosis.

### 3.4 Speech-to-text — **PASS** (internet required)

- Primary: free Google Web Speech API via `speech_recognition`, `operation_timeout = 20 s`
  (`:1544-1552`).
- Language cascade: configured `stt_language` (default `en-IN`) first, then
  `STT_LANG_CASCADE = ("en-US", "en-PK", "ur-PK", "hi-IN")` (`:1458`, `:1556`).
- `_autogain()` boosts quiet audio to a target peak of ~8000 before STT (`:1484-1504`).
- `_looks_like_speech()` discards noise hallucinations (< 75 % letters/spaces, `:1466-1476`).
- Offline fallback: `vosk-model-small-en-in-0.4` — **English only** (returns `""` for
  non-`en*` languages), and returns `""` when the model folder is missing (`:1507-1535`).
- `RuntimeError` (every attempt hit a network/service error) is raised to the caller and
  spoken as "My speech service is unavailable right now." (`:1576-1578`, `:2395-2399`).

### 3.5 Local fast path — **PASS**

`local_command()` (`:2010`) answers/app-opens without any LLM call: URL apps
(YouTube, Gmail, Facebook, Instagram, Chrome, Google — `:1645-1655`), media keys, YouTube
control, WhatsApp open, window/file actions, and local chitchat. Guard words
(`_GUARD_WORDS`, `:1659`) and business words (`_BUSINESS_WORDS`, `:1661`) keep
"message bhejo"-type and business questions on the server path.

### 3.6 Server dispatch + retry logic — **PASS**

`run_command_on_server()` (`:2155-2221`):

- `POST {server}/api/v1/agents/voice-command`, header `X-Agent-Token`, timeout **180 s**
  (deliberately generous — video renders can queue the LLM for 2+ min, comment `:2159-2163`).
- **`_RETRY_DELAY_S = 1.5`** (`:2152`): exactly **2 attempts**, and the sleep is applied
  only on generic connection errors (e.g. WinError 64 after sleep-resume). `TimeoutError`
  and HTTP errors are **not** retried (`:2185-2202`) — a slow server must not be waited on
  twice.
- HTTP 401/403 → spoken "I am not paired … Run pairing again." (`:2186-2188`).
- If the payload carries `emergency_stop`, the reply is returned as-is (`:2207-2208`).
- Pending approvals are appended to the spoken reply ("…waiting in the Approvals Center",
  `:2211-2218`); the backend only returns approvals that are **still pending**
  (`backend/app/api/v1/agents.py:598-609`), so Authorized mode never gets a false note.

### 3.7 Text-to-speech — **PASS** (Windows only)

- **Persistent engine**: one long-lived PowerShell process running `System.Speech`
  (SAPI), line protocol `SAY <base64> / STATE / PAUSE / RESUME / STOP / RATE / VOLUME /
  VOICE / VOICES / QUIT` (`ENGINE_PS`, `:962-1002`). Script written once to
  `%LOCALAPPDATA%/JarvisX/tts_engine.ps1` (v2 marker; a user-edited v2 file is never
  overwritten, `:1077-1093`).
- Lifecycle: spawn failure → 60 s cooldown (`_ENGINE_SPAWN_COOLDOWN`, `:1007`), crash →
  5 s respawn backoff (`_ENGINE_RESPAWN_BACKOFF`, `:1008`), `READY` banner grace 0.6 s
  (`:1010`).
- `speak()` tries the engine first, then the **legacy one-shot** PowerShell SAPI fallback
  (`_legacy_speak`, `:1400-1437`); if both fail the text is printed — a reply is never
  silently dropped (`:1381-1397`, `:1430-1432`).
- Settings persist in `voice_settings.json`: `rate` −10…10, `volume` 0…100, `voice` name
  (`:1004-1053`) — the same file the backend `PUT /voice/tts` writes (§4).
- Markdown is stripped before speaking, output capped at 1500 chars (`_speakable`,
  `:1374-1378`).

**Other TTS in the repo:** `backend/app/modules/video/tts.py` uses **edge-tts** (internet)
with a Windows SAPI fallback — that engine serves the *video pipeline* only. **No edge-tts
(or pyttsx3/gTTS) is used by the voice listener** (verified: no such import in
`desktop/`).

### 3.8 Hotkeys, tray, emergency stop — **PASS**

Registered in `install_hotkeys()` (`:274-305`) via the `keyboard` library (missing lib →
honest `False`, listener keeps running):

| Hotkey | Action | Code |
|---|---|---|
| `Ctrl+Alt+M` | mic mute / unmute | `:285` → `toggle_mute` `:176` |
| `Ctrl+Alt+T` | push-to-talk (next command needs no wake word) | `:286` → `request_ptt` `:183` |
| `F8` (default `ptt_hotkey`) | push-to-talk, extra hotkey from config | `:400`, `:287-288` |
| `Ctrl+Alt+S` | stop current speech playback | `:289` → `stop_speaking` `:203` |
| `Ctrl+Alt+Shift+E` | emergency stop **activate only** | `:291-296` → `post_emergency_stop` `:222` |

- Push-to-talk is ignored while muted (`:184-186`) and stops current TTS first (`:187`).
- Tray icon (pystray) adds pause/resume, rate/volume bump, dashboard link, quit
  (`start_tray`, `:308-376`); missing pystray/PIL → one log line, loop continues.
- Emergency stop from desktop hits `POST /agents/emergency-stop/agent` — **ACTIVATE only**;
  unlocking requires an authenticated human on the dashboard
  (`backend/app/api/v1/agents.py:707-751`). The hotkey result is reported honestly,
  including failures ("Emergency stop FAILED: …", `:240-242`).

### 3.9 Logging, history, artifacts — **PASS**

| Path | Content | Code |
|---|---|---|
| `%LOCALAPPDATA%\JarvisX\voice.log` | always-on file log (wake scores, STT, latency, replies) | `:99-118` |
| `%LOCALAPPDATA%\JarvisX\voice_history.jsonl` | command + reply per line (`--history`) | `:129`, `:245-271` |
| `%LOCALAPPDATA%\JarvisX\voice_config.json` | wake/STT/end-point debug knobs | `:395-459` |
| `%LOCALAPPDATA%\JarvisX\voice_settings.json` | TTS rate/volume/voice | `:1004-1053` |
| `%LOCALAPPDATA%\JarvisX\wake_audio\` | last 10 wake WAVs | `:1583-1606` |
| `%LOCALAPPDATA%\JarvisX\debug_clips\` | last 20 soft-wake/STT-empty clips | `:1609-1635` |

Latency instrumentation: one structured line per command —
`latency: wake=…ms stt=…ms dispatch=…ms ack=…ms e2e=…ms [verdicts]` — against targets
wake < 500, stt < 1500, ack < 1000, dispatch < 500 ms (`:134-173`). These are *targets
from the spec*, not guarantees (comment `:137`).

---

## 4. Backend API — `backend/app/api/v1/voice.py` (329 lines)

| Endpoint | Auth | Writes | Audit action |
|---|---|---|---|
| `GET /voice/status` | any signed-in user (`CurrentUserDep`, `:35`) | none | — |
| `PUT /voice/config` | `require_permission("org.edit")` (`:36`) | `voice_config.json` | `voice.config_updated` (`:300-305`) |
| `PUT /voice/tts` | `require_permission("org.edit")` | `voice_settings.json` | `voice.tts_updated` (`:322-327`) |

`org.edit` is granted to **admin and owner** only (`backend/app/core/permissions.py:80,
136-164` — it is in neither `_VIEWER`, `_EMPLOYEE_PLUS` nor `_MANAGER_PLUS`).

### What `GET /voice/status` really returns (`:252-285`)

- `config` — `voice_config.json` merged over `CONFIG_DEFAULTS`, then cleaned by
  `_clean_config()` (same whitelist + clamps as the desktop).
- `tts` — `voice_settings.json` merged over `TTS_DEFAULTS`, clamped (`:114-127`).
- `listener` — `{alive, age_seconds, last_activity_at}` derived from **`voice.log` mtime**:
  `alive = age < 60 s` (`:153-161`). This is a freshness heuristic, not a heartbeat
  protocol (**PARTIAL** by design).
- `mic_level` — parsed from the latest `wake scan: best score X, loudest Y` log line
  (`:63-64`, `:168-176`). Real log data; no simulated meter.
- `latency` — parsed from the latest `latency: k=…ms` line, returned as integer ms pairs
  plus `raw` (`:65-66`, `:177-183`).
- `mic` — live **pyaudio** input-device enumeration (index, name, channels, default);
  import failure returns `{available: false, reason, devices: []}` honestly (`:189-227`).
- `stt` — chain description + an on-disk check for a vosk model folder (`:260-278`).
- `tts_engine` — static `{engine: "Windows SAPI (local, free)", voice}` (`:279-282`).
- `apply_note` — wake/endpoint settings apply on the **next listener restart**;
  `mic_device`/gain are re-read per use (`:13-15`, `:283-284`).

### Config whitelist / defaults mirror — **PASS**

`CONFIG_DEFAULTS` (`:41-51`) is a key-for-key mirror of desktop `VOICE_CONFIG_DEFAULTS`
(`desktop/voice.py:396-413`); a drift test locks both sides
(`backend/tests/test_voice_panel.py::test_config_defaults_match_desktop_voice`).

| Key | Default | Backend clamp (`CONFIG_RANGES`, `:52-59`) |
|---|---|---|
| `wake_threshold` | 0.15 | 0.05–0.95 |
| `wake_need` | 1 | 1–5 (int) |
| `stt_language` | `en-IN` | string ≤ 16 |
| `ptt_hotkey` | `f8` | string ≤ 24 (lower-cased) |
| `mic_gain_db` | 20.0 | 0–40 |
| `mic_device` | `""` | string ≤ 80 |
| `endpoint_pre_s` | 5.0 | 2.0–8.0 |
| `endpoint_fluent_s` | 1.0 | 0.5–3.0 |
| `endpoint_pause_s` | 4.5 | 2.0–6.0, forced ≥ fluent + 0.5 |

Unknown keys → `ValidationFailed` (HTTP 422) with the offending key names (`:90-93`);
empty patch → 422 (`:295-296`). Writes are **partial updates**: current file values are
merged with the patch before cleaning (`:294-297`), so a write never resets unmentioned
keys. Same pattern for `PUT /voice/tts` (`:114-127`, `:317-320`).

---

## 5. Frontend — `frontend/src/app/dashboard/voice/page.tsx` (549 lines)

Live panel (`:216-444`), data loaded from `GET /voice/status` and **polled every 4000 ms**
(`:108-112`):

- **Input level (live)** — bar scaled `loudest / 5000 × 100` % from the parsed wake-scan
  RMS (`:241-260`).
- **Last measured latency** — badges for `wake`, `stt`, `dispatch`, `ack`, `e2e`
  (`:267-284`). The desktop also logs `server` and `endpoint` keys; those are returned by
  the API but not rendered.
- **Providers** — STT chain, vosk installed?, TTS engine + voice name (`:286-303`).
- **Wake & mic settings / Speech (TTS)** forms — every input is `disabled={!canEdit}` where
  `canEdit = can("org.edit")` (`:114`, matching the backend gate); only *changed* keys are
  sent so the audit detail stays small (`:120-126`, `:146-156`).
- **Command history** — from `GET /security/audit-logs?action=agent.voice_command&limit=50`
  (`:170-196`), i.e. the backend audit trail, **not** the local `voice_history.jsonl`
  (that file is only readable via `python desktop\voice.py --history`).
- Hotkey reference card and an honest latency card (`:446-495`).

UI-copy drift (observed, **PARTIAL**): the panel text says the RMS is logged "har ~2.5s"
(`:258-259`), but the desktop emits the wake-scan line every **5 s**
(`desktop/voice.py:869, 895-899`); the backend comment makes the same "~2.5 s" claim
(`backend/app/api/v1/voice.py:155-156`). 2.5 s is the wake *hit window*, not the log
interval. The 60 s `alive` threshold is unaffected.

---

## 6. Backend ↔ desktop entry point

`POST /api/v1/agents/voice-command` (`backend/app/api/v1/agents.py:532-618`) is the only
server side of the voice pipeline:

- Auth: paired desktop agent token (`_desktop_org_from_request`).
- Emergency stop checked first → `{status: "stopped", emergency_stop: true, reply: …}`.
- Executes as the organization's **active owner** (`_resolve_actor`), so a voice command
  can never outrank the org's real roles (comment `:537-540`).
- Runs `run_agent(..., voice=True)` — injection guard, RBAC, approval gates, audit and
  emergency stop all apply (same orchestrator as the chat UI; see `docs/AGENT_SYSTEM.md`).
- Audit `agent.voice_command` with truncated `text`/`reply` (`:588-595`) — this is what
  the Voice Assistant history page displays.
- Never raises a 500 for a voice failure: returns `{status: "error", reply: "Sorry — …"}`
  (`:580-583`).

---

## 7. Tests (backend)

All counts are `def test_` occurrences; `test_taskgraph.py` is the only parametrized file
in `backend/tests`, so these equal collected test cases.

| File | Tests | Covers |
|---|---|---|
| `backend/tests/test_voice.py` | 5 | voice-command auth, tenant scoping, e-stop, honest replies |
| `backend/tests/test_voice_panel.py` | 10 | status log parsing, clamps, unknown-key 422, viewer read-only, desktop/default mirror |
| `backend/tests/test_voice_phase23.py` | 12 | adaptive endpoint, latency log, offline STT, dispatch/flush, media replies |
| `backend/tests/test_voice_controls.py` | 32 | hotkeys, mute/PTT, TTS engine lifecycle, gain/autogain, wake settings, soft-wake clips |
| `backend/tests/test_voice_replies.py` | 4 | instant voice replies (trading/dropship/multi-step honesty) |
| **Total** | **63** | |

**FAIL / NOT IMPLEMENTED (tests):** there is no automated test of a real microphone
round-trip (speak → wake → STT → reply) — it requires physical hardware/human speech
(`docs/KNOWN_GAPS.md` §19, §36).

---

## 8. Known limits — honest status

| Item | Status | Evidence |
|---|---|---|
| Wake word detection offline/local | **PASS** | `desktop/voice.py:5-6`, `:792-802` |
| STT (Google Web Speech) | **PASS** — needs internet; audio leaves the machine | `:7-8`, `:1544-1559` |
| Roman Urdu **speech** recognition | **NOT IMPLEMENTED** — no free recognizer supports it; code offers `ur-PK` Urdu-script STT instead | `:19-21` docstring; cascade `:1458` |
| Offline STT fallback | **PARTIAL** — vosk en-IN model only, only for `en*` languages, absent model → empty string | `:1507-1535` |
| TTS | **PASS** on Windows (SAPI); non-Windows prints the reply | `:1390-1392` |
| Speaker → mic loopback E2E automation | **NOT IMPLEMENTED** — environmental: Windows AEC cancels speaker audio; only a human at the mic verifies it | `docs/KNOWN_GAPS.md` §19 (`:694-729`) |
| Wake-word accuracy guarantee | **PARTIAL** — thresholds are debug knobs (0.15 / 1 hit); false wakes and misses are diagnosed via `voice.log` + `wake_audio/`, not eliminated | `:396-413`, `:1583` |
| Listener-alive telemetry | **PARTIAL** — 60 s log-mtime heuristic | `backend/app/api/v1/voice.py:153-161` |
| Config applied live from dashboard | **PARTIAL** — wake/endpoint/stt settings apply on listener restart; `mic_device`/gain re-read per use | `voice.py:13-15`, `:283-284` |
| Emergency-stop unlock by voice | **NOT IMPLEMENTED (by design)** — hotkey/tray activate only | `agents.py:711-717` |
| Backend `pyaudio` device list | **PARTIAL** — depends on the backend host having audio hardware; degrades to `{available:false}` | `voice.py:189-227` |

Operational note: the backend reads the *same* `%LOCALAPPDATA%\JarvisX` files only when it
runs on the same Windows machine as the listener (the code comments this "local-first
setup", `backend/app/api/v1/voice.py:192`). On a separate host the panel would read that
host's empty directory — **not implemented**: there is no file-sync or agent-relayed
config channel.

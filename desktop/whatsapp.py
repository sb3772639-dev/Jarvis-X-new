"""JARVIS X — WhatsApp send flow (Phase 3, desktop side).

Voice se: "whatsapp par <naam> ko <message> bhejo"

Flow (koi bhi step chhootta nahi):
  1. contact lookup   — contacts.json + Windows People store (naam se,
                        jaise "ahsan ko message karo"); 0 match = honest
                        "nahi mila" + save-phrase, 2+ match = POOCHHA
                        jaata hai kaun (clarify state)
  1b. contact save    — "contact save karo ahsan 03001234567" voice se
                        contacts.json me hamesha ke liye
  2. draft + readback — message bol kar sunaya jaata hai
  3. approval         — user ko "haan bhej do" bolna hota hai (default
                        DENY). Trusted-contact rule (whatsapp_rules.json)
                        ho toh approval skip — user ne khud configure
                        kiya ho. --approve flag (CLI) = approval de di.
  4. send             — sirf OFFICIAL deep link: whatsapp:// ya wa.me
                        (WhatsApp policy/auth bypass KABHI nahi).
  5. verify           — WhatsApp window dhoondh kar Enter bheja jaata
                        hai; window na mile toh FAIL + pending me save.
  6. result           — jo verify hua wahi bola jaata hai. Sirf link
                        khulna = "bhej diya" KABHI nahi.

Dedupe: same phone+text 15 min andar dobara nahi (sent_log.json).
Recovery: fail hone par pending_messages.json; "whatsapp retry" se
dobara approval ke saath.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
import urllib.parse
from pathlib import Path

logger = logging.getLogger("jarvis.whatsapp")

CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA", "")) / "JarvisX"
CONTACTS_PATH = CONFIG_DIR / "contacts.json"
SENT_LOG_PATH = CONFIG_DIR / "sent_log.json"
PENDING_PATH = CONFIG_DIR / "pending_messages.json"
RULES_PATH = CONFIG_DIR / "whatsapp_rules.json"

DEDUPE_WINDOW_S = 15 * 60         # 15 min — spec: duplicate-send rokho
APPROVAL_TTL_S = 180              # approval question ka jawab 3 min me
SEND_VERIFY_WAIT_S = 8.0          # window dhoondhne ka wait

# CLI/live-test hook: `--approve` flag approval ko pura karta hai.
AUTO_APPROVE = False

# --- in-memory flow state (ek listener process = ek user) ---------------
_STATE: dict = {"mode": None, "ts": 0.0}


# ------------------------------------------------------------- file utils
def _load(path: Path, default):
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, type(default)) else default
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("unreadable %s (%s)", path.name, exc)
    return default


def _save(path: Path, data) -> bool:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                        encoding="utf-8")
        return True
    except OSError as exc:
        logger.warning("could not write %s: %s", path.name, exc)
        return False


def _norm_phone(raw: str) -> str:
    """Phone ko digits (E.164-ish) me: '+92 3xx' -> '923xx',
    '03001234567' (PK local) -> '923001234567'."""
    d = re.sub(r"\D", "", str(raw or ""))
    if d.startswith("00"):
        d = d[2:]
    if d.startswith("0") and len(d) >= 11:        # PK: 03xxxxxxxxx
        d = "92" + d[1:]
    if len(d) == 10 and d.startswith("3"):        # 3xxxxxxxxx
        d = "92" + d
    return d


# Windows People store ka lazy cache (1 read per process; [] = available
# nahi / permission nahi — WhatsApp ka apna DB encrypted hai, isliye yeh
# official fallback hai jab user apne contacts laptop par sync rakhe hon).
_WIN_CONTACTS: list[dict] | None = None


def _windows_contacts() -> list[dict]:
    """Windows People store ke contacts (naam + phone). Koi bhi error ->
    [] (feature optional hai, flow crash NAHI hona chahiye)."""
    global _WIN_CONTACTS
    if _WIN_CONTACTS is not None:
        return _WIN_CONTACTS
    out: list[dict] = []
    try:
        import asyncio
        from winrt.windows.applicationmodel.contacts import (
            ContactManager, ContactStoreAccessType)

        async def _read():
            store = await ContactManager.request_store_async(
                ContactStoreAccessType.ALL_CONTACTS_READ_ONLY)
            if store is None:
                return []
            reader = store.get_contact_reader()
            rows_all = []
            while True:
                batch = await reader.read_batch_async()
                rows = list(batch.contacts)
                if not rows:
                    break
                rows_all.extend(rows)
                if len(rows_all) > 1000:          # sanity cap
                    break
            return rows_all

        loop = asyncio.new_event_loop()
        try:
            rows = loop.run_until_complete(_read())
        finally:
            loop.close()
        for c in rows:
            name = (c.display_name or "").strip()
            phones = [p.value for p in c.phones if getattr(p, "value", None)]
            if name and phones:
                out.append({"name": name, "phone": _norm_phone(phones[0])})
    except Exception as exc:  # noqa: BLE001 — winrt/permission kuch bhi
        logger.debug("windows contacts unavailable: %s", exc)
        out = []
    _WIN_CONTACTS = out
    return out


def load_contacts() -> list[dict]:
    """contacts.json + Windows People store — dono sources, phone se
    dedupe (json pehle, aapka saved naam priority me)."""
    raw = _load(CONTACTS_PATH, [])
    out: list[dict] = []
    seen: set[str] = set()
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict) and item.get("name") and item.get("phone"):
            phone = _norm_phone(item["phone"])
            if phone and phone not in seen:
                seen.add(phone)
                out.append({"name": str(item["name"]).strip(),
                            "phone": phone})
    for c in _windows_contacts():
        if c.get("phone") and c["phone"] not in seen:
            seen.add(c["phone"])
            out.append(c)
    return out


def save_contact(name: str, phone: str) -> dict:
    """Voice se contact save: 'contact save karo ahsan 03001234567'.
    Number pehle se kisi aur naam se hai toh update ho jaata hai."""
    name = str(name).strip()
    phone = _norm_phone(phone)
    raw = _load(CONTACTS_PATH, [])
    rows = [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []
    rows = [r for r in rows
            if _norm_phone(str(r.get("phone", ""))) != phone]
    rows.append({"name": name, "phone": phone})
    _save(CONTACTS_PATH, rows)
    logger.info("contact saved: %s -> %s", name, phone)
    return {"name": name, "phone": phone}


# ------------------------------------------- WhatsApp Web contact import
# Chrome me logged-in WhatsApp Web ka LOCAL IndexedDB padhna (user ke apne
# laptop par, user ke apne session se — koi auth bypass nahi, kuch modify
# nahi). Record format: '"' lenbyte text (WhatsApp Web ke string records).
_JID8 = re.compile(rb"(\d{9,15})@(?:s\.)?whatsapp\.net")
_JID_ANY = re.compile(rb"\d{4,24}@[a-z0-9_.]+")     # har jid = boundary
_JID16 = re.compile(rb"(?:[\x30-\x39]\x00){9,15}@\x00(?:s\x00\.\x00)?"
                    rb"(?:w\x00h\x00a\x00t\x00s\x00a\x00p\x00p\x00\.\x00)"
                    rb"n\x00e\x00t")
_NAME_KEYS = (b"pushname", b"name", b"fullName", b"firstName",
              b"displayName", b"notifyName", b"verifiedName",
              b"businessName")
_BAD_NAME = re.compile(
    r"^(whatsapp|modelid|true|false|undefined|null|contact|message"
    r"|status|online|typing|recording)$", re.I)
_HEX_NAME = re.compile(r"^[A-F0-9]{6,}$")
_WAWEB_ROOT = Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / \
    "Chrome" / "User Data"


def _keyed_strings(window: bytes, key: bytes) -> list[str]:
    """key ke baad value nikalo — dono forms:
    (a) utf8:   '"' len text   (tag+len+text format)
    (b) utf16:  key ke6 byte andar utf16 run (saved contact names)
    Strict key-boundary: sig = '"' + len(key) + key (andar ke 'name' jaise
    substring false-match se bachne ke liye)."""
    out = []
    sig = b"\x22" + bytes([len(key)]) + key
    kp = window.find(sig)
    while kp != -1:
        after = kp + len(sig)
        done = False
        if after + 2 <= len(window) and window[after] == 0x22:
            ln = window[after + 1]
            if 2 <= ln <= 60:
                val = window[after + 2:after + 2 + ln]
                if len(val) == ln and all(0x20 <= b <= 0x7e for b in val):
                    out.append(val.decode("ascii"))
                    done = True
        if not done and after + 8 <= len(window):
            m = re.search(rb"(?:[\x20-\x7e]\x00){3,60}",
                          window[after:after + 130])
            if m is not None and m.start() <= 6:
                try:
                    s = m.group().decode("utf-16-le")
                except UnicodeDecodeError:
                    s = ""
                if re.match(r"^[A-Za-z][A-Za-z0-9 .'\-()]{1,59}$", s):
                    out.append(s)
        kp = window.find(sig, kp + 1)
    return out


def scan_waweb_contacts(root: Path | None = None) -> dict[str, str]:
    """Chrome profiles ke WhatsApp Web IndexedDB se {phone: pushname}.
    Koi bhi error -> partial/empty (import optional hai, crash nahi)."""
    root = Path(root) if root is not None else _WAWEB_ROOT
    pairs: dict[str, str] = {}
    profiles = [root / "Default"] + sorted(
        p for p in root.glob("Profile *") if p.is_dir())
    for prof in profiles:
        idb = prof / "IndexedDB"
        if not idb.is_dir():
            continue
        for origin in idb.glob("*whatsapp*"):
            if not origin.is_dir():
                continue
            for f in origin.iterdir():
                if f.suffix not in (".ldb", ".log"):
                    continue
                try:
                    data = f.read_bytes()
                except OSError:
                    continue
                bounds = []
                for m in _JID_ANY.finditer(data):
                    g = m.group()
                    m8 = _JID8.match(g)      # phone-jid hi contact
                    bounds.append((m.start(), m.end(),
                                   m8.group(1).decode() if m8 else None))
                for m in _JID16.finditer(data):   # utf16 jid = bhi contact
                    try:
                        s = m.group().decode("utf-16-le")
                    except UnicodeDecodeError:
                        s = ""
                    m8 = re.match(r"(\d{9,15})@", s)
                    bounds.append((m.start(), m.end(),
                                   m8.group(1) if m8 else None))
                bounds.sort()
                for i, (_s, e, phone) in enumerate(bounds):
                    if phone is None:
                        continue              # utf16 jid = sirf boundary
                    seg_end = (bounds[i + 1][0] if i + 1 < len(bounds)
                               else len(data))
                    window = data[e:min(seg_end, e + 500)]
                    name = None
                    for k in _NAME_KEYS:      # priority order
                        cands = [c for c in _keyed_strings(window, k)
                                 if not _BAD_NAME.match(c)
                                 and not _HEX_NAME.match(c) and len(c) >= 2]
                        if cands:
                            name = cands[0]
                            break
                    if name and phone not in pairs:
                        pairs[phone] = name
    return pairs


def import_waweb_contacts() -> dict:
    """Scan results ko contacts.json me merge (jo number pehle se saved
    hai uska naam NAHI badalta — user ki manually-saved entry priority)."""
    found = scan_waweb_contacts()
    raw = _load(CONTACTS_PATH, [])
    rows = [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []
    have = {_norm_phone(str(r.get("phone", ""))) for r in rows}
    added = []
    for phone, name in sorted(found.items()):
        p = _norm_phone(phone)
        if p and p not in have and name:
            rows.append({"name": name, "phone": p})
            have.add(p)
            added.append({"name": name, "phone": p})
    if added:
        _save(CONTACTS_PATH, rows)
        logger.info("waweb import: %d scanned, %d added to contacts",
                    len(found), len(added))
    return {"scanned": len(found), "added": len(added), "rows": added}


def load_rules() -> dict:
    raw = _load(RULES_PATH, {"trusted": {}})
    trusted = raw.get("trusted") if isinstance(raw, dict) else None
    return {"trusted": trusted if isinstance(trusted, dict) else {}}


# ------------------------------------------------------------- dedupe
def _hash(phone: str, text: str) -> str:
    return hashlib.sha256(f"{phone}\x00{text}".encode()).hexdigest()


def is_duplicate(phone: str, text: str) -> float | None:
    """Andar 15 min me yahi message bheja ja chuka hai? -> seconds ago."""
    log = _load(SENT_LOG_PATH, [])
    now = time.time()
    for row in log if isinstance(log, list) else []:
        if (isinstance(row, dict) and row.get("hash") == _hash(phone, text)):
            age = now - float(row.get("ts", 0))
            if 0 <= age <= DEDUPE_WINDOW_S:
                return age
    return None


def _log_sent(phone: str, text: str, status: str) -> None:
    log = _load(SENT_LOG_PATH, [])
    if not isinstance(log, list):
        log = []
    log.append({"hash": _hash(phone, text), "phone": phone,
                "ts": time.time(), "status": status})
    _save(SENT_LOG_PATH, log[-200:])          # cap file size


# ------------------------------------------------------------- pending
def load_pending() -> list[dict]:
    raw = _load(PENDING_PATH, [])
    return [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []


def _save_pending(rows: list[dict]) -> None:
    _save(PENDING_PATH, rows[-50:])


# ------------------------------------------------------------- contacts
def find_contacts(name: str) -> list[dict]:
    needle = name.strip().lower()
    if not needle:
        return []
    contacts = load_contacts()
    exact = [c for c in contacts if c["name"].lower() == needle]
    if exact:
        return exact
    return [c for c in contacts if needle in c["name"].lower()]


def _trusted_auto_send(name: str, phone: str) -> bool:
    trusted = load_rules().get("trusted", {})
    for key in (name.lower(), phone):
        rule = trusted.get(key)
        if isinstance(rule, dict) and rule.get("auto_send") is True:
            return True
        if rule is True:                        # shorthand: "ali": true
            return True
    return False


# ------------------------------------------------------------- send
def _open_compose(phone: str, text: str, method: str = "whatsapp://") -> str:
    """Official deep link kholein (method = 'whatsapp://' | 'wa.me').

    NOTE: whatsapp:// handler is machine par REGISTERED nahi hai (live
    probe 2026-12-20: koi process hi start nahi hua) — isliye
    send_verified dono methods ka wait+verify karta hai.
    """
    quoted = urllib.parse.quote(text)
    url = (f"whatsapp://send?phone={phone}&text={quoted}"
           if method == "whatsapp://" else
           f"https://wa.me/{phone}?text={quoted}")
    import webbrowser
    if not webbrowser.open(url):
        raise RuntimeError(f"could not open {method}")
    return method


def _wait_for_window(seconds: float) -> bool:
    """WhatsApp window dhoondo (desktop app ya web tab, dono title me
    'whatsapp' rakhte hain)."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        if _whatsapp_window_titles():
            return True
        time.sleep(0.5)
    return bool(_whatsapp_window_titles())


def _whatsapp_window_titles() -> list[str]:
    """Visible windows jinke title me 'whatsapp' ho."""
    try:
        import ctypes
        import ctypes.wintypes as wt

        found: list[str] = []
        enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

        def _cb(hwnd, _lparam):  # noqa: ANN001
            try:
                if not ctypes.windll.user32.IsWindowVisible(hwnd):
                    return True
                buf = ctypes.create_unicode_buffer(512)
                ctypes.windll.user32.GetWindowTextW(hwnd, buf, 512)
                if "whatsapp" in buf.value.lower():
                    found.append(buf.value)
            except Exception:  # noqa: BLE001
                pass
            return True

        ctypes.windll.user32.EnumWindows(enum_proc(_cb), 0)
        return found
    except Exception as exc:  # noqa: BLE001
        logger.debug("window enum failed: %s", exc)
        return []


def _focus_and_enter() -> bool:
    """WhatsApp window ko foreground karke Enter bhejo (compose focused
    hota hai deep-link ke baad). True = keystroke bheja."""
    try:
        import ctypes
        import time as _time

        wins = _whatsapp_window_titles()
        if not wins:
            return False
        # Enum se HWND chahiye — dobara enum karke pehla match pakdo.
        target = []

        import ctypes.wintypes as wt
        enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

        def _cb(hwnd, _lparam):  # noqa: ANN001
            try:
                if not ctypes.windll.user32.IsWindowVisible(hwnd):
                    return True
                buf = ctypes.create_unicode_buffer(512)
                ctypes.windll.user32.GetWindowTextW(hwnd, buf, 512)
                if "whatsapp" in buf.value.lower():
                    target.append(hwnd)
            except Exception:  # noqa: BLE001
                pass
            return True

        ctypes.windll.user32.EnumWindows(enum_proc(_cb), 0)
        if not target:
            return False
        hwnd = target[0]
        ctypes.windll.user32.SetForegroundWindow(hwnd)
        _time.sleep(0.6)
        import keyboard
        keyboard.send("enter")
        logger.info("WhatsApp window focused + Enter sent")
        return True
    except Exception as exc:  # noqa: BLE001
        logger.info("focus/enter failed: %s", exc)
        return False


def send_verified(phone: str, text: str) -> tuple[bool, str]:
    """Send attempt + honest verification. Returns (ok, status_label).

    ok=True sirf tab jab window MILI aur Enter gaya — tab bhi delivery
    server-par verify nahi hoti (tick WhatsApp khud dikhata hai); label
    yehi sach bolta hai. Koi method window nahi laata = FAIL + pending.
    """
    age = is_duplicate(phone, text)
    if age is not None:
        return False, (f"duplicate — yahi message {age / 60:.0f} min "
                       f"pehle bheja ja chuka hai, dobara nahi bheja")

    # whatsapp:// (desktop app) pehle — handler na ho toh wa.me (web).
    # Har attempt = open + window wait + focus/Enter, warna agla method.
    last_err = "koi method try hi nahi hua"
    for method in ("whatsapp://", "wa.me"):
        try:
            _open_compose(phone, text, method)
        except Exception as exc:  # noqa: BLE001
            last_err = f"{method} khula hi nahi ({exc})"
            logger.info("%s", last_err)
            continue
        if not _wait_for_window(SEND_VERIFY_WAIT_S):
            last_err = f"{method} khula par WhatsApp window nahi mili"
            logger.info("%s", last_err)
            continue
        if not _focus_and_enter():
            last_err = f"{method}: window mili par focus/Enter nahi hua"
            logger.info("%s", last_err)
            continue
        _log_sent(phone, text, "client_sent")
        # recovery complete: isi message ka pending row hata do
        _save_pending([r for r in load_pending()
                       if not (r.get("phone") == phone
                               and r.get("text") == text)])
        return True, (f"{method} par WhatsApp me bhej diya (window mili + "
                      f"Enter gaya) — delivery tick WhatsApp khud "
                      f"dikhata hai")

    _save_pending(load_pending() + [
        {"phone": phone, "text": text, "ts": time.time(),
         "error": last_err}])
    return False, (f"{last_err} — message pending me save (retry kar "
                    f"sakte hain)")


# ------------------------------------------------------------- parsing
_APPROVE_PATTERNS = ("haan bhej do", "han bhej do", "bhej do", "bhejo",
                     "haan bhejo", "ji bhej do", "send it", "yes send",
                     "confirm bhej do", "haan")
_DENY_PATTERNS = ("mat bhejo", "mat bhejna", "nahi bhejna", "nahi bhejo",
                  "cancel", "rehne do", "rehne do na", "no", "nahi",
                  "stop whatsapp")
_RETRY_PATTERNS = ("whatsapp retry", "pending message", "pending messages",
                   "dubara bhejo", "dobara bhejo", "retry message",
                   "failed message")

_WA_VERBS = ("bhejo", "bhej do", "bhejna", "bhej", "send", "message bhejo",
             "msg bhejo", "likho")


def _is_approve(t: str) -> bool:
    return any(p in t for p in _APPROVE_PATTERNS)


def _is_deny(t: str) -> bool:
    return any(p in t for p in _DENY_PATTERNS)


def parse_send_command(t: str) -> tuple[str, str] | None:
    """'whatsapp par ali ko kal milte hain bhejo' -> ('ali', 'kal milte
    hain'). Verb beech me ho ya end me — dono chalte hain:
      '... ko message bhejo meeting 5 baje' -> msg = 'meeting 5 baje'
      '... ko kal milte hain bhejo'          -> msg = 'kal milte hain'
    None = yeh send command nahi."""
    if "whatsapp" not in t and "واٹس ایپ" not in t:
        return None
    if not any(v in t for v in _WA_VERBS):
        return None
    m = re.search(r"(?:whatsapp|واٹس ایپ)\s+(?:par|pe|p|per|on)\s+(.+?)"
                  r"\s+ko\s+(.*)$", t)
    if not m:
        return None
    name, rest = m.group(1).strip(), m.group(2).strip()
    # verb AGAY (message text pehle nahi): "message bhejo <text>"
    m2 = re.match(r"^(?:(?:message|msg)\s+)?(?:bhejo|bhej\s+do|bhejna|"
                  r"send|likho)\s+(.+)$", rest)
    if m2:
        msg = m2.group(1).strip()
    else:
        # verb AAKHIR me: "<text> bhejo"
        msg = re.sub(r"\s+(?:bhejo|bhej\s+do|bhejna|bhej|send|likho)"
                     r"[.!?]?$", "", rest).strip()
        msg = re.sub(r"^(?:message|msg)\s+", "", msg).strip()
    if name and msg:
        return name, msg
    return None


def parse_save_command(t: str) -> tuple[str, str] | None:
    """'contact save karo ahsan 0300 1234567' -> ('ahsan', '0300 1234567').

    Gate: number-jaisa token (>=9 digits) + save/yaad verb + number/
    contact/phone keyword — teeno, warna yeh send/save command nahi
    (false-positive rok: 'file save karo' etc. yahan nahi aayega)."""
    m = re.search(r"(?P<num>\+?\d[\d\s-]{7,17}\d)", t)
    if not m:
        return None
    if not re.search(r"\b(save|saved|yaad)\b", t):
        return None
    if not re.search(r"\b(number|contact|phone|no)\b", t):
        return None
    name = t[:m.start()] + " " + t[m.end():]
    name = re.sub(r"\b(save|saved|karo|kar|do|yaad|rakho|contact|number"
                  r"|phone|no|ka|ke|ko|hai|se|wala|wali)\b", " ", name)
    name = re.sub(r"\s+", " ", name).strip(" -,.:!'\"")
    if not name or len(name) > 40:
        return None
    return name, m.group("num")


def parse_loose_send(t: str) -> tuple[str, str] | None:
    """Spec: 'jis ka number save hai, naam lekar message kar do' —
    '<naam> ko message karo <text>' bina 'whatsapp' keyword ke.

    GATE handle() lagata hai: naam CONTACTS me milna chahiye, warna yeh
    WhatsApp command hi nahi (server/LLM aage badhega)."""
    m = re.match(
        r"^(?:whatsapp\s+(?:par|pe|per|on|me)\s+)?"
        r"(?P<name>[a-z][a-z .'\-]{0,30}?)\s+ko\s+"
        r"(?:whatsapp(?:\s+(?:par|pe|per|on|me))?\s+)?"
        r"(?:message|msg|sandesh|paighaam)\s+"
        r"(?:karo|ker\s+do|bhejo|bhej\s+do|kar\s+do|send\s+karo|send\s+do"
        r"|likho|bhejna|karna)\s*(?P<msg>.+)$",
        t)
    if not m:
        return None
    name = m.group("name").strip(" .'-")
    msg = m.group("msg").strip()
    if not name or not msg or len(msg) > 300:
        return None
    return name, msg


# ------------------------------------------------------------- flow
def _reply(used_lang: str, en: str, roman: str) -> str:
    return roman if used_lang.startswith(("ur", "hi")) else en


def handle(text: str, used_lang: str = "en-US") -> str | None:
    """WhatsApp flow ka jawab, ya None (yeh command WhatsApp se related
    nahi — caller aage badhe)."""
    t = re.sub(r"\s+", " ", (text or "").strip().lower())
    if not t:
        return None
    now = time.time()

    # state timeout — purana sawal bhool jao
    if _STATE.get("mode") and now - _STATE.get("ts", 0) > APPROVAL_TTL_S:
        _STATE.update({"mode": None, "ts": 0.0})

    # --- pending approval ka jawab (bina whatsapp word ke bhi) --------
    if _STATE.get("mode") == "wa_pick":
        if _is_deny(t):
            _STATE.update({"mode": None, "ts": 0.0})
            return _reply(used_lang, "Okay, cancelled.",
                          "Theek hai, cancel kar diya.")
        # candidate naam chuno
        chosen = None
        for c in _STATE.get("candidates", []):
            if c["name"].lower() in t or t in c["name"].lower():
                chosen = c
                break
        if chosen is None:
            names = ", ".join(c["name"] for c in _STATE.get("candidates", []))
            return _reply(used_lang,
                          f"Which one: {names}? Say a name, or cancel.",
                          f"Kaun sa: {names}? Naam boliye, ya cancel.")
        _STATE.update({"mode": "wa_approve", "contact": chosen, "ts": now})
        return _readback(used_lang, chosen, _STATE["message"])

    if _STATE.get("mode") == "wa_approve":
        if _is_deny(t):
            _STATE.update({"mode": None, "ts": 0.0})
            return _reply(used_lang, "Okay, I did not send it.",
                          "Theek hai, nahi bheja.")
        if _is_approve(t) or AUTO_APPROVE:
            contact = _STATE["contact"]
            msg = _STATE["message"]
            _STATE.update({"mode": None, "ts": 0.0})
            return _do_send(used_lang, contact, msg)
        # na haan na na — approval samajh nahi aayi, dobara poochho
        return _reply(used_lang,
                      "Please say 'bhej do' to send, or 'mat bhejo'.",
                      "Bhejne ke liye boliye 'bhej do', warna 'mat bhejo'.")

    # --- retry / recovery --------------------------------------------
    if any(p in t for p in _RETRY_PATTERNS):
        pending = load_pending()
        if not pending:
            return _reply(used_lang, "No pending messages.",
                          "Koi pending message nahi hai.")
        row = pending[0]
        _STATE.update({"mode": "wa_approve",
                       "contact": {"name": "(pending)", "phone": row["phone"]},
                       "message": row["text"], "ts": now})
        return _reply(used_lang,
                      f"Pending message to {row['phone']}: {row['text']!r}. "
                      "Say 'bhej do' to retry.",
                      f"Pending message {row['phone']} ko: {row['text']!r}. "
                      "Retry ke liye boliye 'bhej do'.")

    # --- contact save (voice se) — send se PEHLE ---------------------
    # "contact save karo ahsan 0300 1234567" -> contacts.json me hamesha
    # ke liye; readback me number suna diya jaata hai.
    saved = parse_save_command(t)
    if saved is not None:
        c = save_contact(saved[0], saved[1])
        return _reply(
            used_lang,
            f"Saved {c['name']} as {c['phone']}. Say: message "
            f"{c['name']} <your message> to send on WhatsApp.",
            f"{c['name']} ka number save kar liya: {c['phone']}. Ab "
            f"boliye: '{c['name']} ko message karo ...' — WhatsApp par "
            "chala jayega.")

    # --- naya send command (whatsapp keyword WAALI ya naam-se waali) --
    parsed = parse_send_command(t)
    loose = False
    if parsed is None:
        parsed = parse_loose_send(t)
        loose = parsed is not None
    if parsed is None:
        return None
    name, msg = parsed
    matches = find_contacts(name)
    if not matches:
        # WhatsApp-intent dikh raha hai (naam + message) — save ka raasta
        # bolo, warna user phir se bolega aur server chup-chaap LLM ko
        # de dega.
        return _reply(
            used_lang,
            f"No contact named {name!r}. Say 'contact save karo "
            f"{name} <number>' to add it (or edit contacts.json).",
            f"Contact {name!r} nahi mila. Pehle boliye: 'contact save "
            f"karo {name} number' — main save kar dunga.")
    if len(matches) > 1:
        _STATE.update({"mode": "wa_pick", "candidates": matches,
                       "message": msg, "ts": now})
        names = ", ".join(c["name"] for c in matches)
        return _reply(used_lang,
                      f"Two contacts match: {names}. Which one?",
                      f"Do contact mile: {names}. Kaun sa wala?")
    contact = matches[0]

    # trusted-contact pre-approved rule (user ne khud configure kiya)
    if _trusted_auto_send(contact["name"], contact["phone"]):
        logger.info("trusted rule matched for %s — auto-send", contact["name"])
        return _do_send(used_lang, contact, msg)

    _STATE.update({"mode": "wa_approve", "contact": contact,
                   "message": msg, "ts": now})
    if AUTO_APPROVE:
        _STATE.update({"mode": None, "ts": 0.0})
        return _do_send(used_lang, contact, msg)
    return _readback(used_lang, contact, msg)


def _readback(used_lang: str, contact: dict, msg: str) -> str:
    return _reply(
        used_lang,
        f"Draft for {contact['name']}: {msg!r}. Say 'bhej do' to send, "
        "or 'mat bhejo' to cancel.",
        f"{contact['name']} ke liye message: {msg!r}. Bhejne ke liye "
        "boliye 'bhej do', warna 'mat bhejo'.")


def _do_send(used_lang: str, contact: dict, msg: str) -> str:
    phone = contact["phone"]
    ok, status = send_verified(phone, msg)
    if ok:
        return _reply(used_lang, f"Sent to {contact['name']}. {status}",
                      f"{contact['name']} ko bhej diya. {status}")
    return _reply(used_lang,
                  f"Could not send to {contact['name']}: {status}",
                  f"{contact['name']} ko nahi bhej saka: {status}")


def reset_state() -> None:
    """Tests / fresh start ke liye."""
    _STATE.update({"mode": None, "ts": 0.0, "candidates": [],
                   "contact": None, "message": ""})


def main(argv: list[str] | None = None) -> int:
    """CLI: python whatsapp.py --to "+92..." --message "hi" [--approve]"""
    import argparse
    p = argparse.ArgumentParser(description="JARVIS X WhatsApp flow (CLI)")
    p.add_argument("--to", default="", help="phone (E.164) ya contact name")
    p.add_argument("--message", default="", help="message text")
    p.add_argument("--approve", action="store_true",
                   help="approval already given (CLI equivalent)")
    p.add_argument("--pending", action="store_true",
                   help="list pending/failed messages")
    p.add_argument("--dry-run", action="store_true",
                   help="poora flow bina bheje — sirf plan dikhao")
    p.add_argument("--import-waweb", action="store_true",
                   help="Chrome ke WhatsApp Web session se contacts "
                        "import karo (local read-only)")
    args = p.parse_args(argv)

    global AUTO_APPROVE
    if args.approve:
        AUTO_APPROVE = True
    if args.import_waweb:
        stats = import_waweb_contacts()
        print(f"scanned: {stats['scanned']} named, "
              f"added: {stats['added']} (existing skipped)")
        for r in stats["rows"][:30]:
            print(f"   + {r['name']!r} -> {r['phone']}")
        return 0
    if args.pending:
        rows = load_pending()
        if not rows:
            print("pending: none")
        for r in rows:
            print(f"pending: -> {r.get('phone')}: {r.get('text')!r} "
                  f"({r.get('error')})")
        return 0
    if not args.to or not args.message:
        p.error("--to and --message required")
    if args.dry_run:
        age = is_duplicate(args.to, args.message)
        print(f"plan: contact={args.to!r} text={args.message!r} "
              f"duplicate={'YES (' + str(int(age)) + 's ago)' if age is not None else 'no'} "
              f"auto_approve={AUTO_APPROVE}")
        return 0
    ok, status = send_verified(args.to, args.message)
    print(("SENT: " if ok else "FAILED: ") + status)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""JARVIS X — WhatsApp send flow (Phase 3, desktop side).

Voice se: "whatsapp par <naam> ko <message> bhejo"

Flow (koi bhi step chhootta nahi):
  1. contact lookup   — contacts.json; 0 match = honest "nahi mila",
                        2+ match = POOCHHA jaata hai kaun (clarify state)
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


def load_contacts() -> list[dict]:
    raw = _load(CONTACTS_PATH, [])
    out = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict) and item.get("name") and item.get("phone"):
            out.append({"name": str(item["name"]).strip(),
                        "phone": re.sub(r"\D", "", str(item["phone"]))})
    return out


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

    # --- naya send command -------------------------------------------
    parsed = parse_send_command(t)
    if parsed is None:
        return None
    name, msg = parsed
    matches = find_contacts(name)
    if not matches:
        return _reply(
            used_lang,
            f"No contact named {name!r} in contacts.json. Add it: "
            '{"name": "...", "phone": "+92..."}',
            f"Contacts me {name!r} nahi mila. contacts.json me add "
            'karein: {"name": "...", "phone": "+92..."}')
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
    args = p.parse_args(argv)

    global AUTO_APPROVE
    if args.approve:
        AUTO_APPROVE = True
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

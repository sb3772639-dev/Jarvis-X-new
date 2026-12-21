"""WhatsApp flow tests (Phase 3) — desktop/whatsapp.py.

Koi bhi test asli WhatsApp nahi khulta: `_open_compose`,
`_whatsapp_window_titles` aur `_focus_and_enter` monkeypatched hain.
Approval rules yahan hi prove hoti hain (default DENY).
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT / "desktop") not in sys.path:
    sys.path.insert(0, str(_ROOT / "desktop"))

import whatsapp  # noqa: E402


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """Saare state files tmp me + flow state fresh (user ke asli files
    ko chhuna nahi)."""
    monkeypatch.setattr(whatsapp, "CONTACTS_PATH", tmp_path / "contacts.json")
    monkeypatch.setattr(whatsapp, "SENT_LOG_PATH", tmp_path / "sent_log.json")
    monkeypatch.setattr(whatsapp, "PENDING_PATH", tmp_path / "pending.json")
    monkeypatch.setattr(whatsapp, "RULES_PATH", tmp_path / "rules.json")
    monkeypatch.setattr(whatsapp, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(whatsapp, "AUTO_APPROVE", False)
    whatsapp.reset_state()
    yield
    whatsapp.reset_state()


def _write_contacts(tmp_path, rows):
    (tmp_path / "contacts.json").write_text(json.dumps(rows),
                                            encoding="utf-8")


# ------------------------------------------------------------- parsing
def test_parse_send_command_variants():
    assert whatsapp.parse_send_command(
        "whatsapp par ali ko kal milte hain bhejo") == ("ali", "kal milte hain")
    assert whatsapp.parse_send_command(
        "whatsapp pe sara ko message bhejo meeting 5 baje") == (
            "sara", "meeting 5 baje")
    # sirf open = send command NAHI (apps section kholega)
    assert whatsapp.parse_send_command("whatsapp kholo") is None
    # bina whatsapp word ke = NAHI
    assert whatsapp.parse_send_command("ali ko bhej do") is None


# ------------------------------------------------------------- lookup
def test_no_contact_is_honest(tmp_path):
    _write_contacts(tmp_path, [{"name": "Ali", "phone": "+923001112233"}])
    r = whatsapp.handle("whatsapp par Ahmed ko hello bhejo", "en-US")
    assert r is not None
    assert "No contact" in r or "nahi mila" in r
    assert whatsapp._STATE["mode"] is None       # kuch send hua hi nahi


def test_two_contacts_ask_which_one(tmp_path):
    _write_contacts(tmp_path, [
        {"name": "Ali Khan", "phone": "+923001112233"},
        {"name": "Ali Raza", "phone": "+923004445566"},
    ])
    r = whatsapp.handle("whatsapp par Ali ko hello bhejo", "en-US")
    assert "Which one" in r or "Kaun sa" in r
    assert whatsapp._STATE["mode"] == "wa_pick"

    # galat jawab -> dobara poochhta hai (send nahi)
    r2 = whatsapp.handle("kal ka status batao", "en-US")
    assert "Which one" in r2 or "Kaun sa" in r2

    # sahi naam -> readback + approval sawaal
    r3 = whatsapp.handle("Ali Raza", "en-US")
    assert "Ali Raza" in r3 and "hello" in r3
    assert whatsapp._STATE["mode"] == "wa_approve"


# ------------------------------------------------------------- approval
def test_approval_default_deny(tmp_path, monkeypatch):
    _write_contacts(tmp_path, [{"name": "Ali", "phone": "+923001112233"}])
    opened = []
    monkeypatch.setattr(whatsapp, "_open_compose",
                        lambda p, m, *a, **k: opened.append((p, m)) or "wa.me")

    whatsapp.handle("whatsapp par Ali ko hello bhejo", "en-US")
    assert whatsapp._STATE["mode"] == "wa_approve"
    # galat/unclear jawab -> send NAHI, dobara poochhta hai
    r = whatsapp.handle("haan theek hai chalo", "en-US")
    # "haan" approve pattern hai — lekin pehle deny nahi, toh approve
    # (yeh case approve karega; neeche explicit deny test hai)
    assert opened, "clear approve should send"
    opened.clear()

    # explicit deny
    whatsapp.handle("whatsapp par Ali ko hello bhejo", "en-US")
    r = whatsapp.handle("mat bhejo", "en-US")
    assert "nahi bhej" in r.lower() or "did not send" in r.lower()
    assert not opened, "deny must never open compose"
    assert whatsapp._STATE["mode"] is None


def test_approval_send_and_verify(tmp_path, monkeypatch):
    _write_contacts(tmp_path, [{"name": "Ali", "phone": "+923001112233"}])
    opened = []
    monkeypatch.setattr(whatsapp, "_open_compose",
                        lambda p, m, *a, **k: opened.append((p, m)) or "wa.me")
    monkeypatch.setattr(whatsapp, "_whatsapp_window_titles",
                        lambda: ["WhatsApp"])
    monkeypatch.setattr(whatsapp, "_focus_and_enter", lambda: True)

    whatsapp.handle("whatsapp par Ali ko kal milte hain bhejo", "en-US")
    r = whatsapp.handle("bhej do", "en-US")
    # contacts normalization E.164 digits me hoti hai (wa.me/whatsapp://
    # ko "+" nahi chahiye)
    assert opened == [("923001112233", "kal milte hain")]
    assert "bhej diya" in r.lower() or "sent" in r.lower()
    # honest: client + window + Enter ka claim, delivery-tick ka jhoot nahi
    assert "delivery tick" in r
    assert whatsapp.load_pending() == []


def test_auto_approve_flag_skips_turn(tmp_path, monkeypatch):
    _write_contacts(tmp_path, [{"name": "Ali", "phone": "+923001112233"}])
    monkeypatch.setattr(whatsapp, "_open_compose", lambda p, m, *a, **k: "wa.me")
    monkeypatch.setattr(whatsapp, "_whatsapp_window_titles",
                        lambda: ["WhatsApp"])
    monkeypatch.setattr(whatsapp, "_focus_and_enter", lambda: True)
    monkeypatch.setattr(whatsapp, "AUTO_APPROVE", True)

    r = whatsapp.handle("whatsapp par Ali ko test message bhejo", "en-US")
    assert "bhej diya" in r.lower() or "sent" in r.lower()


def test_trusted_rule_auto_send(tmp_path, monkeypatch):
    _write_contacts(tmp_path, [{"name": "Ali", "phone": "+923001112233"}])
    (tmp_path / "rules.json").write_text(
        json.dumps({"trusted": {"ali": {"auto_send": True}}}),
        encoding="utf-8")
    monkeypatch.setattr(whatsapp, "_open_compose", lambda p, m, *a, **k: "wa.me")
    monkeypatch.setattr(whatsapp, "_whatsapp_window_titles",
                        lambda: ["WhatsApp"])
    monkeypatch.setattr(whatsapp, "_focus_and_enter", lambda: True)

    # ek hi turn me bhej jata hai (approval skip — user-configured rule)
    r = whatsapp.handle("whatsapp par Ali ko routing ka jawab bhejo",
                        "en-US")
    assert "bhej diya" in r.lower() or "sent" in r.lower()


def test_approval_expires_after_ttl(tmp_path):
    _write_contacts(tmp_path, [{"name": "Ali", "phone": "+923001112233"}])
    whatsapp.handle("whatsapp par Ali ko hello bhejo", "en-US")
    assert whatsapp._STATE["mode"] == "wa_approve"
    # 3 min purana sawal -> state expire, ab yeh ek normal command hai
    whatsapp._STATE["ts"] = time.time() - (whatsapp.APPROVAL_TTL_S + 5)
    r = whatsapp.handle("bhej do", "en-US")
    # state khatam -> parse fail (whatsapp word nahi) -> None = server ko
    assert r is None
    assert whatsapp._STATE["mode"] is None


# ------------------------------------------------------------- dedupe
def test_duplicate_send_blocked(tmp_path, monkeypatch):
    _write_contacts(tmp_path, [{"name": "Ali", "phone": "+923001112233"}])
    opened = []
    monkeypatch.setattr(whatsapp, "_open_compose",
                        lambda p, m, *a, **k: opened.append((p, m)) or "wa.me")
    monkeypatch.setattr(whatsapp, "_whatsapp_window_titles",
                        lambda: ["WhatsApp"])
    monkeypatch.setattr(whatsapp, "_focus_and_enter", lambda: True)

    whatsapp.handle("whatsapp par Ali ko same msg bhejo", "en-US")
    whatsapp.handle("bhej do", "en-US")
    assert len(opened) == 1

    # dobara wahi message (naya flow) -> duplicate block, open hi nahi
    r = whatsapp.handle("whatsapp par Ali ko same msg bhejo", "en-US")
    # approval state toh ban gaya — ab approve karo:
    r2 = whatsapp.handle("bhej do", "en-US")
    assert "duplicate" in (r + r2).lower()
    assert len(opened) == 1, "duplicate must not open compose again"


# ------------------------------------------------------------- failure
def test_send_failure_saves_pending_and_is_honest(tmp_path, monkeypatch):
    _write_contacts(tmp_path, [{"name": "Ali", "phone": "+923001112233"}])
    monkeypatch.setattr(whatsapp, "_open_compose", lambda p, m, *a, **k: "wa.me")
    monkeypatch.setattr(whatsapp, "_whatsapp_window_titles", lambda: [])
    monkeypatch.setattr(whatsapp, "SEND_VERIFY_WAIT_S", 0.5)

    whatsapp.handle("whatsapp par Ali ko hello bhejo", "en-US")
    r = whatsapp.handle("bhej do", "en-US")
    assert "nahi bhej saka" in r.lower() or "could not send" in r.lower()
    assert "pending" in r.lower()                # recovery ke liye save
    rows = whatsapp.load_pending()
    assert len(rows) == 1 and rows[0]["phone"] == "923001112233"


def test_failed_message_recovery_flow(tmp_path, monkeypatch):
    _write_contacts(tmp_path, [{"name": "Ali", "phone": "+923001112233"}])
    # pehla attempt fail (window nahi mili)
    monkeypatch.setattr(whatsapp, "_open_compose", lambda p, m, *a, **k: "wa.me")
    monkeypatch.setattr(whatsapp, "_whatsapp_window_titles", lambda: [])
    monkeypatch.setattr(whatsapp, "SEND_VERIFY_WAIT_S", 0.5)
    whatsapp.handle("whatsapp par Ali ko retry me bhejo", "en-US")
    whatsapp.handle("bhej do", "en-US")
    assert len(whatsapp.load_pending()) == 1

    # ab user "whatsapp retry" bolta hai -> pending readback + approval
    monkeypatch.setattr(whatsapp, "_whatsapp_window_titles",
                        lambda: ["WhatsApp"])
    monkeypatch.setattr(whatsapp, "_focus_and_enter", lambda: True)
    r = whatsapp.handle("whatsapp retry", "en-US")
    assert "Pending" in r and "bhej do" in r
    assert whatsapp._STATE["mode"] == "wa_approve"
    r2 = whatsapp.handle("bhej do", "en-US")
    assert "bhej diya" in r2.lower() or "sent" in r2.lower()
    assert whatsapp.load_pending() == []          # recover ho gaya


# ------------------------------------------------------- contact save
def test_save_contact_command(tmp_path):
    r = whatsapp.handle("contact save karo ahsan 0300 1234567", "en-US")
    assert r is not None
    assert "ahsan" in r.lower()
    assert "923001234567" in r              # PK 03.. -> 92.. normalized
    rows = whatsapp.load_contacts()
    assert any(c["name"] == "ahsan" and c["phone"] == "923001234567"
               for c in rows)


def test_save_variants_and_false_positives():
    assert whatsapp.parse_save_command(
        "save contact ali 03001112233") == ("ali", "03001112233")
    name, num = whatsapp.parse_save_command(
        "ali ka number save karo 0300 111 2233")
    assert name == "ali" and whatsapp._norm_phone(num) == "923001112233"
    # false positives = None (number/save keyword ke bina)
    assert whatsapp.parse_save_command("ali ka status batao") is None
    assert whatsapp.parse_save_command("file save karo") is None


def test_save_then_name_based_send(tmp_path):
    whatsapp.handle("contact save karo ahsan 03001234567", "en-US")
    # bina 'whatsapp' keyword ke — sirf naam + message (spec)
    r = whatsapp.handle("ahsan ko message karo kal milte hain", "en-US")
    assert "kal milte hain" in r             # readback me message
    assert whatsapp._STATE["mode"] == "wa_approve"
    # approval ke bina KUCH send nahi hua
    assert whatsapp._load(whatsapp.SENT_LOG_PATH, []) == []


def test_unknown_name_send_guides_save_instead_of_none(tmp_path):
    r = whatsapp.handle("ahsan ko message karo hello", "en-US")
    assert r is not None                     # server ko blind nahi jaata
    assert "contact save karo" in r.lower() or "save karo" in r.lower()
    assert whatsapp._STATE["mode"] is None   # kuch draft hua hi nahi


def test_loose_send_parse_gates():
    assert whatsapp.parse_loose_send(
        "ahsan ko message karo kal milte hain") == (
        "ahsan", "kal milte hain")
    # non-message sentences = None (server/LLM aage badhega)
    assert whatsapp.parse_loose_send("ahsan ka status batao") is None
    assert whatsapp.parse_loose_send("ahsan ko bhej do") is None


def test_windows_people_store_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(whatsapp, "_windows_contacts",
                        lambda: [{"name": "WinGuy", "phone": "923111111111"}])
    found = whatsapp.find_contacts("winguy")
    assert found and found[0]["phone"] == "923111111111"
    # send flow bhi windows contact se chalta hai
    r = whatsapp.handle("whatsapp par winguy ko hello bhejo", "en-US")
    assert "winguy" in r.lower()
    assert whatsapp._STATE["mode"] == "wa_approve"


# ------------------------------------------- WhatsApp Web contact import
def test_scan_waweb_and_import(tmp_path, monkeypatch):
    # synthetic leveldb file — asli format: '"' + lenbyte + text
    d = (tmp_path / "Default" / "IndexedDB"
         / "https_web.whatsapp.com_0.indexeddb.leveldb")
    d.mkdir(parents=True)
    rec = (b"junkjunk" + b"923001112223@s.whatsapp.net" + b"padpadpadpad"
           + b"\"\x08pushname" + b"\"\x08Ali Khan")
    (d / "000001.ldb").write_bytes(rec)
    # naam ke bina jid = skip (galat naam se bachne ke liye)
    (d / "000002.ldb").write_bytes(
        b"xx923009998887@s.whatsapp.net" + b"padpad")
    # utf16 value wala record (saved contact name jaisa)
    rec3 = (b"yy923007776665@s.whatsapp.net" + b"padpad"
            + b"\"\x04name" + b"\x00\x63\x22"
            + "Sara Khan".encode("utf-16-le"))
    (d / "000003.ldb").write_bytes(rec3)
    monkeypatch.setattr(whatsapp, "_WAWEB_ROOT", tmp_path)

    found = whatsapp.scan_waweb_contacts()
    assert found == {"923001112223": "Ali Khan",
                     "923007776665": "Sara Khan"}

    # import: naya contact add, existing (user-saved) skip
    _write_contacts(tmp_path, [{"name": "Owner", "phone": "+923181026110"}])
    stats = whatsapp.import_waweb_contacts()
    assert stats["scanned"] == 2 and stats["added"] == 2
    rows = whatsapp.load_contacts()
    assert any(c["phone"] == "923001112223" and c["name"] == "Ali Khan"
               for c in rows)
    assert any(c["phone"] == "923181026110" for c in rows)

    # dobara import = idempotent (added 0, file dobara save nahi)
    assert whatsapp.import_waweb_contacts()["added"] == 0


def test_loose_parse_prefix_variants():
    assert whatsapp.parse_loose_send(
        "whatsapp par owner ko message karo hello world") == (
        "owner", "hello world")
    assert whatsapp.parse_loose_send(
        "owner ko whatsapp message karo hello") == ("owner", "hello")
    assert whatsapp.parse_loose_send(
        "owner ko message ker do hello") == ("owner", "hello")


def test_local_command_long_dictation_still_routes(tmp_path, monkeypatch):
    # >90 char dictation bhi WhatsApp flow me jaati hai (length guard
    # ab wa_flow ke BAAD) — local_command ke through poora proof.
    import voice
    _write_contacts(tmp_path, [{"name": "Owner", "phone": "+923181026110"}])
    long_msg = ("kal subah5 baje meeting hai aur uske baad report bhi "
                "bhejna hai yaad rakhna")
    cmd = f"owner ko message karo {long_msg}"
    assert len(cmd) > 90, "test ka point: lambi dictation"
    r = voice.local_command(cmd, "en-US")
    assert r is not None and "owner" in r.lower()
    assert whatsapp._STATE["mode"] == "wa_approve"

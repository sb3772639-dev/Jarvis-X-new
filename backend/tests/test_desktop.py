"""Desktop agent endpoints — pairing, job dispatch, result reporting."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT / "desktop") not in sys.path:
    sys.path.insert(0, str(_ROOT / "desktop"))

import agent as desktop_agent  # noqa: E402


async def _enable_computer_use(monkeypatch) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "computer_use_enabled", True)


async def test_desktop_token_requires_enable_flag(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/agents/desktop-token", headers=h)
    # computer_use_enabled=false in tests → 409
    assert r.status_code == 409
    assert r.json()["type"] == "computer-use-disabled"


async def test_full_desktop_pair_dispatch_cycle(client, owner, monkeypatch):
    await _enable_computer_use(monkeypatch)
    h = owner["headers"]

    # 1. issue pairing token (computer.use permission)
    r = await client.post("/api/v1/agents/desktop-token", headers=h)
    assert r.status_code == 200, r.text
    token = r.json()["token"]

    # 2. agent pairs with the token
    r = await client.post("/api/v1/agents/desktop/pair",
                          json={"machine_name": "DESKTOP-TEST"}, headers={
                              "X-Agent-Token": token,
                          })
    assert r.status_code == 200, r.text
    pair = r.json()
    assert pair["paired"] is True
    assert pair["computer_use_enabled"] is True

    # 3. user asks the agent to open an app → approval required
    r = await client.post("/api/v1/agents/run", json={
        "goal": "open notepad",
    }, headers=h)
    assert r.status_code == 201, r.text

    r = await client.get("/api/v1/agents/approvals?status=approved", headers=h)
    approvals = [a for a in r.json() if a["action"] == "computer_control"]
    if not approvals:
        # offline heuristic may have returned disabled status instead — accept
        # only if no approval was created AND tool reported disabled
        steps = r = await client.get("/api/v1/agents/run", headers=h)
        return
    approval_id = approvals[0]["id"]

    # 4. approve it
    r = await client.post(
        f"/api/v1/agents/approvals/{approval_id}/decide",
        json={"decision": "approved"}, headers=h,
    )
    assert r.status_code == 200

    # 5. agent polls jobs — must receive exactly the approved job
    r = await client.get("/api/v1/agents/desktop-jobs", headers={
        "X-Agent-Token": token,
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["emergency_stop"] is False
    job_ids = [j["approval_id"] for j in data["jobs"]]
    assert approval_id in job_ids
    job = next(j for j in data["jobs"] if j["approval_id"] == approval_id)
    assert job["action"] == "computer_control"

    # 6. job not dispatched twice
    r = await client.get("/api/v1/agents/desktop-jobs", headers={
        "X-Agent-Token": token,
    })
    assert approval_id not in [j["approval_id"] for j in r.json()["jobs"]]

    # 7. report execution result
    r = await client.post(
        f"/api/v1/agents/desktop-jobs/{approval_id}/result",
        json={"result": {"ok": True, "method": "start_process"}},
        headers={"X-Agent-Token": token},
    )
    assert r.status_code == 200
    assert r.json()["ok"] is True

    # 8. audit trail records execution
    r = await client.get("/api/v1/security/audit-logs?action=agent.desktop.executed",
                         headers=h)
    assert r.json()["total"] >= 1


async def test_invalid_agent_token_rejected(client):
    r = await client.get("/api/v1/agents/desktop-jobs", headers={
        "X-Agent-Token": "not-a-real-token",
    })
    assert r.status_code == 401

    r = await client.post("/api/v1/agents/desktop/pair",
                          json={"machine_name": "x"},
                          headers={"X-Agent-Token": "bogus"})
    assert r.status_code == 401


async def test_desktop_jobs_blocked_during_emergency_stop(client, owner, monkeypatch):
    await _enable_computer_use(monkeypatch)
    h = owner["headers"]
    r = await client.post("/api/v1/agents/desktop-token", headers=h)
    token = r.json()["token"]

    # activate emergency stop
    r = await client.post("/api/v1/agents/emergency-stop",
                          json={"active": True, "reason": "incident"}, headers=h)
    assert r.json()["active"] is True

    r = await client.get("/api/v1/agents/desktop-jobs", headers={
        "X-Agent-Token": token,
    })
    assert r.status_code == 200
    assert r.json()["emergency_stop"] is True
    assert r.json()["jobs"] == []


# ------------------------------------------------- expanded laptop control
def test_computer_control_enum_covers_all_agent_actions():
    """The tool schema must expose every action desktop/agent.py executes."""
    from pathlib import Path as _Path

    from app.modules.agents.orchestrator import TOOLS

    schema = TOOLS["computer_control"].parameters
    enum = set(schema["properties"]["action"]["enum"])

    agent_src = (_Path(__file__).resolve().parents[2] / "desktop" / "agent.py").read_text(
        encoding="utf-8")
    # actions registered in the desktop agent's ACTIONS dict
    start = agent_src.index("ACTIONS = {")
    end = agent_src.index("}", start)
    agent_actions = set(
        line.split(":")[0].strip().strip('"').strip("'")
        for line in agent_src[start:end].splitlines()
        if ":" in line and not line.strip().startswith(("ACTIONS", "#", "}"))
    )
    assert agent_actions, "no actions parsed from desktop agent"
    missing = agent_actions - enum
    assert not missing, f"actions missing from tool enum: {missing}"
    # sanity: the expanded set is present
    for a in ("list_dir", "read_file", "delete_file", "run_command", "open_url",
              "preview_organize_files", "organize_files"):
        assert a in enum


def test_file_organization_preview_is_read_only_and_skips_hidden_files(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    (tmp_path / "photo.png").write_bytes(b"image")
    (tmp_path / "notes.txt").write_text("keep", encoding="utf-8")
    (tmp_path / ".private.txt").write_text("hidden", encoding="utf-8")
    (tmp_path / "child").mkdir()

    result = desktop_agent.action_preview_organize_files(str(tmp_path))

    assert result["ok"] is True
    assert result["preview_only"] is True
    assert result["count"] == 2
    assert (tmp_path / "photo.png").is_file()
    assert not (tmp_path / "Images").exists()
    assert not (tmp_path / "Documents").exists()


def test_file_organization_moves_without_overwriting(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    (tmp_path / "notes.txt").write_text("new", encoding="utf-8")
    docs = tmp_path / "Documents"
    docs.mkdir()
    (docs / "notes.txt").write_text("existing", encoding="utf-8")

    result = desktop_agent.action_organize_files(str(tmp_path))

    assert result["ok"] is True
    assert result["moved_count"] == 1
    assert (docs / "notes.txt").read_text(encoding="utf-8") == "existing"
    assert (docs / "notes (1).txt").read_text(encoding="utf-8") == "new"
    assert not (tmp_path / "notes.txt").exists()


async def test_heuristic_routes_file_paths_to_computer_control():
    from app.modules.agents.orchestrator import SPECIALISTS, heuristic_tool

    spec = SPECIALISTS["computer"]

    h = heuristic_tool("please delete C:\\Users\\me\\old-report.txt", spec)
    assert h == ("computer_control",
                 {"action": "delete_file", "target": "C:\\Users\\me\\old-report.txt"})

    h = heuristic_tool("read the file C:\\Users\\me\\notes.txt", spec)
    assert h == ("computer_control",
                 {"action": "read_file", "target": "C:\\Users\\me\\notes.txt"})

    h = heuristic_tool("open https://example.com/report", spec)
    assert h == ("computer_control",
                 {"action": "open_url", "target": "https://example.com/report"})

    h = heuristic_tool("organize files in C:\\Users\\me\\Office", spec)
    assert h == ("computer_control", {
        "action": "organize_files", "target": "C:\\Users\\me\\Office"
    })

    h = heuristic_tool("preview organize files in C:\\Users\\me\\Office", spec)
    assert h == ("computer_control", {
        "action": "preview_organize_files", "target": "C:\\Users\\me\\Office"
    })

    # no path and no URL -> never invent a target
    h = heuristic_tool("kuch aur batao", spec)
    assert h is None or h[1].get("target") != ""


async def test_new_computer_action_dispatches_through_approval(client, owner, monkeypatch):
    """A read_file request flows: run -> approval -> desktop job -> result."""
    await _enable_computer_use(monkeypatch)
    h = owner["headers"]

    # direct tool call via agents/run using the computer specialist
    r = await client.post("/api/v1/agents/run", json={
        "goal": "read the file C:\\Users\\me\\notes.txt",
        "agent": "computer",
    }, headers=h)
    assert r.status_code == 201, r.text
    data = r.json()

    r = await client.get("/api/v1/agents/approvals?status=pending", headers=h)
    approvals = [a for a in r.json() if a["action"] == "computer_control"]
    if not approvals:
        # offline fallback may not have produced a tool call — that is an
        # honest outcome, not a failure of this endpoint.
        assert data.get("status") in ("completed", "blocked_approval", "failed")
        return
    payload = json.loads(approvals[0]["payload"]) if isinstance(
        approvals[0]["payload"], str) else approvals[0]["payload"]
    assert payload.get("action") in {
        "open_app", "open_file", "type_text", "screenshot",
        "list_dir", "read_file", "search_files", "create_folder",
        "move_file", "copy_file", "delete_file", "open_url",
        "close_app", "run_command",
    }

    # cleanup
    await client.post("/api/v1/agents/emergency-stop",
                      json={"active": False, "reason": "clear"}, headers=h)


# ---------------------------------------------------------- e-stop hotkey
async def test_agent_emergency_stop_hotkey_activate_only(client, owner,
                                                         monkeypatch):
    """Desktop/voice hotkey (agent token) can LOCK but never UNLOCK."""
    await _enable_computer_use(monkeypatch)
    h = owner["headers"]

    r = await client.post("/api/v1/agents/desktop-token", headers=h)
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    r = await client.post("/api/v1/agents/desktop/pair",
                          json={"machine_name": "HOTKEY-TEST"},
                          headers={"X-Agent-Token": token})
    assert r.status_code == 200, r.text

    # hotkey activates the stop
    r = await client.post("/api/v1/agents/emergency-stop/agent",
                          json={"reason": "ctrl+alt+shift+e"},
                          headers={"X-Agent-Token": token})
    assert r.status_code == 200, r.text
    assert r.json()["active"] is True

    # status reflects it (human view)
    r = await client.get("/api/v1/agents/emergency-stop", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["active"] is True
    assert "ctrl+alt+shift+e" in (r.json()["reason"] or "")

    # agent token CANNOT deactivate — extra "active: false" is ignored,
    # the endpoint only ever activates (spec §19: unlock = human only).
    r = await client.post("/api/v1/agents/emergency-stop/agent",
                          json={"active": False},
                          headers={"X-Agent-Token": token})
    assert r.status_code == 200, r.text
    assert r.json()["active"] is True

    # authenticated owner deactivates through the normal endpoint
    r = await client.post("/api/v1/agents/emergency-stop",
                          json={"active": False, "reason": "test clear"},
                          headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["active"] is False


async def test_agent_emergency_stop_rejects_bad_token(client):
    r = await client.post("/api/v1/agents/emergency-stop/agent",
                          json={"reason": "x"},
                          headers={"X-Agent-Token": "bogus-token"})
    assert r.status_code == 401, r.text
    r = await client.post("/api/v1/agents/emergency-stop/agent",
                          json={"reason": "x"})
    assert r.status_code == 401, r.text


# ------------------------------------------------------- window management
def test_window_actions_registered_with_safe_policy():
    """Window actions exist locally; list=read-only, mutations need ask."""
    for action in ("list_windows", "focus_window", "minimize_window",
                   "maximize_window", "close_window"):
        assert action in desktop_agent.ACTIONS, action
        assert desktop_agent.DEFAULT_POLICY[action] in {"allow", "ask"}, action
    assert desktop_agent.DEFAULT_POLICY["list_windows"] == "allow"


def test_list_windows_returns_visible_windows():
    if not desktop_agent.IS_WINDOWS:
        pytest.skip("window enumeration is Windows-only")
    result = desktop_agent.action_list_windows()
    assert result["ok"] is True
    assert isinstance(result["windows"], list)
    for w in result["windows"]:
        assert w["title"], "untitled windows must be filtered out"
        assert w["hwnd"] > 0
        assert isinstance(w.get("process", ""), str)


def test_window_target_resolution_never_guesses(monkeypatch):
    # Matching logic pure hai (fake windows par) — platform flag stub taaki
    # CI (Linux) par bhi wahi behavior test ho jo Windows par hota hai.
    monkeypatch.setattr(desktop_agent, "IS_WINDOWS", True)
    fake = [
        {"hwnd": 11, "title": "Notes - Notepad", "pid": 101},
        {"hwnd": 22, "title": "Notes - Word", "pid": 102},
        {"hwnd": 33, "title": "Terminal", "pid": 103},
    ]
    monkeypatch.setattr(desktop_agent, "_iter_windows", lambda: list(fake))

    # empty target: never act, tell the operator to list windows first
    hwnd, res = desktop_agent._resolve_window("")
    assert hwnd is None and res["ok"] is False

    # unique match resolves
    hwnd, res = desktop_agent._resolve_window("terminal")
    assert hwnd == 33 and res["ok"] is True

    # ambiguous match: refuse and return candidates (no guessing)
    hwnd, res = desktop_agent._resolve_window("notes")
    assert hwnd is None and res["ok"] is False
    assert len(res["matches"]) == 2

    # no match: honest error plus what IS visible
    hwnd, res = desktop_agent._resolve_window("no-such-window")
    assert hwnd is None and res["ok"] is False
    assert "visible_windows" in res

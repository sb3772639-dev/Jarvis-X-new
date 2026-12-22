"""Task graph tests (spec §10/§11) — modules/agents/taskgraph.py + API.

Honesty locks:
- parallel level = asli concurrency (overlap proof, timing nahi),
- fail → dependents SKIPPED with reason, independent branch chalta hai,
- retry sirf safe nodes par, sensitive = ek hi attempt,
- timeout/empty-output/e-stop/cancel ke hamesha honest outcomes,
- API validation (cycle/unknown/type) = 422 with real message.
Koi bhi test LLM/network nahi chalata (RUNNER_OVERRIDE fake).
"""
from __future__ import annotations

import asyncio
import json
import uuid

import pytest

from app.core.errors import ValidationFailed
from app.modules.agents import taskgraph
from app.modules.agents.taskgraph import (
    NodeOutcome,
    NodeSpec,
    execute_graph,
    parse_graph,
    topo_levels,
)


def _raw(**kw) -> dict:
    base = {"id": "a", "agent": "research", "goal": "topic research karo",
            "input": {"topic": "ai market"}}
    base.update(kw)
    return base


# ================================================== parse / validation
def test_parse_valid_graph():
    nodes = parse_graph([
        _raw(),
        {"id": "b", "agent": "finance", "goal": "summary nikalo",
         "depends_on": ["a"]},
    ])
    assert [n.id for n in nodes] == ["a", "b"]
    assert nodes[1].depends_on == ["a"]
    assert nodes[0].timeout_s == 120.0  # defaults


@pytest.mark.parametrize("raw,needle", [
    ([], "kam se kam"),
    ([_raw(id="Bad ID!")], "invalid"),
    ([_raw(id="a"), _raw(id="a")], "Duplicate"),
    ([_raw(agent="nope")], "unknown agent"),
    ([_raw(depends_on=["ghost"])], "unknown dependency"),
    ([_raw(id="a", agent="business", goal="x y",
           input={"objective": "t"}, depends_on=["b"]),
      {"id": "b", "agent": "business", "goal": "x y",
       "input": {"objective": "t"}, "depends_on": ["a"]}],
     "cycle"),
    ([_raw(agent="research", input={})], "required input missing"),  # topic
    ([_raw(agent="computer", goal="app kholo",
           input={"action": "open", "target": 123})], "target"),
    ([_raw(timeout_s=2)], "timeout_s"),
    ([_raw(retries=9)], "retries"),
    ([_raw(risk="wild")], "risk"),
    ([_raw(goal="hi")], "3 characters"),
])
def test_parse_rejects_bad_graphs(raw, needle):
    with pytest.raises(ValidationFailed) as ei:
        parse_graph(raw)
    assert needle.lower() in str(ei.value).lower()


def test_topo_levels_diamond():
    nodes = parse_graph([
        _raw(id="a", agent="business", goal="plan banao",
             input={"objective": "test"}),
        _raw(id="b", agent="research", goal="research karo",
             depends_on=["a"], input={"topic": "x"}),
        _raw(id="c", agent="finance", goal="summary nikalo",
             depends_on=["a"]),
        _raw(id="d", agent="business", goal="report jama karo",
             depends_on=["b", "c"], input={"objective": "final"}),
    ])
    assert [[n.id for n in lv] for lv in topo_levels(nodes)] == [
        ["a"], ["b", "c"], ["d"]]


# ======================================================== execution
async def _run_graph(nodes, runner, *, cancel_event=None):
    taskgraph.RUNNER_OVERRIDE = runner
    try:
        return await execute_graph(
            str(uuid.uuid4()), nodes=nodes, org_id="org", user_id="user",
            role="owner", cancel_event=cancel_event)
    finally:
        taskgraph.RUNNER_OVERRIDE = None


def _spec(nid: str, *, deps: list[str] | None = None, retries: int = 1,
          risk: str = "safe", timeout_s: float = 30.0) -> NodeSpec:
    return NodeSpec(id=nid, title=nid, agent="business", goal=f"{nid} kaam",
                    depends_on=deps or [], timeout_s=timeout_s,
                    retries=retries, risk=risk)


async def test_independent_nodes_run_in_parallel():
    """Level ke nodes OVERLAP karte hain (sequential hote to order alag)."""
    events: list[str] = []

    async def runner(node: NodeSpec) -> NodeOutcome:
        events.append(f"start:{node.id}")
        await asyncio.sleep(0.05)
        events.append(f"end:{node.id}")
        return NodeOutcome(node.id, "ok", output=f"{node.id} done")

    nodes = [_spec("base"),
             _spec("left", deps=["base"]), _spec("right", deps=["base"])]
    res = await _run_graph(nodes, runner)
    assert res["status"] == "completed"
    # parallel proof: left shuru hone se pehle right khatam nahi hua
    assert events.index("start:right") < events.index("end:left")
    assert events.index("start:left") < events.index("end:right")


async def test_failed_node_skips_dependents_keeps_branches():
    async def runner(node: NodeSpec) -> NodeOutcome:
        if node.id == "bad":
            return NodeOutcome(node.id, "failed", error="boom")
        return NodeOutcome(node.id, "ok", output=f"{node.id} ok")

    nodes = [_spec("bad"),
             _spec("child", deps=["bad"]),
             _spec("grandchild", deps=["child"]),
             _spec("lonely")]  # independent branch
    res = await _run_graph(nodes, runner)
    assert res["status"] == "failed"  # honest: ek node fail = run fail
    assert res["results"]["bad"]["status"] == "failed"
    assert res["results"]["child"]["status"] == "skipped"
    assert "bad" in res["results"]["child"]["error"]
    assert res["results"]["grandchild"]["status"] == "skipped"
    assert res["results"]["lonely"]["status"] == "ok"  # branch chala


async def test_safe_node_retries_until_success():
    calls = {"n": 0}

    async def runner(node: NodeSpec) -> NodeOutcome:
        calls["n"] += 1
        if calls["n"] < 3:
            return NodeOutcome(node.id, "failed", error="flaky")
        return NodeOutcome(node.id, "ok", output="third time lucky")

    res = await _run_graph([_spec("flaky", retries=2)], runner)
    assert res["status"] == "completed"
    assert res["results"]["flaky"]["attempts"] == 3
    assert res["results"]["flaky"]["output"] == "third time lucky"


async def test_sensitive_node_never_retries():
    calls = {"n": 0}

    async def runner(node: NodeSpec) -> NodeOutcome:
        calls["n"] += 1
        return NodeOutcome(node.id, "failed", error="nope")

    res = await _run_graph([_spec("money", retries=3, risk="sensitive")],
                           runner)
    assert calls["n"] == 1
    assert res["results"]["money"]["attempts"] == 1
    assert res["status"] == "failed"


async def test_node_timeout_is_honest():
    async def runner(node: NodeSpec) -> NodeOutcome:
        await asyncio.sleep(30)
        return NodeOutcome(node.id, "ok", output="late")

    res = await _run_graph([_spec("slow", timeout_s=0.3, retries=0)], runner)
    assert res["results"]["slow"]["status"] == "timeout"
    assert "0.3" in res["results"]["slow"]["error"]
    assert res["status"] == "failed"


async def test_empty_output_fails_verification():
    async def runner(node: NodeSpec) -> NodeOutcome:
        return NodeOutcome(node.id, "ok", output="   ")

    res = await _run_graph([_spec("mute")], runner)
    assert res["results"]["mute"]["status"] == "failed"
    assert res["results"]["mute"]["verification"] == "failed"
    assert res["status"] == "failed"


async def test_cancel_before_start_marks_all_cancelled():
    ev = asyncio.Event()
    ev.set()

    async def runner(node: NodeSpec) -> NodeOutcome:  # kabhi call nahi hona
        raise AssertionError("cancelled graph ne node chalayi")

    res = await _run_graph([_spec("a"), _spec("b", deps=["a"])], runner,
                           cancel_event=ev)
    assert res["status"] == "cancelled"
    assert all(r["status"] == "cancelled" for r in res["results"].values())


async def test_emergency_stop_cancels_rest():
    async def runner(node: NodeSpec) -> NodeOutcome:
        if node.id == "first":
            return NodeOutcome(node.id, "stopped",
                               output="🛑 Emergency stop active hai")
        raise AssertionError("e-stop ke baad node chali")

    nodes = [_spec("first"),
             _spec("second", deps=["first"]),
             _spec("third", deps=["second"])]
    res = await _run_graph(nodes, runner)
    assert res["status"] == "cancelled"
    assert res["results"]["first"]["status"] == "stopped"
    assert res["results"]["second"]["status"] == "cancelled"
    assert "emergency stop" in res["results"]["second"]["error"]


async def test_default_runner_injects_structured_input(monkeypatch):
    """Node input goal me JSON ban kar jata hai (asli data flow)."""
    from app.modules.agents.orchestrator import RunResult

    seen: dict = {}

    async def fake_run_agent(**kw):
        seen.update(kw)
        return RunResult(run_id="r1", agent=kw.get("agent_name") or "x",
                         language="en", steps=[], result="jawab",
                         status="completed")

    monkeypatch.setattr(taskgraph, "run_agent", fake_run_agent)
    node = NodeSpec(id="c", title="", agent="computer", goal="app kholo",
                    input={"action": "open", "target": "notepad"})
    oc = await taskgraph._run_with_agent(
        node, db=None, org_id="o", user_id="u", role="owner", locale="en")
    assert oc.status == "ok"
    assert "[structured input]" in seen["goal"]
    payload = json.loads(seen["goal"].split("[structured input]")[1])
    assert payload == {"action": "open", "target": "notepad"}


def test_request_cancel_registry():
    assert taskgraph.request_cancel("ghost-run") is False
    ev = asyncio.Event()
    taskgraph._CANCEL_EVENTS["live-run"] = ev
    try:
        assert taskgraph.request_cancel("live-run") is True
        assert ev.is_set()
    finally:
        taskgraph._CANCEL_EVENTS.pop("live-run", None)


# ============================================================= API
async def test_graph_api_full_flow(client, owner, monkeypatch):
    async def fake_runner(node: NodeSpec) -> NodeOutcome:
        await asyncio.sleep(0.02)
        return NodeOutcome(node.id, "ok", output=f"done {node.id}")

    monkeypatch.setattr(taskgraph, "RUNNER_OVERRIDE", fake_runner)
    body = {
        "goal": "parallel kaam ka graph",
        "nodes": [
            {"id": "base", "agent": "business", "goal": "plan banao",
             "input": {"objective": "test objective"}},
            {"id": "left", "agent": "research", "goal": "research karo",
             "depends_on": ["base"], "input": {"topic": "ai market"}},
            {"id": "right", "agent": "finance", "goal": "summary nikalo"},
        ],
    }
    r = await client.post("/api/v1/agents/graphs", json=body,
                          headers=owner["headers"])
    assert r.status_code == 201, r.text
    run_id = r.json()["run_id"]

    data: dict = {}
    for _ in range(120):
        g = await client.get(f"/api/v1/agents/graphs/{run_id}",
                             headers=owner["headers"])
        assert g.status_code == 200, g.text
        data = g.json()
        if data["status"] != "running":
            break
        await asyncio.sleep(0.05)
    assert data["status"] == "completed", data
    assert data["progress"] == 100
    assert data["results"]["left"]["status"] == "ok"
    assert data["results"]["right"]["status"] == "ok"
    assert data["results"]["base"]["verification"] == "ok"
    # structured messages: start → per-node → final
    types = [m["type"] for m in data["messages"]]
    assert types[0] == "start"
    assert types[-1] == "completed"
    assert {"base", "left", "right"} <= {m["frm"] for m in data["messages"]}

    lst = await client.get("/api/v1/agents/graphs", headers=owner["headers"])
    assert any(x["id"] == run_id for x in lst.json())


async def test_graph_api_422_cycle_and_types(client, owner):
    cyc = await client.post("/api/v1/agents/graphs", json={
        "goal": "g g",
        "nodes": [
            {"id": "a", "agent": "business", "goal": "x y",
             "input": {"objective": "test"}, "depends_on": ["b"]},
            {"id": "b", "agent": "business", "goal": "x y",
             "input": {"objective": "test"}, "depends_on": ["a"]},
        ]}, headers=owner["headers"])
    assert cyc.status_code == 422
    assert "cycle" in cyc.json()["detail"].lower()

    bad_type = await client.post("/api/v1/agents/graphs", json={
        "goal": "g g",
        "nodes": [{"id": "c", "agent": "computer", "goal": "app kholo",
                   "input": {"action": "open", "target": 123}}]},
        headers=owner["headers"])
    assert bad_type.status_code == 422
    assert "target" in bad_type.json()["detail"]


async def test_graph_api_rbac_and_org_isolation(client, owner, monkeypatch):
    """RBAC gate = `ai.chat` (same as /run) — viewer chala sakta hai,
    bina token nahi, doosri org ka data nahi. Har start ko completion
    tak poll karta hai taaki background task na bacha rahe."""

    async def fake_runner(node: NodeSpec) -> NodeOutcome:
        return NodeOutcome(node.id, "ok", output=f"done {node.id}")

    monkeypatch.setattr(taskgraph, "RUNNER_OVERRIDE", fake_runner)
    body = {"goal": "viewer ka graph", "nodes": [
        {"id": "a", "agent": "business", "goal": "plan banao",
         "input": {"objective": "t"}}]}

    # unauthenticated = 401
    r0 = await client.post("/api/v1/agents/graphs", json=body)
    assert r0.status_code == 401

    # viewer ke paas ai.chat hai → graph start allowed (real gate)
    suffix = owner["suffix"]
    inv = await client.post("/api/v1/orgs/members/invite", json={
        "email": f"viewer-{suffix}@example.com", "role": "viewer",
    }, headers=owner["headers"])
    assert inv.status_code in (200, 201), inv.text
    acc = await client.post("/api/v1/auth/accept-invite", json={
        "invite_token": inv.json()["invite_token"],
        "password": "Str0ng!Passw0rd", "full_name": "Viewer",
    })
    vh = {"Authorization": f"Bearer {acc.json()['access_token']}"}
    r = await client.post("/api/v1/agents/graphs", json=body, headers=vh)
    assert r.status_code == 201, r.text
    vid = r.json()["run_id"]
    for _ in range(60):
        g = await client.get(f"/api/v1/agents/graphs/{vid}", headers=vh)
        if g.json()["status"] != "running":
            break
        await asyncio.sleep(0.05)
    assert g.json()["status"] == "completed"

    # doosri org (naya owner) viewer ke run ko nahi dekh sakti → 404
    suffix2 = uuid.uuid4().hex[:10]
    resp2 = await client.post("/api/v1/auth/register", json={
        "organization_name": f"OtherCo {suffix2}",
        "email": f"other-{suffix2}@example.com",
        "password": "Str0ng!Passw0rd", "full_name": "Other", "locale": "en",
    })
    h2 = {"Authorization": f"Bearer {resp2.json()['access_token']}"}
    r2 = await client.get(f"/api/v1/agents/graphs/{vid}", headers=h2)
    assert r2.status_code == 404


async def test_graph_api_stale_cancel_and_conflict(client, owner):
    """Server restart ke baad atka 'running' row honestly cancel hoti hai."""
    import jwt as pyjwt

    from app.core.database import SessionLocal
    from app.models.work import TaskGraphRun

    token = owner["tokens"]["access_token"]
    org_id = pyjwt.decode(token, options={"verify_signature": False})["org"]
    run_id = str(uuid.uuid4())
    async with SessionLocal() as s:
        s.add(TaskGraphRun(
            id=run_id, organization_id=org_id, goal="stale run",
            status="running", nodes="[]", results="{}", messages="[]",
            progress=0))
        await s.commit()

    r = await client.post(f"/api/v1/agents/graphs/{run_id}/cancel",
                          headers=owner["headers"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled"
    assert "executor" in r.json()["note"]

    # dobara cancel = conflict (finished run)
    r2 = await client.post(f"/api/v1/agents/graphs/{run_id}/cancel",
                           headers=owner["headers"])
    assert r2.status_code == 409


async def test_graph_api_unknown_run_404(client, owner):
    r = await client.get(f"/api/v1/agents/graphs/{uuid.uuid4()}",
                         headers=owner["headers"])
    assert r.status_code == 404

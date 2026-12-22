"""Dependency-aware task graph execution (spec §10/§11).

Ek graph = nodes (agent + goal + structured input) + depends_on edges.
Execution model:
- `topo_levels` (Kahn): level = azaad nodes ka batch → level ke nodes
  PARALLEL (`asyncio.gather`), levels sequential (dependencies).
- Har node: per-node timeout, safe nodes par retry, output contract
  verification (OUTPUT_SCHEMA + khali result = fail).
- Node fail/blocked → uske dependents SKIPPED (honest reason),
  independent branches chalte rehte hain.
- E-stop ("stopped") ya user cancel → baaki nodes CANCELLED.
- Har completion par structured AgentMessage (from/to/type/payload) +
  progress row me persist + WS push (`task_graph_update`).

Runner injectable hai: prod = `run_agent` wrapper (LLM), tests = fake
(runner ko bina network ke lock karta hai). Saare DB sessions executor
apni apni kholta hai — request session par kabhi depend nahi karta.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from app.core.errors import ValidationFailed
from app.modules.agents.orchestrator import SPECIALISTS, run_agent

logger = logging.getLogger("jarvis.taskgraph")

MAX_NODES = 50
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,49}$")
RISKS = ("safe", "sensitive")

# Har agent ka output contract (spec §11 "output schema") — RunResult
# uniform hai, isliye ek hi schema sab agents par lagta hai.
OUTPUT_SCHEMA: dict[str, Any] = {
    "required": ["status", "result"],
    "properties": {
        "status": {"type": "string",
                   "enum": ["completed", "failed", "blocked",
                            "blocked_approval", "stopped"]},
        "result": {"type": "string"},
        "steps": {"type": "array"},
    },
}

# run_agent ke RunResult.status → node outcome status.
_STATUS_MAP = {
    "completed": "ok",
    "failed": "failed",
    "blocked": "blocked",
    "blocked_approval": "blocked",
    "stopped": "stopped",
}


# --------------------------------------------------------------- specs
@dataclass
class NodeSpec:
    id: str
    title: str
    agent: str
    goal: str
    depends_on: list[str] = field(default_factory=list)
    input: dict[str, Any] = field(default_factory=dict)
    timeout_s: float = 120.0
    retries: int = 1            # safe nodes tak mehdood
    risk: str = "safe"          # safe | sensitive (sensitive = no retry)


@dataclass
class NodeOutcome:
    node_id: str
    status: str                 # ok | failed | blocked | stopped |
                                # skipped | cancelled | timeout
    output: str = ""
    error: str | None = None
    attempts: int = 0
    duration_ms: int = 0
    verification: str = "ok"    # ok | failed (output contract)


@dataclass
class AgentMessage:
    frm: str                    # node id | "system"
    to: str                     # node id | "all"
    type: str                   # start | ok | failed | blocked | ...
    payload: dict[str, Any] = field(default_factory=dict)
    at: str = ""


def _type_ok(value: Any, type_name: str) -> bool:
    if type_name == "string":
        return isinstance(value, str)
    if type_name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if type_name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if type_name == "boolean":
        return isinstance(value, bool)
    if type_name == "array":
        return isinstance(value, list)
    if type_name == "object":
        return isinstance(value, dict)
    return True  # unknown declared type ko enforce nahi karte (honest: sirf jo likha)


def _validate_input(node_id: str, agent: str, data: dict) -> None:
    schema = SPECIALISTS[agent].input_schema or {}
    missing = [k for k in schema.get("required", []) if k not in data]
    if missing:
        raise ValidationFailed(
            f"Node '{node_id}' ({agent}) me required input missing: "
            f"{', '.join(missing)}")
    props = schema.get("properties", {})
    for key, value in data.items():
        want = props.get(key, {}).get("type")
        if want and not _type_ok(value, want):
            raise ValidationFailed(
                f"Node '{node_id}': input '{key}' ka type galat hai "
                f"({want} expected, {type(value).__name__} mila).")


def parse_graph(raw: list[dict]) -> list[NodeSpec]:
    """Validate + parse. Har error honest ValidationFailed (→ HTTP 422)."""
    if not raw:
        raise ValidationFailed("Graph me kam se kam 1 node chahiye.")
    if len(raw) > MAX_NODES:
        raise ValidationFailed(f"Graph me zyada se zyada {MAX_NODES} nodes "
                               f"ho sakte hain ({len(raw)} diye).")
    nodes: list[NodeSpec] = []
    seen: set[str] = set()
    for r in raw:
        nid = str(r.get("id") or "").strip()
        if not _ID_RE.match(nid):
            raise ValidationFailed(
                f"Node id '{nid}' invalid hai — a-z, 0-9, -, _ (max 50).")
        if nid in seen:
            raise ValidationFailed(f"Duplicate node id: '{nid}'")
        seen.add(nid)
        agent = str(r.get("agent") or "").strip()
        if agent not in SPECIALISTS:
            raise ValidationFailed(
                f"Node '{nid}': unknown agent '{agent}'. Available: "
                f"{', '.join(sorted(SPECIALISTS))}")
        goal = str(r.get("goal") or "").strip()
        if len(goal) < 3:
            raise ValidationFailed(
                f"Node '{nid}': goal kam se kam 3 characters ka hona chahiye.")
        depends = r.get("depends_on") or []
        if not isinstance(depends, list) or not all(
                isinstance(d, str) for d in depends):
            raise ValidationFailed(
                f"Node '{nid}': depends_on list of strings hona chahiye.")
        node_input = r.get("input") or {}
        if not isinstance(node_input, dict):
            raise ValidationFailed(
                f"Node '{nid}': input object hona chahiye.")
        _validate_input(nid, agent, node_input)
        try:
            timeout = float(r.get("timeout_s", 120))
            retries = int(r.get("retries", 1))
        except (TypeError, ValueError):
            raise ValidationFailed(
                f"Node '{nid}': timeout_s number aur retries integer "
                "hona chahiye.") from None
        if not 5.0 <= timeout <= 600.0:
            raise ValidationFailed(
                f"Node '{nid}': timeout_s 5–600 seconds ke beech ho.")
        if not 0 <= retries <= 3:
            raise ValidationFailed(f"Node '{nid}': retries 0–3 ho sakte hain.")
        risk = str(r.get("risk") or "safe")
        if risk not in RISKS:
            raise ValidationFailed(
                f"Node '{nid}': risk 'safe' ya 'sensitive' ho sakta hai.")
        nodes.append(NodeSpec(
            id=nid, title=str(r.get("title") or "")[:200], agent=agent,
            goal=goal, depends_on=list(depends), input=dict(node_input),
            timeout_s=timeout, retries=retries, risk=risk))
    ids = {n.id for n in nodes}
    for n in nodes:
        for dep in n.depends_on:
            if dep == n.id:
                raise ValidationFailed(
                    f"Node '{n.id}' apne aap par depend nahi kar sakta.")
            if dep not in ids:
                raise ValidationFailed(
                    f"Node '{n.id}' unknown dependency '{dep}' par depend "
                    "kar raha hai.")
    topo_levels(nodes)  # cycle check yahin (raise karega)
    return nodes


def topo_levels(nodes: list[NodeSpec]) -> list[list[NodeSpec]]:
    """Kahn's algorithm — level = azaad nodes (parallel batch)."""
    by_id = {n.id: n for n in nodes}
    pending: dict[str, set[str]] = {n.id: set(n.depends_on) for n in nodes}
    done: set[str] = set()
    levels: list[list[NodeSpec]] = []
    while pending:
        ready = sorted(i for i, deps in pending.items() if deps <= done)
        if not ready:
            raise ValidationFailed(
                "Graph me cycle hai: " + ", ".join(sorted(pending)))
        levels.append([by_id[i] for i in ready])
        for i in ready:
            del pending[i]
        done.update(ready)
    return levels


# -------------------------------------------------------------- runner
Runner = Callable[[NodeSpec], Awaitable[NodeOutcome]]

# Tests yahan fake runner lagate hain (LLM/network ke bina pura flow).
RUNNER_OVERRIDE: Runner | None = None

# User-cancel events — API endpoint inhe set karti hai.
_CANCEL_EVENTS: dict[str, asyncio.Event] = {}


def request_cancel(run_id: str) -> bool:
    """True = live executor mila (event set); False = koi executor nahi
    (server restart ke baad stale row)."""
    ev = _CANCEL_EVENTS.get(run_id)
    if ev is None:
        return False
    ev.set()
    return True


def _verify_output(oc: NodeOutcome) -> NodeOutcome:
    """Output contract check (§11 verification) — khali/failure = fail."""
    if oc.status == "ok" and not (oc.output or "").strip():
        oc.status = "failed"
        oc.verification = "failed"
        oc.error = "agent ne koi output nahi diya (empty result)"
    return oc


async def _run_with_agent(node: NodeSpec, *, db, org_id: str, user_id: str,
                          role: str, locale: str | None) -> NodeOutcome:
    goal = node.goal
    if node.input:
        goal = (f"{goal}\n\n[structured input]\n"
                + json.dumps(node.input, ensure_ascii=False, indent=1))
    res = await run_agent(
        db=db, org_id=org_id, user_id=user_id, role=role, goal=goal,
        agent_name=node.agent, locale=locale)
    mapped = _STATUS_MAP.get(res.status)
    if mapped is None:
        # Unknown status ko "ok" mat manna — honest fail.
        return NodeOutcome(
            node.id, "failed",
            error=f"unknown agent status '{res.status}' (output contract "
                  "violated)", verification="failed")
    return NodeOutcome(
        node.id, mapped, output=res.result or "",
        error=None if mapped == "ok" else (res.result or "")[:300])


# ----------------------------------------------------------- executor
async def execute_graph(
    run_id: str,
    *,
    nodes: list[NodeSpec],
    org_id: str,
    user_id: str,
    role: str,
    locale: str | None = None,
    session_factory: Callable | None = None,
    cancel_event: asyncio.Event | None = None,
) -> dict:
    """Graph chalao aur run row persist karte raho. Saare exceptions
    andar pakde jate hain (koi dangling task-exception nahi)."""
    from app.core.database import SessionLocal
    from app.core.ws import ws_broadcast
    from app.models.work import TaskGraphRun

    sf = session_factory or SessionLocal
    if cancel_event is None:
        cancel_event = _CANCEL_EVENTS.setdefault(run_id, asyncio.Event())
    else:
        _CANCEL_EVENTS[run_id] = cancel_event

    total = len(nodes)
    results: dict[str, dict] = {}
    messages: list[dict] = [asdict(AgentMessage(
        frm="system", to="all", type="start",
        payload={"nodes": total},
        at=_now()))]
    persist_lock = asyncio.Lock()
    cancelled = False
    cancel_reason = "user cancelled"

    async def persist(status: str) -> None:
        progress = round(len(results) * 100 / total) if total else 100
        async with persist_lock:
            try:
                async with sf() as session:
                    row = await session.get(TaskGraphRun, run_id)
                    if row is not None:
                        row.status = status
                        row.progress = progress
                        row.results = json.dumps(
                            results, ensure_ascii=False, default=str)
                        row.messages = json.dumps(
                            messages, ensure_ascii=False, default=str)
                        if status != "running":
                            row.finished_at = datetime.now(timezone.utc)
                        await session.commit()
            except Exception as exc:  # noqa: BLE001 — persist fail = log, chalte raho
                logger.error("graph %s persist failed: %s", run_id, exc)
        await ws_broadcast(
            org_id, "task_graph_update", run_id=run_id,
            status=status, progress=progress)

    async def record(node: NodeSpec, oc: NodeOutcome) -> None:
        oc = _verify_output(oc)
        results[node.id] = asdict(oc)
        messages.append(asdict(AgentMessage(
            frm=node.id, to="all", type=oc.status,
            payload={"title": node.title, "output": (oc.output or "")[:400],
                     "error": oc.error, "attempts": oc.attempts,
                     "verification": oc.verification},
            at=_now())))
        await persist("running")

    async def execute_one(node: NodeSpec) -> NodeOutcome:
        # dependency gate: koi dep ok nahi → skip (honest reason)
        bad = [d for d in node.depends_on
               if results.get(d, {}).get("status") != "ok"]
        if bad:
            return NodeOutcome(
                node.id, "skipped",
                error=f"dependency(s) ne fail/skip kiya: {', '.join(bad)}")
        max_attempts = 1 + (node.retries if node.risk == "safe" else 0)
        started = time.monotonic()
        attempts = 0
        while True:
            attempts += 1
            try:
                async with sf() as db:
                    if RUNNER_OVERRIDE is not None:
                        oc = await asyncio.wait_for(
                            RUNNER_OVERRIDE(node), timeout=node.timeout_s)
                    else:
                        oc = await asyncio.wait_for(
                            _run_with_agent(
                                node, db=db, org_id=org_id, user_id=user_id,
                                role=role, locale=locale),
                            timeout=node.timeout_s)
            except TimeoutError:
                oc = NodeOutcome(
                    node.id, "timeout",
                    error=f"node ne {node.timeout_s}s ka timeout paar kiya")
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 — node crash graph ko na mare
                oc = NodeOutcome(
                    node.id, "failed",
                    error=f"{type(exc).__name__}: {exc}"[:500])
            if (oc.status == "ok"
                    or oc.status in ("blocked", "stopped")
                    or attempts >= max_attempts):
                break
            # safe node ka transient fail → retry
            logger.warning("graph node %s attempt %d/%d failed (%s) — retry",
                           node.id, attempts, max_attempts, oc.status)
        oc.attempts = attempts
        oc.duration_ms = int((time.monotonic() - started) * 1000)
        return oc

    try:
        levels = topo_levels(nodes)  # defensive: parse ne pehle hi check kiya
        for level in levels:
            if cancelled or cancel_event.is_set():
                cancelled = True  # pre-start cancel bhi "cancelled" hi hai
                break
            outcomes = await asyncio.gather(
                *(execute_one(n) for n in level))
            for node, oc in zip(level, outcomes):
                await record(node, oc)
                if oc.status == "stopped":
                    cancelled = True
                    cancel_reason = "emergency stop"
            if cancel_event.is_set():
                cancelled = True
                cancel_reason = "user cancelled"
        # baaki nodes (cancelled hone par) honestly mark karo
        for node in nodes:
            if node.id not in results:
                results[node.id] = asdict(NodeOutcome(
                    node.id, "cancelled", error=cancel_reason))
        statuses = [r["status"] for r in results.values()]
        if cancelled or "stopped" in statuses:
            final = "cancelled"
        elif all(s == "ok" for s in statuses):
            final = "completed"
        else:
            final = "failed"
        messages.append(asdict(AgentMessage(
            frm="system", to="all", type=final,
            payload={"ok": statuses.count("ok"), "total": total},
            at=_now())))
        await persist(final)
        return {"run_id": run_id, "status": final, "results": results}
    except Exception as exc:  # noqa: BLE001 — hamesha row finalize karo
        logger.exception("graph %s crashed", run_id)
        try:
            results.setdefault("__graph__", asdict(NodeOutcome(
                "__graph__", "failed", error=str(exc)[:500])))
            await persist("failed")
        except Exception:  # noqa: BLE001
            logger.exception("graph %s final persist failed", run_id)
        return {"run_id": run_id, "status": "failed", "error": str(exc)}
    finally:
        _CANCEL_EVENTS.pop(run_id, None)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

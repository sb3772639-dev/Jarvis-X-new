# Agent System — orchestrator, task graphs, approvals

Evidence-based documentation: every claim below was verified against the code at the cited
file/line reference (line numbers as of this writing). Unimplemented or partially
implemented behaviour is marked **NOT IMPLEMENTED** / **PARTIAL** honestly.

Status vocabulary: **PASS / FAIL / BLOCKED / NOT IMPLEMENTED / PARTIAL**.

---

## 1. Components

| Component | File | Size | Role |
|---|---|---|---|
| Orchestrator (Jarvis Brain) | `backend/app/modules/agents/orchestrator.py` | 2,440 lines | specialist routing, tool loop, approvals, reply cache |
| Task graph executor | `backend/app/modules/agents/taskgraph.py` | 427 lines | validated DAGs, parallel levels, per-node timeout/retry |
| HTTP API | `backend/app/api/v1/agents.py` | 868 lines | runs, approvals, e-stop, graphs, voice-command, desktop pairing |
| Models | `backend/app/models/ai.py`, `backend/app/models/work.py` | — | `AgentRun`, `Approval`, `EmergencyStop`, `TaskGraphRun` |
| UI | `frontend/src/app/dashboard/agents/page.tsx`, `frontend/src/app/dashboard/tasks/page.tsx` | — | runs catalog + graph panel |

---

## 2. Orchestrator — `orchestrator.py`

### 2.1 `AgentSpec` and the 15 specialists — **PASS**

`AgentSpec` (`:53-67`): frozen dataclass with `name`, `display_name`, `description`,
`system_prompt`, `triggers`, `tools`, and `input_schema` (JSON-schema subset used to
validate task-graph node input).

`SPECIALISTS` (`:70-233`) contains **15 entries** (counted from the dict):

| # | Key | Display name | Tools (from the dict) |
|---|---|---|---|
| 1 | `jarvis` | Jarvis Brain | `company_overview`, `list_tasks`, `create_task`, `record_memory`, `draft_job_reply`, `draft_followup`, `create_social_post`, `find_clients` |
| 2 | `research` | Research Agent | `web_fetch`, `search_documents`, `draft_job_reply` |
| 3 | `business` | Business Agent | `list_tasks`, `create_task`, `list_projects`, `find_clients` |
| 4 | `finance` | Finance Assistant | `financial_summary`, `list_invoices` |
| 5 | `hr` | HR Assistant | `hr_summary`, `list_employees` |
| 6 | `crm` | Sales/CRM Agent | `crm_summary`, `list_leads`, `draft_followup`, `whatsapp_send` |
| 7 | `marketing` | Marketing Agent | `record_memory`, `create_social_post` |
| 8 | `support` | Customer Support Agent | `list_tickets` |
| 9 | `document` | Document Agent | `search_documents`, `list_documents` |
| 10 | `computer` | Computer Control Agent | `computer_control` |
| 11 | `security` | Security Monitoring Agent | `audit_tail`, `emergency_stop_status` |
| 12 | `trading` | Trading Department Agent | `trading_status` |
| 13 | `dropshipping` | Dropshipping Department Agent | `dropship_status` |
| 14 | `outreach` | Outreach / Client Finder | `find_clients`, `list_leads`, `whatsapp_send` |
| 15 | `video` | Video Automation Agent | *(none — `tools=()`)* |

Notes verified in code:

- `openai_tools()` always appends the core trio `company_overview`, `create_task`,
  `list_tasks` if the spec does not already list them, plus any MCP tools (`:1305-1315`).
- 12 of the 15 specs get an `input_schema` from `_INPUT_SCHEMAS` (`:241-288`);
  `jarvis`, `trading`, `dropshipping` stay free-form (comment `:236-240`).
- The dashboard subtitle says *"10 specialist agents + Jarvis orchestrator"*
  (`frontend/src/app/dashboard/agents/page.tsx:150`) while `GET /ai/agents` returns all 15
  (`backend/app/api/v1/ai.py:299-309`) — **stale UI copy (PARTIAL)**.

### 2.2 Routing — `route_agent()` (`:291-301`)

Counts substring hits of each spec's `triggers` in the lower-cased text, keeps the highest
non-zero count, and falls back to `SPECIALISTS["jarvis"]`. Ties are broken by dict order
(first highest wins because the comparison is strict `>`). No LLM call is involved.

### 2.3 `run_agent()` pipeline (`:1826-2266`)

| # | Step | Evidence |
|---|---|---|
| 1 | Injection guard (`guard_scan`) — blocked input returns `status="blocked"` with findings, **no run row** | `:1839-1851` |
| 2 | Language detection; voice + Urdu → `roman_ur` (SAPI cannot read Urdu script) | `:1853-1858` |
| 3 | Spec = explicit `agent_name` else `route_agent(goal)` | `:1859` |
| 4 | Operating mode loaded (`research`/`assisted`/`authorized`, default `assisted`) | `:1861-1865`, `backend/app/core/modes.py:28-29` |
| 5 | Emergency stop check → `status="stopped"`, **no run row** | `:1867-1876` |
| 6 | Reply-cache hit → returned immediately with `provider = "<provider>+cache"` | `:1878-1892` |
| 7 | `AgentRun` row created with `status="running"` | `:1894-1899` |
| 8 | MCP tools loaded (active + connected servers, `allowed_tools` only) | `:1901-1902`, `:1355-1402` |
| 9 | Memory block injected (5 rows for voice, 20 otherwise) | `:1908-1916` |
| 10 | Prompt built (system prompt + language rule + memory + voice 15-word rule) | `:1942-1980` |
| 11 | Plan: **heuristic first** (`heuristic_tool`), model tool-calls only as fallback | `:1993-2024` |
| 12 | Bounded tool loop — `MAX_STEPS = 6`, `MAX_TOOL_RETRIES = 2` | `:33-34`, `:2027-2089` |
| 13 | Synthesis: voice instant reply → answer call → deterministic report | `:2091-2174` |
| 14 | Language safety-net rewrite for `roman_ur`/`ur` when the answer is in the wrong language | `:2183-2202` |
| 15 | Persist run + per-day `task_summary` memory, then optionally cache | `:2204-2258` |

Tool-loop gates, each recorded as an honest step:

- Unknown tool → step `unknown_tool` (`:2031-2034`).
- Role gate: `viewer` cannot `create_task` / `create_social_post` → step `denied`
  (`:2036-2040`).
- Research mode blocks risks `{"external", "system", "destructive", "financial"}` before
  the handler runs → step `blocked_mode` (`:2044-2054`,
  `backend/app/core/modes.py:33-35`).
- `EmergencyStopActive` inside a tool → step `stopped`, loop breaks (`:2070-2073`).
- `TypeError` (bad model args) and generic errors are retried up to
  `MAX_TOOL_RETRIES = 2` extra attempts (`:2074-2087`).
- Model-provided calls with a missing/blank required argument are dropped before
  execution (`_call_has_required_args`, `:1774-1786`, applied `:2020-2023`).

### 2.4 `RunResult` and statuses — **PASS with one honest quirk**

`RunResult` (`:1760-1771`): `run_id, agent, language, steps, result, status, approvals,
provider, fallback, guard_findings`.

| `status` | Exact derivation | Run row? |
|---|---|---|
| `blocked` | guard verdict blocked (early return, `run_id=""`) | no |
| `stopped` | e-stop active before start (early return, `run_id=""`) | no |
| `blocked_approval` | any step has `status == "approval_required"` | yes (`:2207-2208`) |
| `blocked` | any step has `status == "blocked_mode"` (research mode) | yes (`:2209-2210`) |
| `failed` | steps non-empty **and every** step in `("error", "unknown_tool")` | yes (`:2211-2213`) |
| `completed` | everything else | yes (`:2214-2215`) |

**Quirk (observed in code, PARTIAL):** a run interrupted by e-stop *during* the tool loop
produces a step with `status="stopped"` (`:2070-2073`), which matches neither the `failed`
predicate nor the blocked predicates, so the run row falls through to **`completed`**.
Likewise a run whose steps are all `arg_error` (retries exhausted) is recorded as
`completed`. No code path writes `"stopped"` into an `AgentRun` row; the model comment
lists `running | completed | failed | blocked_approval | stopped`
(`backend/app/models/ai.py:85`) and omits the `blocked` value that `run_agent` really
writes — **comment drift**.

### 2.5 Reply cache (`:36-50`, `:1878-1892`, `:2244-2258`) — **PASS**

- Key: `(org_id, user_id, whitespace-collapsed lower-cased goal, language)`.
- TTL **60 s**, cap **256 entries** (cache is cleared wholesale when full, `:2248-2249`).
- Only runs whose steps are **all** in `_CACHEABLE_TOOLS` (15 read-only tools:
  `company_overview`, `list_tasks`, `list_projects`, `financial_summary`, `list_invoices`,
  `hr_summary`, `list_employees`, `crm_summary`, `list_leads`, `list_products`,
  `list_tickets`, `list_documents`, `search_documents`, `audit_tail`,
  `emergency_stop_status`) and whose status is `completed` are stored (`:42-47`, `:2246`).
- Offline-fallback runs are never cached (`:2246` `not fallback`).
- The cache is checked **after** the emergency-stop check (a stop is never answered from
  cache) and **before** the run row is created (a hit executes nothing) — comment
  `:1879-1881`.
- Side-effecting tools are never cached: "asking twice must act twice" (`:37-41`).

### 2.6 Approval gates (`:321-413`) — **PASS**

`request_approval()` creates an `Approval` row (48 h expiry, `:347`) and behaves per
operating mode:

| Mode | Behaviour | Evidence |
|---|---|---|
| `research` | raises `ValidationFailed` — no approval row is ever created (defence in depth behind the pre-handler risk gate) | `:330-335` |
| `assisted` (default) | `status="pending"` + in-app notification to approvers | `:344`, `:360-365` |
| `authorized` (owner-set, password-protected) | `status="approved"` at creation, then **auto-executed** through the same `_execute_approved` used by the Approvals page, audited as `approval.auto_approved` | `:344`, `:349-378`, `:382-393` |

`approval_result()` (`:396-413`) returns `approval_required` for pending requests and `ok`
with the **real execution outcome string** for already-approved ones (e.g.
`stored_in_outbox (SMTP not configured — nothing was sent)`), so no model/voice layer can
claim a send that did not happen.

Approval-consuming actions (handlers in `orchestrator.py` + executor in
`backend/app/api/v1/agents.py:169-269`): `send_email`, `whatsapp_send`,
`computer_control`, `create_social_post` (risk `external`), `mcp_tool`, and the gated
`delete_document` / `system_change` / `financial_transaction` actions
(`approved_gate_cleared`).

### 2.7 Tool layer — **PASS**

- **27 tools** registered via `@tool(...)` (grep count in `orchestrator.py`), each with a
  `risk` label: `safe | medium | external | destructive | financial | system`
  (`:417-437`).
- All handlers are org-scoped through `ToolContext(org_id=…)` (`:305-318`); every tool
  loop iteration re-checks `assert_not_stopped()` (`:2060`).
- `heuristic_tool()` (`:1406-1580`) is a keyword planner covering create-task, send-email,
  WhatsApp send, social post, client finder, job application, follow-up, window listing,
  file/URL actions and a read-only rules list; it refuses to invent recipients or targets
  (returns `None` instead, `:1419-1422`, `:1519`).
- MCP tools are prefixed `mcp_<server8>_<tool>` and **always** create an approval before
  execution (`:1381-1401`); their descriptions are wrapped as untrusted data (`:1374-1378`).

### 2.8 Fast paths — **PASS**

- **Heuristic-first planning**: common intents never touch the LLM (`:1982-1995`).
- **Voice instant reply** `_voice_instant_reply()` (`:1583-1756`): single-step,
  successful results for `en`/`roman_ur` are formatted from hand-written templates with
  **zero LLM calls** (overview, tasks, finance, HR, CRM, invoices, employees, trading,
  dropship, approval-required actions). Anything else falls back to the model path.
- Answer call is skipped when the heuristic already produced the result (`:2103`).

---

## 3. Task graph — `taskgraph.py`

### 3.1 `parse_graph()` validation — **PASS** (every failure = `ValidationFailed` → HTTP 422)

| Check | Limit / rule | Evidence |
|---|---|---|
| Non-empty graph | ≥ 1 node | `:131-132` |
| Node count | `MAX_NODES = 50` | `:35`, `:133-135` |
| Node id | `^[a-z0-9][a-z0-9_-]{0,49}$`, unique | `:36`, `:140-145` |
| Agent | must be a key of `SPECIALISTS` | `:146-150` |
| Goal | ≥ 3 characters | `:151-154` |
| `depends_on` | list of strings; no self-dependency; every dep must exist | `:155-159`, `:186-194` |
| `input` | must be an object; validated against the agent's `input_schema` | `:160-164`, `:113-126` |
| `timeout_s` | **5.0 – 600.0** seconds (default 120) | `:166`, `:172-174` |
| `retries` | **0 – 3** (default 1) | `:167`, `:175-176` |
| `risk` | `safe` or `sensitive` only | `:37`, `:177-180` |
| Cycle | detected by calling `topo_levels()` during parse | `:195`, `:207-209` |

`input_schema` validation (`:113-126`): required keys must be present; declared property
types are enforced (`string/integer/number/boolean/array/object`, booleans excluded from
`integer`); **unknown declared types are not enforced** (honest comment `:110`); extra
keys are allowed (forward-compat, `:64-67`).

### 3.2 `topo_levels()` — parallel batches — **PASS**

Kahn's algorithm (`:199-214`): each level is the set of nodes whose dependencies are all
done; nodes inside a level are executed concurrently with `asyncio.gather`, levels run
sequentially (`:381-386`). A cycle that survived parsing raises `ValidationFailed` with
the remaining node ids (`:207-209`). Sorted ids make level order deterministic (`:206`).

### 3.3 Execution semantics (`execute_graph`, `:268-423`) — **PASS**

| Behaviour | Implementation | Evidence |
|---|---|---|
| Per-node timeout | `asyncio.wait_for(..., timeout=node.timeout_s)` → outcome `timeout` with the value in the error | `:350-361` |
| Retries | `max_attempts = 1 + retries` for `risk == "safe"`, **1** for `sensitive` (never retries) | `:342`, `:368-374` |
| No retry on | `blocked` / `stopped` outcomes (break immediately) | `:368-371` |
| Skip on dependency failure | before running, any dep whose result is not `ok` → outcome `skipped` with the failing dep names | `:335-341` |
| Independent branches keep running | skip only affects the dependent chain (test `test_failed_node_skips_dependents_keeps_branches`) | `tests/test_taskgraph.py:126-142` |
| E-stop propagation | outcome `stopped` sets `cancelled=True`, reason `"emergency stop"`; remaining nodes are marked `cancelled` | `:389-399` |
| User cancel | `request_cancel(run_id)` sets a per-run `asyncio.Event`; checked before each level and after each level | `:227-234`, `:382`, `:392-394` |
| Structured messages | `AgentMessage(frm, to, type, payload, at)` per node + `start`/final system messages, persisted in `messages` and pushed over WS (`task_graph_update`) | `:88-95`, `:293-296`, `:326-331`, `:319-321` |
| Persistence | own DB session per write via `session_factory` (never the request session), progress = completed/total % | `:301-318` |
| Crash safety | all exceptions caught inside; the run row is always finalized (`failed`) | `:413-421` |
| Test seam | `RUNNER_OVERRIDE` module global replaces the LLM runner (set to `None` again by the test helper) | `:221`, `:349-351` |

Default runner `_run_with_agent()` (`:246-264`) appends `node.input` to the goal as a
`[structured input]` JSON block and maps `RunResult.status` through `_STATUS_MAP`
(`completed→ok`, `failed→failed`, `blocked|blocked_approval→blocked`, `stopped→stopped`);
an unknown status is an honest `failed` with `verification="failed"` (`:256-261`).

### 3.4 Output verification — **PARTIAL (read the code, not just the constant)**

- `_verify_output()` (`:237-243`): an `ok` outcome with empty/whitespace output is
  downgraded to `failed`, `verification="failed"`, error
  `"agent ne koi output nahi diya (empty result)"`. Covered by
  `test_empty_output_fails_verification`.
- `OUTPUT_SCHEMA` (`:41-50`) declares `required: [status, result]` with the status enum
  `completed|failed|blocked|blocked_approval|stopped`. **Honest note:** this dict is
  declared and referenced only in the module docstring — grep shows no runtime consumer.
  The enforced parts of the "output contract" are the empty-output check above and the
  unknown-status rejection in `_STATUS_MAP` handling. Full JSON-schema validation of node
  output is **NOT IMPLEMENTED**.

### 3.5 Final run status (`:400-412`)

| Final status | Rule |
|---|---|
| `cancelled` | any cancel flag, or any node outcome `stopped` |
| `completed` | every node outcome `ok` |
| `failed` | anything else (includes `skipped`, `timeout`, `failed`, `blocked`) |

Matches `TaskGraphRun.status` comment `running | completed | failed | cancelled`
(`backend/app/models/work.py:147`).

---

## 4. HTTP API — `backend/app/api/v1/agents.py`

Permission constants (`:25-27`): `ai.chat` (all roles, `permissions.py:124,148`),
`approval.decide` (manager+, `:81-110`), `security.manage` (manager+, `:103`).

| Endpoint | Auth | Audit action | Notes |
|---|---|---|---|
| `POST /agents/run` (201) | `ai.chat` | `agent.run` | body `goal` 3–4000 chars, optional `agent`, `provider` (`:30-55`) |
| `GET /agents/runs` | `ai.chat` | — | `limit` 1–200, optional `status` filter (`:58-77`) |
| `GET /agents/runs/{id}` | `ai.chat` | — | org-scoped, 404 otherwise (`:80-92`) |
| `GET /agents/approvals` | `ai.chat` | — | default `status=pending`; users without `approval.decide` only see **their own** requests and get `can_decide: false` (`:111-128`) |
| `POST /agents/approvals/{id}/decide` | `approval.decide` | `approval.approved` / `approval.rejected` | 409 if not pending; expired → row set `expired` + 409; approving runs `_execute_approved` (`:132-166`) |
| `DELETE /agents/approvals/{id}` | `ai.chat` + requester-or-approver | — | only `pending` → `cancelled` (`:283-303`) |
| `GET /agents/emergency-stop` | `ai.chat` | — | `{active, reason, activated_at}` (`:307-314`) |
| `POST /agents/emergency-stop` | `security.manage` | `security.emergency_stop.activate` / `.deactivate` | + notification (`:669-700`) |
| `POST /agents/emergency-stop/agent` | desktop `X-Agent-Token` | `security.emergency_stop.activate` | **activate only** — unlock requires a human on the dashboard (`:707-751`) |
| `POST /agents/voice-command` | desktop `X-Agent-Token` | `agent.voice_command` | runs as the org's active owner; e-stop short-circuits (`:532-618`) |
| `POST /agents/graphs` (201) | `ai.chat` | `agent.graph_run` | `parse_graph` first (honest 422), row committed, then `asyncio.create_task(execute_graph)` (`:792-818`) |
| `GET /agents/graphs` | `ai.chat` | — | `limit` 1–100, summary dump (`:821-831`) |
| `GET /agents/graphs/{id}` | `ai.chat` | — | detail: `nodes`, `results`, `messages` (`:834-839`) |
| `POST /agents/graphs/{id}/cancel` | `ai.chat` | `agent.graph_cancel` (stale rows only) | live executor → `{status: "cancelling"}`; no executor (restart) → row finalized `cancelled` + audit; already finished → 409 (`:842-868`) |
| `POST /agents/desktop-token` | `computer.use` | `agent.desktop_token.issue` | (`:361-396`) |
| `POST /agents/desktop/pair` | desktop token | `agent.desktop.pair` | (`:397-428`) |
| `POST /agents/desktop-jobs/{id}/result` | desktop token | `agent.desktop.executed` / `.failed` / `.rejected` | (`:625-666`) |

Other audit actions written by the orchestrator: `approval.auto_approved`
(`orchestrator.py:371-378`).

`GraphNodeIn` mirrors the parser limits at the Pydantic layer too: id pattern, goal
3–4000, `timeout_s` 5–600, `retries` 0–3, `risk` `safe|sensitive`, `nodes` 1–50
(`:755-771`).

---

## 5. Models

### `AgentRun` (`backend/app/models/ai.py:72-91`)

`id (UUID PK)`, `organization_id`, `initiated_by`, `goal (Text)`, `agent (default
"jarvis")`, `plan (JSON)`, `steps (JSON)`, `status (default "running", indexed)`,
`result (Text)`, `error (Text)`, `started_at`, `finished_at`.

### `TaskGraphRun` (`backend/app/models/work.py:132-158`)

`id (UUID PK)`, `organization_id`, `goal (Text)`, `status` (`running|completed|failed|
cancelled`), `nodes` (JSON array text), `results` (`{node_id: {status, output, error,
attempts, duration_ms, verification}}`), `messages` (structured agent messages),
`progress (0-100)`, `created_by`, `created_at`, `finished_at`.

### `Approval` (`work.py:94-117`)

`id`, `organization_id`, `requested_by`, `requested_by_label`, `action`, `target`,
`payload (JSON text)`, `status` (`pending|approved|rejected|expired|cancelled`),
`risk_level`, `decided_by`, `decided_at`, `reason`, `created_at`, `expires_at`
(created as +48 h by `request_approval`).

### `EmergencyStop` (`work.py:120-129`)

PK = `organization_id` (one row per org), `active (bool)`, `reason`, `activated_by`,
`activated_at`.

---

## 6. Frontend

### `dashboard/agents/page.tsx` — **PASS (no polling)**

- Loads `GET /ai/agents` + `GET /agents/runs` + `GET /agents/emergency-stop` **once on
  mount** (`:70-88`); there is **no auto-refresh interval** — the list updates after a new
  run or stop toggle (`:111`, `:129`).
- Start run: `POST /agents/run` with `{goal, agent}`; the returned steps are shown
  immediately as the run detail (`:90-117`).
- Run detail: `GET /agents/runs/{id}` (`:135-142`).
- Emergency-stop toggle is rendered only for `can("security.manage")` and prompts for a
  recorded reason (`:119-133`, `:152-155`).
- `pendingApprovals` is derived from runs whose status is `blocked_approval` (`:144`).

### `dashboard/tasks/page.tsx` → `GraphsPanel` — **PASS**

- List `GET /agents/graphs`, polled every **4 s only while some run is `running`**
  (`:384-389`).
- Open detail `GET /agents/graphs/{id}`; while that run is `running` the detail is
  re-polled every **2.5 s** (`:397-407`).
- Create: node rows (`id`, `agent`, `goal`, comma-separated `deps`, JSON `input`) posted to
  `POST /agents/graphs` (`:430-472`). **Honest note:** the form does **not** expose
  `timeout_s`, `retries` or `risk`, so created graphs use the server defaults (120 s,
  1 retry, `safe`).
- Cancel button → `POST /agents/graphs/{id}/cancel` (`:417-428`).
- Detail view renders per-node `attempts`, `verification`, status, and the structured
  `frm → to` messages (`:626`, `:645-655`).
- Panel is gated by `can("ai.chat")` (`:346`).

---

## 7. Tests

`backend/tests/test_taskgraph.py` is the **only** parametrized file in `backend/tests`
(grep `mark.parametrize` → 1 hit), so `def test_` counts equal collected cases everywhere
else.

| File | Tests | What it locks down |
|---|---|---|
| `backend/tests/test_taskgraph.py` | **18 functions → 29 cases** (1 function × 12 parametrized rejections) | parse/422 rules, cycle detection, parallel overlap proof, skip-on-failure, safe-retry vs sensitive-no-retry, timeout, empty-output verification, cancel, e-stop propagation, structured-input injection, cancel registry, full API flow, RBAC/org isolation, stale cancel, 404 |
| `backend/tests/test_ai.py` | 9 | `/agents/run`, injection block, approval flow for `send_email`, catalog, memory |
| `backend/tests/test_ai_stream.py` | 9 | streaming chat path (same `run_agent`), injection block, SSE contract |
| `backend/tests/test_drafting.py` | 10 | drafting tools + heuristic routing, side-effect-free drafts |
| `backend/tests/test_language.py` | 11 | language detection, wrong-language detection, rewrite prompts |
| `backend/tests/test_whatsapp.py` | 15 | WhatsApp tool honesty, approval gate, specialist coverage |
| `backend/tests/test_whatsapp_flow.py` | 20 | local WhatsApp command parsing/approval flow |
| `backend/tests/test_social.py` | 21 | social publish approval gate + heuristic routing |
| `backend/tests/test_desktop.py` | 14 | computer-control approval queue, e-stop hotkey activate-only |
| `backend/tests/test_modes.py` | 6 | research-mode blocking, authorized-mode auto-approve + honest voice reply |
| `backend/tests/test_security.py` | 6 | e-stop blocks agent runs, audit isolation |
| `backend/tests/test_rbac.py` | 6 | approval visibility, e-stop permission |
| `backend/tests/test_notifications.py` | 5 | e-stop notifications |
| `backend/tests/test_voice_replies.py` | 4 | zero-LLM voice instant replies |

**Honest caveats about the test suite:**

- No test runs a real LLM: task-graph tests use `RUNNER_OVERRIDE` / monkeypatched
  `run_agent` (`test_taskgraph.py:91-97`, `:237`), API tests rely on the heuristic plan or
  the offline model fallback. **Real-model behaviour (tool calls from qwen/gemini) is NOT
  covered by automated tests** — it is exercised manually (see `docs/KNOWN_GAPS.md`).
- Files outside this table (e.g. `test_grow.py`, `test_whatsapp.py`) also hit
  `/agents/approvals`; they are counted only once above where listed.
- No test asserts the `arg_error → completed` or mid-loop `stopped → completed` run-status
  quirk described in §2.4 — it is reported here from code reading only.

---

## 8. Honest status summary

| Area | Status | Evidence |
|---|---|---|
| Specialist routing + 15-agent catalog | **PASS** | `orchestrator.py:70-301`, `ai.py:299-309` |
| Tool loop with bounded steps/retries | **PASS** | `:33-34`, `:2027-2089` |
| Approval gates (assisted / authorized / research) | **PASS** | `:322-413`, `modes.py` |
| Reply cache (read-only, 60 s, 256 max) | **PASS** | `:36-50`, `:2244-2258` |
| Emergency stop (pre-run + mid-tool) | **PASS** | `:1867-1876`, `:2060-2073` |
| Task-graph validation, parallel levels, timeout/retry/skip/cancel | **PASS** | `taskgraph.py` (§3) |
| Graph output contract | **PARTIAL** — empty-output + unknown-status checks only; `OUTPUT_SCHEMA` constant is unused at runtime | `:41-50`, `:237-243` |
| Run-status accuracy under e-stop / `arg_error` | **PARTIAL** — such runs are recorded `completed` | `:2070-2087`, `:2211-2215` |
| Model-comment accuracy (`AgentRun.status` list) | **PARTIAL** — comment omits `blocked`, lists `stopped` which is never persisted | `models/ai.py:85` |
| Sub-agent (multi-agent conversation) messaging | **NOT IMPLEMENTED** — `AgentMessage` rows exist only for graph nodes; there is no node-to-node agent chatter channel | `taskgraph.py:88-95` (messages are `frm → all`) |
| Async/background `POST /agents/run` | **NOT IMPLEMENTED** — `/run` executes synchronously in the request; only graphs run in the background | `agents.py:36-55` vs `:815-817` |
| Automated tests with a real LLM | **NOT IMPLEMENTED** | §7 |

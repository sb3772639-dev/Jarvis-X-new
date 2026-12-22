# Security Architecture — JARVIS X

> Verified by reading the code (`backend/app/…`) on 2026-12-22. Status
> vocabulary: **PASS** · **FAIL** · **BLOCKED** · **NOT IMPLEMENTED** ·
> **PARTIAL**. Anything not implemented is said to be not implemented —
> no security control is claimed here that does not exist in the code.

## 0. Summary

| Area | Status | Where |
|---|---|---|
| Password hashing (Argon2id) | PASS | `core/security.py` |
| JWT access/refresh + server-side session | PASS | `core/security.py`, `core/deps.py` |
| Login lockout + auth rate limit | PASS | `api/v1/auth.py`, `core/ratelimit.py` |
| MFA (TOTP) | PASS | `core/security.py`, `api/v1/auth.py` |
| RBAC (5 roles, permission matrix) | PASS | `core/permissions.py`, `core/deps.py` |
| Approval gates for sensitive actions | PASS (see §4 for exact scope) | `modules/agents/orchestrator.py`, `api/v1/agents.py` |
| Emergency stop (org kill switch) | PASS | `models/work.py`, `api/v1/agents.py`, `desktop/voice.py` |
| Audit logging | PASS (no secrets found in payloads) | `core/audit.py` |
| Rate limiting (Redis + fallback) | PARTIAL — Redis not running here | `core/ratelimit.py` |
| Secrets handling (`.env` only, prod validation) | PASS | `core/config.py`, `main.py`, `tests/conftest.py` |
| Tenant isolation (app-level) | PASS | `core/deps.py` + per-query `organization_id` |
| PostgreSQL row-level security | NOT IMPLEMENTED | `core/database.py` docstring |
| Desktop pairing tokens | PASS | `api/v1/agents.py` |
| Prompt-injection guard | PASS (heuristic) | `modules/security/injection_guard.py` |
| OAuth social sign-in (Google/MS/Slack) | NOT IMPLEMENTED | no routes in `api/v1/auth.py` |

---

## 1. Authentication

### 1.1 Passwords — PASS

- **Argon2id** via `argon2.PasswordHasher(time_cost=2, memory_cost=64 MiB,
  parallelism=2)` — `core/security.py`.
- `password_strength_ok()`: minimum **10 characters** and at least **3 of
  4** character classes (lower, upper, digit, symbol).
- Verification failures (`InvalidHashError`, `VerificationError`) return
  `False` — never an exception that could leak hash state.

### 1.2 JWT — PASS

- Algorithm **HS256**, signed with `JWT_SECRET_KEY` (env-only).
- `issue_token_pair()` → access **15 min** (`jwt_access_ttl_min`) and
  refresh **14 days** (`jwt_refresh_ttl_days`), both carrying `sub`,
  `type`, `iat`, `exp`, `jti`; access additionally carries `org`, `role`,
  `sid` (session id).
- `decode_token()` validates signature, expiry **and** token type — an
  access token can never be replayed as a refresh token (and vice versa).
- Production refuses the shipped dev defaults: `_validate_production_settings()`
  in `main.py` rejects secrets shorter than 32 chars, values starting
  with `dev-only-`/`change-me`, `SECRET_KEY == JWT_SECRET_KEY`, non-HTTPS
  base URLs, non-PostgreSQL DB, empty `REDIS_URL` and an invalid
  `CREDENTIALS_KEY` — the app **fails to start** otherwise.

### 1.3 Sessions — PASS

- `UserSession` (`models/identity.py`): `id` = JWT `sid`, `user_id`,
  `organization_id`, `refresh_jti`, `ip`, `user_agent`, `created_at`,
  `expires_at`, `revoked_at`, `last_seen_at`.
- Every authenticated request re-checks the session (`core/deps.py`):
  missing/revoked → `"Session revoked"`, past `expires_at` → `"Session
  expired"`. So logout (`POST /auth/logout` sets `revoked_at`) kills
  access tokens before their own expiry.
- `refresh` re-validates the session before issuing a new pair; inactive
  users (`is_active=False`) and inactive organizations are rejected.

### 1.4 Brute-force controls — PASS

- `MAX_FAILED_LOGINS = 5` → `locked_until = now + 15 min`
  (`api/v1/auth.py`); locked accounts get a 423-style refusal with the
  unlock time; successful login resets the counter.
- Rate limits: `limit_auth()` = **10 requests/min per IP+user** on
  register/login/mfa/refresh/accept-invite; all other `/api/*` traffic is
  limited to **120/min** (`limit_api` in the `request_guard` middleware).

### 1.5 MFA — PASS

- TOTP (`pyotp`) with `setup` → `enable` (code confirmation required) →
  `disable` (code required). Secrets are stored **encrypted**
  (`mfa_secret_enc` via Fernet), decrypted only for verification.
- Login with MFA enabled returns `mfa_required: true` + a short-lived
  `temp_token` (type `mfa`) instead of real tokens; `/auth/mfa/verify`
  exchanges it after a valid code.

### 1.6 Known auth limitations — honest notes

- **No OAuth/social sign-in** (Google/Microsoft/Slack): NOT IMPLEMENTED —
  `api/v1/auth.py` contains register, login, MFA, refresh, logout,
  invite-accept, `/me` only.
- The WebSocket endpoint accepts the access token in the `?token=` query
  parameter (browsers cannot set headers). The app's own request log
  records method + path only (no query string), but a URL-borne token can
  still leak through proxies/browser history — inherent to this WS design.
- `X-Agent-Token` handling in `core/deps.py::_extract_bearer` returns an
  empty string for a matching agent token, which `get_current_user` then
  rejects as `"Missing bearer token."` — i.e. **agent tokens do not
  authenticate ordinary user endpoints**; agent auth is handled
  separately by `_desktop_org_from_request()` in `api/v1/agents.py`.
  (Observed in code; no test exercises this branch as a success path.)

## 2. Authorization (RBAC) — PASS

`core/permissions.py`:

- Hierarchy: **viewer < employee < manager < admin < owner**
  (`ROLE_HIERARCHY`), `role_rank()` for ordering checks.
- Permission catalogue of dotted strings (`crm.deal.manage`,
  `approval.decide`, `security.manage`, `trading.manage`, …) with
  wildcard support (`crm.*`, `*`) in `has_permission()`.
- Role sets are expanded once and cached:
  - `_VIEWER` — read-only (`task.view`, `crm.view`, `doc.view`,
    `report.view`, `trading.view`, `dropship.view`, `org.view`,
    `member.view`, `inventory.view`, `finance.view`, `hr.view`, `ai.chat`).
  - `_EMPLOYEE_PLUS` — adds own-work create/edit (`task.create/edit`,
    `crm.lead.manage`, own leave, `ai.chat`, `video.create`,
    `social.create`, `integration.view`, `billing.view`,
    `security.view` …).
  - `_MANAGER_PLUS` — adds `task.assign`, `project.manage`,
    `workflow.manage`, **`approval.decide`**, HR/finance/inventory/doc
    management, `ai.agents.manage`, `computer.use`, `billing.manage`,
    `integration.manage`, `video.upload`, `social.publish`,
    `security.manage`, `trading.manage`, `dropship.manage`,
    `member.invite/edit`, `report.manage`, `dept.manage`.
  - `admin`/`owner` — every permission except `org.delete`, which is
    **owner-only** (`_ADMIN_ONLY`).
- Enforcement: `require_permission("x")` dependency factory in
  `core/deps.py` raises `Forbidden` with the role and missing
  permission; `require_min_role("manager")` for rank-based checks.
  Unknown roles get an empty permission set (`_ROLE_CACHE` miss → False).
- The role comes from the **membership row in the DB**, resolved from the
  JWT's `org` claim — never from the request body
  (`core/deps.py::CurrentUser` docstring: "never taken from request body").

## 3. Operating modes (the frame for approvals) — PASS

`core/modes.py` — per-org mode stored in `Organization.settings`:

| Mode | Behaviour |
|---|---|
| `research` (blocked set) | Tools with risk `external`, `system`, `destructive`, `financial` are **blocked before the handler runs** (`BLOCKED_RISKS_IN_RESEARCH`, checked in the orchestrator tool loop). |
| `assisted` (**default**) | Every side-effect tool creates an **Approval** row in `pending`; nothing executes until a human decides. |
| `authorized` | Owner-set (password-confirmed per the module docstring); approvals are created already `approved`, auto-executed, and each one is audited as `approval.auto_approved`. Emergency stop and the live-trading gate stay active regardless. |

Direct human API calls are unaffected by the mode (documented in the
module docstring) — modes constrain the *agent*.

## 4. Approval gates (non-negotiable rules) — PASS, scope noted

Model: `Approval` (`models/work.py`) — `action`, `target`, `payload`,
`status` (`pending|approved|rejected|expired|cancelled`), `risk_level`,
`decided_by/at`, `expires_at` (**48 h** from creation), always scoped by
`organization_id`.

### 4.1 What must go through approval (verified call sites)

`request_approval()` (`modules/agents/orchestrator.py`) is the single
entry point. Verified users of it:

| Action | Trigger |
|---|---|
| `send_email` | agent tool `send_email`, and `POST /api/v1/outreach/send` ("Approval-gated email: nothing sends until a human approves") |
| `whatsapp_send` | agent WhatsApp tool (`docs/WHATSAPP.md`: "Message approval ke baghar kabhi nahi jaata") |
| `computer_control` | desktop/file actions (incl. `delete_file`, `organize_files` — both listed as "approval required" in `desktop-actions`) |
| `social_publish` | `modules/social` publish path |
| `mcp_tool` | any MCP tool call outside the allow-listed flow |
| `delete_document` | `api/v1/documents.py` delete route |
| `system_change`, `financial_transaction` | declared actions (`models/work.py` comment: `send_email | delete_file | financial_transaction | system_change | computer_control | external_message`) |

Risk taxonomy on tools: `safe | medium | external | destructive |
financial | system` — the first three risk classes are additionally
hard-blocked in `research` mode.

### 4.2 Decision rules

- Only holders of **`approval.decide`** (manager+) can call
  `POST /agents/approvals/{id}/decide` (`ApproveDep`). Non-privileged
  users see **only their own** requests in `GET /agents/approvals`.
- Expired approvals are marked `expired` and refuse execution; already
  decided ones return `Conflict`.
- Every decision writes an audit row `approval.approved` /
  `approval.rejected` with reason.
- Cancellation: requester or approver only.
- **Authorized mode** bypasses the human click by design and logs
  `approval.auto_approved` each time — this is an explicit owner action,
  not a default.
- **Per-message approval for messages leaving the system:** in the
  default `assisted` mode every outbound email/WhatsApp/social post
  creates a pending approval; a user-authored **trusted-contact rule**
  (`whatsapp_rules.json`, desktop flow only) is the documented exception.
  In `authorized` mode approvals auto-execute (audit-logged). There is no
  code path that sends an outbound message without either an approval
  row or an explicit trusted rule / owner-set mode.
- **Money movement:** `financial_transaction` approvals exist and the
  executor clears them only after a decision; live trading additionally
  requires `risk.live_trading_enabled` **and** `account.live_authorized`
  (`modules/trading/__init__.py`), independent of the approval system.
- **Destructive ops:** `delete_document` and `delete_file` are
  approval-gated; `org.delete` is owner-only.

### 4.3 Approval execution honesty — PASS

`api/v1/agents.py` executor `_execute_approved()` returns the **real**
outcome: `email_sent`, `stored_in_outbox (SMTP not configured — nothing
was sent)`, `whatsapp_sent (id=…)`, `whatsapp_not_configured (keys
missing — nothing was sent)`, `queued_for_desktop_agent`,
`social_not_configured`, `approved_gate_cleared`. Failures return
`send_failed: …` — never a fake success.

## 5. Emergency stop — PASS

- Model: `EmergencyStop` (`models/work.py`) — one row per org
  (`organization_id` primary key), `active`, `reason`, `activated_by`,
  `activated_at`. Pending approvals are deliberately **not** cancelled;
  the stop blocks *execution* only (comment in `api/v1/agents.py`).
- **Activation:**
  - `POST /api/v1/agents/emergency-stop` — authenticated human with the
    `security.manage` permission (manager+); audits
    `security.emergency_stop.activate/deactivate` and pushes a
    notification. (An employee attempting it is refused — covered by
    `tests/test_rbac.py`.)
  - `POST /api/v1/agents/emergency-stop/agent` — **desktop/voice client
    with an agent token, ACTIVATE ONLY**. The docstring is explicit: the
    hotkey "can lock the system but never unlock it"; deactivation
    requires an authenticated human on the dashboard.
- **Desktop hotkey:** `Ctrl+Alt+Shift+E` (also a tray-menu item) in
  `desktop/voice.py::install_hotkeys` → `post_emergency_stop()` → the
  agent endpoint; failures are logged honestly, never silently ignored.
- **Status:** `GET /api/v1/agents/emergency-stop` returns
  `active/reason/activated_at`; the dashboard Security page and
  `orgs` overview expose `emergency_stop` / `emergency_stop_active`.
- **What it blocks (verified call sites):** agent tool loop
  (`ToolContext.assert_not_stopped` → `EmergencyStopActive`), task-graph
  runs (remaining nodes cancelled with `"emergency stop"`), workflow
  scheduler (run skipped), dropship auto-refresh jobs, scheduled social
  publish, trading auto-close loop, browser-automation endpoints, desktop
  job dispatch (`desktop/agent.py`: "emergency stop active — not
  executing anything"), MCP tool execution, and voice commands
  (`tests/test_voice.py`).
- **Not blocked:** ordinary human CRUD through the API (by design — it is
  an *agent* kill switch).

## 6. Rate limiting — PARTIAL (Redis absent in this environment)

`core/ratelimit.py`:

- Redis-backed **atomic Lua sliding window** (ZREMRANGEBYSCORE / ZCARD /
  ZADD / PEXPIRE) under `jarvis:ratelimit:*`, with 0.25 s socket timeouts
  and a 30 s health-check interval.
- Two budgets: `limit_auth` (10/min) and `limit_api` (120/min), keyed
  `scope:ip:user`.
- **Without Redis (current machine — port 6379 closed):** logs once
  `Redis rate limiter unavailable; using per-process limits: <error>` and
  uses a thread-locked in-process sliding window. Dev remains usable;
  **production refuses to run unthrottled** — it raises HTTP 503
  `rate-limiter-unavailable` instead of silently downgrading.
- `drop_redis_client()` exists for sleep/resume recovery; `reset()` is a
  dev/test helper.

## 7. Audit logging — PASS

`core/audit.py::record_audit` writes an `AuditLog` row with
`organization_id`, `actor_user_id`, `actor_label`, `action` (dotted,
e.g. `member.role.change`, `approval.approved`,
`security.emergency_stop.activate`, `agent.desktop.pair`), `entity`,
`entity_id`, `detail` (JSON string), `ip`, `created_at` — and mirrors a
one-line summary to the app log:
`AUDIT org=… actor=… action=… entity=…`.

- **No secrets in log/audit payloads — verified:** grepped every
  `detail={` in `backend/app` for `token|password|secret|api_key` → the
  only matches are innocuous (`{"note": "pairing token issued"}`,
  `{"via": "agent_token", …}`). Grep of logger calls for the same
  keywords → no matches. `detail` is caller-supplied free text (no
  automatic redaction layer), so this is a property of current call sites,
  not a guarantee enforced by `record_audit` itself — stated honestly.
- Read path: `GET /api/v1/security/audit-logs` (org-scoped, filterable by
  action/actor/entity), `GET /api/v1/security/audit-actions` (catalog),
  and the agent's `audit_tail` tool (last ≤30 rows, org-scoped). The module docstring states rows are never updated or
  deleted by application code; grep found only `select()` usage, no
  `delete(AuditLog)`.

## 8. Secrets management — PASS

- **`.env` only** (`backend/.env`, git-ignored) with precedence: real env
  vars > `backend/.env` > project root `.env` (`core/config.py`
  docstring). `.env.example` documents names; `.env` is never committed
  (`docs/KEY_SETUP.md` rule: "keys SIRF backend/.env me jaati hain").
- Cloud keys are read from settings and sent only as request headers to
  the provider; they are never returned by an API endpoint (integrations
  expose `credentials_present: bool` only).
- **Credential vault:** Fernet encryption for stored integration
  credentials and MFA secrets. Key = `CREDENTIALS_KEY` if set, else a
  SHA-256 derivation of `SECRET_KEY` with an explicit
  `CREDENTIALS_KEY not set — deriving vault key from SECRET_KEY (dev only)`
  warning. Production startup **requires** a valid Fernet
  `CREDENTIALS_KEY`.
- **Test environment scrubs cloud keys** (`backend/tests/conftest.py`):
  `os.environ["GEMINI_API_KEY"] = ""`, plus `APP_ENV=test`,
  `DEFAULT_AI_PROVIDER=offline`, `COMPUTER_USE_ENABLED=false`, fixed test
  secrets, and rate limits raised to 1,000,000/min so unit tests test the
  limiter explicitly instead of tripping it.

## 9. Tenant isolation — PASS at app level; PostgreSQL RLS NOT IMPLEMENTED

- `core/database.py` docstring, verbatim: *"PostgreSQL RLS is not
  implemented yet; application queries enforce tenant scope."*
- Enforcement mechanism: every request resolves `org` from the **JWT**,
  then loads the membership row for `(user_id, organization_id,
  status='active')` — a token for org A cannot address org B, and the
  org id never comes from the client (`core/deps.py`).
- Queries are additionally filtered by `organization_id` at the SQL level
  (verified examples: approvals, integrations, audit logs, MCP servers,
  social posts, emergency stop, desktop jobs).
- WebSocket broadcasts are keyed by org (`core/ws.py`) — cross-org
  pushes cannot occur by construction.
- **Residual risk (honest):** a single missing
  `.where(...organization_id == ctx.org_id)` in a new endpoint would leak
  across tenants; there is no database-level backstop. RLS remains a
  planned control.

## 10. Desktop pairing tokens — PASS

Mechanism (`api/v1/agents.py`):

1. **Issue** — `POST /api/v1/agents/desktop-token`, requires permission
   `computer.use` **and** `COMPUTER_USE_ENABLED=true` (409
   `computer-use-disabled` otherwise; this flag *is* set in the current
   `.env`). Creates a signed JWT `type=desktop`, `sub=desktop-agent`,
   `org=<caller's org>`, **30-day TTL**, audits
   `agent.desktop_token.issue`, returns the token with
   `usage: "Store as DESKTOP_AGENT_TOKEN in the desktop agent config."`
2. **Pair** — `POST /api/v1/agents/desktop/pair` called by the agent with
   `X-Agent-Token`. `_desktop_org_from_request()` accepts either the
   signed desktop JWT (org claim required) or the deployment-wide
   `DESKTOP_AGENT_TOKEN` **plus** an `X-Org-Id` header; anything else →
   `Unauthorized`. Verifies the org exists, audits `agent.desktop.pair`,
   returns `poll_seconds: 5`.
3. **Work** — `GET /agents/desktop-jobs` returns only **approved**
   `computer_control` approvals for that org; results are posted to
   `/agents/desktop-jobs/{id}/result` and audited
   (`agent.desktop.executed` / `agent.desktop.failed`).
4. **Capability list** — `GET /agents/desktop-actions` is an honest
   capability document; every action is flagged
   `requires_approval: true`.
5. The agent also honours the server's emergency stop before executing
   anything (`desktop/agent.py`).

## 11. Transport & browser hardening — PASS

Applied to every response by `main.py::request_guard`: `X-Request-ID`,
`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
`Referrer-Policy: strict-origin-when-cross-origin`,
`Permissions-Policy: camera=(), microphone=(), geolocation=()`, plus
`Strict-Transport-Security` in production. CORS allows only
`APP_BASE_URL` (+ `localhost:3000` / `127.0.0.1:3000` outside
production) with credentials enabled; `TrustedHostMiddleware` is enabled
in production only.

## 12. Prompt-injection guard — PASS (heuristic)

`modules/security/injection_guard.py`: conservative regexes classify
untrusted input (chat, documents, web pages, pasted text) as high-risk
(blocked) or medium-risk (wrapped in `<untrusted_data>` delimiters with an
instruction-override warning). High-risk patterns include
`ignore_previous_instructions`, `reveal_system_prompt`, `developer_mode`,
`exfiltrate_secrets`, `bypass_safety`, **`ignore_approval`**,
`act_as_admin`. Used by the orchestrator on fetched webpages, CRM/job
content, and MCP results.

## 13. Not implemented / open gaps

| Item | Status |
|---|---|
| PostgreSQL row-level security | NOT IMPLEMENTED (app-level scoping only) |
| OAuth social sign-in | NOT IMPLEMENTED |
| Automatic secret redaction inside `record_audit(detail=…)` | NOT IMPLEMENTED — relies on call-site discipline (currently clean) |
| Redis-backed rate limiting on this machine | BLOCKED (port 6379 closed → per-process fallback; production would refuse to start without it) |
| Email/WhatsApp/social outbound integrations | BLOCKED on keys — see `docs/INTEGRATIONS.md` |
| Refresh-token rotation/reuse detection | NOT IMPLEMENTED — `/auth/refresh` issues a new pair for the same `sid` ("Rotation: same sid, new tokens") but never compares `refresh_jti`; an old refresh token stays usable until the session is revoked or expires |
| CSRF tokens | NOT APPLICABLE/NOT IMPLEMENTED — API is Bearer-token based (no cookie auth), CORS-restricted |

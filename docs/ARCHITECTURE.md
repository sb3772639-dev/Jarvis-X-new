# JARVIS X ENTERPRISE — System Architecture

**Version:** 0.1.0 (local development baseline)
**Status:** Phase 1 complete → implementation in progress

---

## 1. Design Principles

1. **Multi-tenant isolation by design** — business rows carry `organization_id`; API/service queries scope by the authenticated tenant. PostgreSQL Row-Level Security is **not implemented yet**.
2. **Local-first AI** — Ollama is the default inference engine. Cloud providers (OpenAI-compatible, Anthropic, etc.) are optional adapters behind one `AIProvider` interface. No paid key required for core features.
3. **Human-in-the-loop safety** — destructive/external actions (email send, file delete, payment, settings change, computer control) pass through an **Approval Gate** with explicit user consent, audit trail, and emergency stop.
4. **Modular monolith → services** — one FastAPI process with hard module boundaries (`app/modules/*`), so it runs on an 8 GB laptop but can be split into services later.
5. **No fake features** — integrations that need credentials report `not_configured`; payments never simulate success.

---

## 2. High-Level Topology

```
┌─────────────────────────────────────────────────────────────────────┐
│                          CLIENTS                                     │
│  Marketing site (Next.js public)   Dashboard (Next.js app)           │
│  Windows Desktop Agent (Python)    REST API consumers / MCP clients  │
└──────────────┬───────────────────────────┬───────────────────────────┘
               │ HTTPS / WSS               │ HTTPS (local agent token)
┌──────────────▼───────────────────────────▼───────────────────────────┐
│                     API GATEWAY (FastAPI)                            │
│  rate-limit · auth (JWT + MFA) · tenant scope · audit middleware     │
├──────────────────────────────────────────────────────────────────────┤
│  MODULES (modular monolith)                                          │
│  ├── identity/     users, orgs, RBAC, MFA, sessions                  │
│  ├── ai/           provider abstraction, chat, memory, voice         │
│  ├── agents/       Jarvis Brain + 10 specialist agents, orchestrator │
│  ├── work/         tasks, projects, workflows, approvals             │
│  ├── crm/          leads, customers, pipeline, deals                 │
│  ├── hr/           employees, attendance, leave, recruitment         │
│  ├── finance/      invoices, quotations, reports                     │
│  ├── inventory/    products, stock                                  │
│  ├── docs/         document storage, analysis, meeting summaries     │
│  ├── billing/      plans, subscriptions, usage, licenses             │
│  ├── integrations/ OAuth connectors, webhooks, MCP server            │
│  └── security/     audit log, threat scan, prompt-injection guard    │
├──────────────────────────────────────────────────────────────────────┤
│  BACKGROUND: in-process schedule/event workflow runner               │
├──────────────────────────────────────────────────────────────────────┤
│  DATA:  PostgreSQL (planned, not verified) | SQLite (local dev)       │
│         Redis (shared rate limiting; local fallback in dev)           │
│         Encrypted credential store (Fernet, key from env)            │
│         Object storage: local disk (S3-compatible backend pending)   │
└──────────────────────────────────────────────────────────────────────┘
```

---

## 3. Stack (versions chosen for compatibility on this machine)

| Layer | Choice | Version / notes |
|---|---|---|
| Frontend | Next.js (App Router) + TypeScript + Tailwind CSS | Node 26 LTS installed; ESLint + Vitest |
| Backend | Python FastAPI + Uvicorn | Python 3.12.9 |
| ORM | SQLAlchemy 2.x (async) | works with SQLite dev + PostgreSQL prod |
| Migrations | Alembic | |
| Auth | JWT (access+refresh) + TOTP MFA (pyotp) + httpOnly cookies | |
| Validation | Pydantic v2 | |
| DB (dev) | SQLite (WAL) | zero-config, file-based |
| DB (prod) | PostgreSQL 16+ | Alembic baseline exists; PostgreSQL/RLS not verified |
| Jobs | In-process asyncio scheduler + durable DB job queue | Schedule + four event triggers; queue rows survive restart, retry/backoff, dead-letter, idempotency (single process — no distributed workers) |
| AI | Ollama (local) + OpenAI-compatible cloud adapters | |
| Voice | Web Speech API (browser STT/TTS) + optional local Whisper | |
| Desktop agent | Python Windows CLI (approval + local-policy gated) | |
| Tests | pytest (backend) + Vitest (frontend) | |
| Packaging | Docker Compose (server deploy), zip distribution (desktop) | |

---

## 4. Multi-Tenancy Model

```
User ──< membership >── Organization (tenant)
                          │
                          ├── department_id on employees
                          ├── organization_id on EVERY business table
                          └── plan_id → subscription → usage limits
```

- **Membership roles:** `owner` > `admin` > `manager` > `employee` > `viewer`
- **Permission checks:** decorator `require_permission("crm.deal.edit")` resolves role → permission matrix (`app/modules/identity/permissions.py`).
- **Isolation enforcement:** repositories take `org_id` as first argument; API layer derives it from the JWT — never from request body. Cross-tenant access returns 404 (not 403) to avoid existence leaks.
- **Database query isolation:** application queries apply tenant filters. Database-enforced PostgreSQL RLS policies are not present yet; do not treat the architecture as production-hardened until they are implemented and verified.

---

## 5. AI Architecture

```
User (text/voice, en/ur/roman-urdu)
        │
        ▼
┌─────────────────── Jarvis Brain (orchestrator) ───────────────────┐
│  1. language detect → route (English / اردو / Roman Urdu)          │
│  2. intent classification → choose specialist agent                │
│  3. task planner → step list (goal decomposition)                  │
│  4. approval gate check (does a step need human consent?)          │
│  5. tool calling loop (bounded, with error recovery + retries)     │
│  6. verifier step → confirm outcome, produce report                │
│  7. memory write (preferences, task facts)                          │
└────────────────────────────────────────────────────────────────────┘
        │ delegates (context passed = authorized subset only)
        ▼
Research · Coding · Business · Finance · HR · Marketing ·
Support · Document · Computer-Control · Security-Monitoring
```

- **Provider interface:** `AIProvider.complete(messages, tools) -> str`. Implementations: `OllamaProvider` (default, `http://localhost:11434`), `OpenAICompatProvider` (cloud, optional), `EchoFallbackProvider` (deterministic offline replies so the platform remains usable without any model — clearly labeled).
- **Hardware detection:** `scripts/detect_hardware.py` reports RAM/GPU and recommends Ollama model size (≤1 GB RAM per B of model + overhead).
- **Memory:** `memory_entries` table (org-scoped): preferences, facts, task summaries; injected into prompts with token budgeting.
- **Prompt-injection defense:** untrusted content (web pages, documents, emails) is wrapped in `<untrusted_data>` delimiters, stripped of instruction-like patterns, and the Security agent scores requests before tool execution (`app/modules/security/injection_guard.py`).

---

## 6. Safety & Approval Gates

| Action class | Examples | Requirement |
|---|---|---|
| `external_communication` | send email/Slack, publish post | explicit approval per send |
| `destructive` | delete file/record, purge data | approval + soft-delete |
| `financial` | issue invoice, payment ops | approval (owner/admin) |
| `system_change` | settings, permissions | approval + audit |
| `computer_control` | open app, type/click | desktop agent permission prompt |

- Approvals live in `approvals` table with TTL; agent pauses until approved/denied/expired.
- **Emergency stop:** global flag `security.emergency_stop` (org-scoped) instantly blocks all agent tool execution; toggled from Security Center.

---

## 7. Billing & Licensing

- **Plans:** Free / Starter / Pro / Business / Enterprise with limits (seats, AI tokens, workflows, storage).
- **Providers:** Stripe (international) adapter; JazzCash & Easypaisa adapters behind `PaymentProvider` interface — **activated only with official merchant credentials**; otherwise endpoint returns `not_configured` (never fake success).
- **Webhook verification:** Stripe signature check (HMAC) before any state change; idempotency keys on every webhook.
- **Licensing:** signed license records (`license_key`, signature over payload with `LICENSE_SECRET`), offline-verifiable for desktop/on-prem deployments.

---

## 8. API Conventions

- Base path `/api/v1` (versioning built in).
- Auth: `Authorization: Bearer <access_jwt>` (15 min) + refresh cookie (httpOnly, rotating).
- Errors: RFC 7807 problem+json `{type,title,status,detail}`.
- Rate limiting: sliding window per IP+user (Redis in prod, in-mem dev).
- WebSocket `/ws` for AI streaming + live task board.

---

## 9. Security Controls Checklist

- [x] Argon2/bcrypt password hashing (bcrypt via passlib)
- [x] JWT rotation + revocation list (session table)
- [x] TOTP MFA
- [x] RBAC permission matrix
- [x] Tenant isolation (org scope + 404 on cross-tenant)
- [x] Encrypted credential vault (Fernet, `CREDENTIALS_KEY`)
- [x] Audit log middleware (who/what/when/ip)
- [x] Rate limiting
- [x] Prompt-injection guard
- [x] Approval gates + emergency stop
- [x] CSP + security headers (frontend middleware)
- [x] `.env` git-ignored; `.env.example` committed
- [ ] Penetration test (Phase 12)
- [x] Load test — basic Locust baseline PASS (2026-12-25, `infra/loadtest/README.md`); scalability claim still needs multi-machine capacity run

---

## 10. Repository Layout

```
/
├── README.md · ARCHITECTURE.md (this file) · .env.example · .gitignore
├── docs/                    phase reports, user/admin/API docs, legal templates
├── backend/
│   ├── app/
│   │   ├── main.py          FastAPI app factory
│   │   ├── core/            config, db, security, rate-limit, audit
│   │   ├── modules/         identity, ai, agents, work, crm, hr, finance,
│   │   │                    inventory, docs, billing, integrations, security
│   │   ├── api/v1/          routers
│   │   └── jobs/            background workers
│   ├── alembic/             migrations
│   └── tests/               pytest suites
├── frontend/                Next.js marketing + dashboard
├── desktop/                 Windows local agent (computer control)
├── infra/                   Dockerfiles + Docker Compose (not yet verified)
└── scripts/                 setup, hardware detection, backups
```

---

## 11. Scaling Roadmap (basic load baseline done 2026-12-25 — capacity not yet proven)

1. Stateless API → horizontal replicas behind LB (sticky WS via Redis pub/sub).
2. Postgres connection pooling (PgBouncer) + read replicas.
3. Redis for jobs/cache/rate-limit; ARQ workers scale independently.
4. Object storage → S3; CDN for assets.
5. Metrics: Prometheus + Grafana; logs: structured JSON → Loki/ELK.
6. Backups: nightly pg_dump + WAL archiving; documented restore drills.

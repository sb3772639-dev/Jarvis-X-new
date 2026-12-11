# JARVIS X ENTERPRISE

**The AI Operating Platform for Modern Companies.**
One platform that becomes the intelligent digital assistant and operations partner of an entire company — AI agents, business automation, CRM, HR, finance, workflow orchestration, and authorized computer control, in English, Urdu, and Roman Urdu.

> **Status:** Working local development baseline — backend (62 tests passing), frontend (20 routes, production build green), desktop agent (self-test passing).
> See [`docs/PHASE1_INSPECTION.md`](docs/PHASE1_INSPECTION.md), [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md),
> [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md) (Roman Urdu) and **[`docs/KNOWN_GAPS.md`](docs/KNOWN_GAPS.md) (what is NOT finished yet)**.

---

## What this is

A commercial-grade, multi-tenant SaaS platform:

- **Jarvis Brain + 10 specialist AI agents** — research, coding, business, finance, HR, marketing, support, documents, computer control, security monitoring — orchestrated with planning, tool-calling, memory, error recovery, and human approval gates.
- **Enterprise modules** — HR, recruitment, attendance, CRM, sales pipeline, projects, tasks, inventory, invoices, reporting, document management, meeting summaries, analytics.
- **Company administration** — departments, roles & permissions, workflows, dashboards, audit logs, multi-company isolation.
- **SaaS commercial layer** — plans (Free → Enterprise), trials, usage limits, billing, licenses, support tickets, docs portal.
- **Security** — RBAC, MFA, encrypted credential vault, rate limiting, prompt-injection defense, approval gates for emails/deletes/payments, emergency stop.
- **Local-first AI** — Ollama by default (no paid API needed); optional cloud providers; voice; multilingual.

---

## Quick start (local development)

Requirements: **Python 3.12+**, **Node 20+**, no admin rights needed.

```powershell
# 1) Backend
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy ..\.env.example .env      # then edit values (see docs)
uvicorn app.main:app --reload --port 8000

# 2) Frontend (new terminal)
cd frontend
npm install
npm run dev                    # http://localhost:3000
```

Run tests:

```powershell
cd backend && pytest           # backend suite (124 tests)
cd desktop && python agent.py --self-test
```

---

## Jarvis mode — laptop kholo, sab pehle se ON

```powershell
# Ek dafa setup (Startup + Desktop shortcut banata hai)
powershell -ExecutionPolicy Bypass -File infra\install_startup.ps1
```

Uske baar har Windows login par **khud start** hota hai: Ollama + backend +
frontend + **awaz mein greeting** ("Assalam o Alaikum Sir! Jarvis online…") +
**"Hey Jarvis" voice listener** + dashboard browser mein khula. Briefing card
par aaj ke tasks/leads/approvals. Poora guide: [`docs/AUTO_START.md`](docs/AUTO_START.md).

```powershell
# Manual one-click start (ya Desktop shortcut "Jarvis X")
powershell -ExecutionPolicy Bypass -File infra\start_jarvis.ps1
```

Production build:

```powershell
cd frontend && npm run build && npm run start
```

**Backend production database:** configure PostgreSQL and Redis, then run
`alembic upgrade head` from `backend/` before starting the API in
`APP_ENV=production`. Production startup checks the applied Alembic revision;
it will not silently create or alter tables. PostgreSQL migration/RLS
deployment still needs verification; see [`docs/KNOWN_GAPS.md`](docs/KNOWN_GAPS.md).

Optional AI (free, local): install [Ollama](https://ollama.com), then `ollama pull llama3.2:3b` (best for 8 GB RAM, no GPU).
Without Ollama the platform still works using the deterministic offline fallback provider (clearly labeled `OFFLINE MODE`).

Docker (once Docker is installed — **these files are currently untested**, see [`docs/KNOWN_GAPS.md`](docs/KNOWN_GAPS.md)):

```powershell
docker compose -f infra/docker-compose.yml up --build
```

CI: `.github/workflows/ci.yml` runs backend tests, frontend build and the desktop agent self-test on every push.

---

## Repository layout

| Path | Purpose |
|---|---|
| `backend/` | FastAPI modular monolith — API, AI, agents, business modules (62 tests) |
| `frontend/` | Next.js marketing site + company dashboard (20 routes) |
| `desktop/` | Windows local agent (permission-gated computer control) |
| `infra/` | Dockerfiles + Docker Compose for backend & frontend |
| `.github/workflows/` | CI (pytest, frontend build, agent self-test) |
| `docs/` | Architecture, phase reports, **user guide (Roman Urdu)**, **known gaps** |
| `scripts/` | Setup, hardware detection, backups |
| `_backup/original_files/` | Pre-existing user files (preserved, untouched) |

---

## Documentation map

| Doc | What it tells you |
|---|---|
| [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md) | **Aapko kya karna hai** — har step simple Roman Urdu mein |
| [`docs/KNOWN_GAPS.md`](docs/KNOWN_GAPS.md) | **Kya abhi poora nahi hai** — imandari se list kiya gaya |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | System design, modules, data flow |
| [`docs/PHASE1_INSPECTION.md`](docs/PHASE1_INSPECTION.md) | Machine inspection + backup record |
| [`.env.example`](.env.example) | Saari environment variables |

---

## Safety & compliance notes

- **No simulated payments.** Payment endpoints return `not_configured` until real merchant credentials (Stripe / JazzCash / Easypaisa) are supplied and verified via webhooks.
- **No fake integrations.** OAuth connectors run real flows and stay inactive until you add console credentials.
- **Human approval required** for sending external messages, deleting data, financial actions, settings changes, and computer control.
- Third-party license audit required before commercial release (`docs/` — tracked in Phase 13).

---

## License

Proprietary — all rights reserved by the project owner. Third-party dependencies retain their own licenses (MIT/Apache-2.0/BSD unless noted).

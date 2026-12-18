# JARVIS X Department Feature Inventory

Status is based on source/docs review, not a claim that each live workflow passed. `P` = present in repo, `p` = partial or credential/device dependent, `—` = no department-specific component identified, `U` = not verified. Frontend/back-end/API coverage is inferred from dashboard routes, API routers, and module directories; a source file is not proof of end-to-end completion.

| Department / existing feature | Frontend | Backend | DB | API | Agent | Integration | UI/UX | Tests | Known gap / next action |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Dashboard / overview | P | P | P | P | p | p | P | U | Verify cards against tenant data and empty/error states |
| AI chat / providers | P | P | — | P | P | p | P | P | Gemini/Ollama paths; provider credentials and live latency vary |
| Voice / wake / STT / TTS | P | P | — | P | P | p | p | P | Roman Urdu STT limits; physical device/speaker E2E pending; measure latency |
| Tasks / projects | P | P | P | P | P | — | P | U | Durable queue, retries, dependencies/cancel and live status coverage |
| Agents / orchestrator | P | P | P | P | P | p | P | P | Real multi-agent dependency graph, concurrency/resource limits and review |
| Approvals / emergency stop | P | P | P | P | P | — | P | P | Verify all departments/actions and cancellation semantics |
| Desktop / Windows control | P | P | — | P | P | p | P | P | Live pairing/action verification; approval-mediated window control |
| Browser automation | P | P | P | P | P | p | P | P | Current documented support is constrained/read-only; richer actions need review |
| YouTube / video automation | P | P | P | P | P | p | P | P | Playback vs upload are separate; OAuth needed for upload; durable jobs pending |
| WhatsApp messaging | P | P | P | P | P | p | P | P | Cloud API credentials and live approved delivery/status test |
| CRM / client finder / outreach | P | P | P | P | P | p | P | P | Places/Hunter/SMTP credentials; follow-up currently reminder-oriented |
| Trading | P | P | P | P | P | p | P | P | Paper path documented; broker/live connection and market data require config |
| Dropshipping / Shopify | P | P | P | P | P | p | P | P | Research data is partly demo-labeled; Shopify/supplier live keys and workflows |
| Inventory | P | P | P | P | p | p | P | U | Verify stock/order synchronization against connected store |
| Finance / invoices / quotations | P | P | P | P | p | p | P | U | Validate accounting flows with actual records/providers |
| HR / payroll | P | P | P | P | p | — | P | U | Payroll calculations/exports and permissions require full domain validation |
| Documents / letters | P | P | P | P | p | p | P | U | Verify import, templates, generated files and export paths |
| Jobs / job applications | P | P | P | P | P | p | P | U | External job-source/API limits; auto-apply remains constrained |
| Social media | P | P | P | P | P | p | P | P | Live publish requires Meta/X/LinkedIn credentials; media hosting limits |
| Marketing | P | P | P | P | P | p | P | U | Campaign analytics and spend require connected providers/approval |
| Integrations / OAuth / MCP | P | P | P | P | P | p | P | P | OAuth/providers and stdio/OAuth MCP features incomplete |
| Billing / payments | P | P | P | P | — | p | P | P | Stripe/JazzCash/Easypaisa credentials absent; do not claim real payment |
| Notifications | P | P | P | P | p | p | P | P | Email/push delivery requires provider config |
| Workflows / scheduler | P | P | P | P | P | — | P | P | In-process event tasks can be lost; durable queue/retry/idempotency pending |
| Memory / logs / monitors / health | P | P | P | P | P | p | P | P | Verify tenant scope, retention, alerts, and real task event updates |
| Security / organizations / auth | P | P | P | P | — | p | P | P | Production secrets, PostgreSQL/RLS, deployment and fresh-login E2E |

## Cross-cutting status from repository documentation

- Routes present: 33 dashboard pages, 25 API route modules, and 15 backend module directories.
- Documented implemented areas include streaming/chat, notifications, monitoring, paper trading, dropshipping workflows, social drafts/approval, task/workflow records, and constrained browser/desktop tools.
- Documented partial or externally blocked areas include durable task queue/retries, full multilingual UI/RTL, live payment/email/social/trading/store integrations, some OAuth/MCP features, live desktop pairing verification, PostgreSQL deployment, Docker/CI deployment checks, and hardware-dependent voice E2E.
- No aggregate department percentages are asserted: the repository does not yet provide a common machine-readable acceptance/evidence ledger, and several live credentials/hardware checks are unavailable.

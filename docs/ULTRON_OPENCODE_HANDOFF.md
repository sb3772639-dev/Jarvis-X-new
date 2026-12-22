# JARVIS + ULTRON OpenCode Handoff

## User goal

Continue the existing JARVIS repository in place. Selectively bring over useful ULTRON capabilities while keeping ULTRON as a separate product. Do not replace working JARVIS auth, tenant data, APIs, approvals, voice/TTS, or desktop agent with ULTRON's standalone equivalents.

## Project locations

- JARVIS: `C:\Users\ADMIN\Documents\Default Project`
- Separate ULTRON source project: `C:\Users\ADMIN\Documents\file_managing_folder\ULTRON`
- JARVIS department inventory: `docs/FEATURE_INVENTORY.md`
- JARVIS known gaps: `docs/KNOWN_GAPS.md`

The ULTRON folder is a source copy of `ultron.zip` excluding `.aistudio` generated media/logs. It has not been installed, run, or declared production-ready.

## Archive review findings

ULTRON is a standalone Vite/React app with its own Express server, stores, passcode authentication, API routes, trading database/orchestrator, ZENVORA database/orchestrator, workflow engine, and Smart Home screen. Its UI calls its own `/api/*` endpoints. Copying the whole app into JARVIS would create a second auth boundary and sources of truth.

Potentially reusable work:

1. **Trading quant and orchestration** (`ULTRON/src/lib/tradingQuant.ts`, `server/tradingOrchestrator.ts`): compare indicators, structure analysis, data validation and paper-analysis steps with JARVIS `backend/app/modules/trading` before porting. Preserve JARVIS risk caps, tenant records, and per-trade approval. Never use ULTRON sample state as market truth.
2. **Workflow graph engine** (`ULTRON/src/lib/workflowEngine.ts`): compare graph validation, safe conditions, idempotency keys and checkpoint behavior with JARVIS `backend/app/api/v1/tasks.py` and `backend/app/core/scheduler.py`. Port only missing tested logic; keep durable state in JARVIS DB and honor its emergency stop.
3. **ZENVORA / dropshipping** (`ULTRON/server/zenvora*`, `ULTRON/src/lib/zenvora*`): compare calculations and agent responsibilities with JARVIS `backend/app/modules/dropship` and `backend/app/api/v1/dropship.py`. Preserve estimate labels. Do not call an AI-generated research candidate a verified supplier/product. Supplier purchases, ads, refunds and payments remain approval-gated.
4. **Smart Home** (`ULTRON/src/components/SmartHomeSecurityView.tsx`): JARVIS has no equivalent complete department identified. Implement as a JARVIS integration, not as a second Express route set. External connection requires `HOME_ASSISTANT_URL` and `HOME_ASSISTANT_TOKEN`; no device command can be live-verified until supplied/configured. Use least-privilege Home Assistant account/token and approval for locks, alarms, or other consequential actions.
5. **Resource charts**: use only real JARVIS health/task telemetry. Do not transplant generated samples or simulated agent activity.

## Safe implementation sequence

1. Keep a clean diff and inspect the target JARVIS module before every port.
2. Build a feature-by-feature mapping with evidence and tests; avoid duplicate APIs or schemas.
3. Port one narrow capability at a time, with focused tests, then run the existing regression suite for that department.
4. Keep live integrations `BLOCKED` until credentials and a real test account/device exist. Never add credentials to either repo, logs, fixtures, or commits.
5. Work on ULTRON independently in its own folder. Before installing dependencies or running its server, review package scripts, dependencies, auth, database persistence, and external actions. Replace placeholder/simulated state with explicit `NOT_CONFIGURED`/`BLOCKED` results.
6. Do not claim either project is 100% complete without live workflow evidence. Preserve JARVIS's existing voice engine and fallback.

## Current boundary

The copy itself is not an integration. Immediate next work is the comparison in items 1–4 and implementation of the highest-value missing capability, with tests. `GEMINI_API_KEY` in ULTRON is separate from JARVIS configuration. YouTube playback does not need an upload OAuth key; YouTube upload does. Home Assistant setup is documented at `https://www.home-assistant.io/docs/authentication/`.

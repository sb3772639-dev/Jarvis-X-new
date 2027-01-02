# JARVIS X — ULTIMATE MASTER PROMPT: AUDIT + PLAN (2026-12-21)

> Ye document **Ultimate Master Prompt (31 sections)** ka current codebase
> ke against **honest audit** aur **phased implementation plan** hai.
> Status vocabulary: **PASS / FAIL / BLOCKED / PARTIAL / NOT IMPLEMENTED**.
> Har PASS ke paas evidence (test count, live run, build output).

---

## 0. Baseline proofs (2026-12-21, is machine par)

| Check | Evidence | Result |
|---|---|---|
| Backend full suite | `pytest -q` → **407 passed** (773s) | PASS |
| Frontend build | `npm run build` → EXIT 0, 34 routes | PASS |
| WhatsApp flow | `test_whatsapp_flow.py` → **20 passed** | PASS |
| WhatsApp live send | owner 923181026110, window+Enter verified, sent_log | PASS |
| WhatsApp Web import | 57 named → 99 contacts, `--import-waweb` | PASS |
| Cold WhatsApp open | `local_command("mera whatsapp kholo")` → WhatsApp.Root.exe relaunch | PASS |
| Git | `235c357` pushed, no force-push, backup branch exists | PASS |

---

## 1. Section-by-section audit (31 sections)

| # | Prompt section | Status | Evidence / gap |
|---|---|---|---|
| 1 | Existing project preserved | **PASS** | 407 tests green; TTS/23 actions/hotkeys/tray intact; checkpoints `backup/pre-part1-5283dfc` |
| 2 | Hardware-aware design (8GB, zero budget) | **PARTIAL** | Lazy Ollama (`qwen2.5:3b`), in-process scheduler, no model-storm. **Gap:** CPU/RAM memory monitoring = health page only, no idle-worker shutdown policy beyond scheduler |
| 3 | No-fake + status vocabulary | **PASS** | Prior spec audit: STUB/FAKE = 0; `not_configured` honesty pattern everywhere; statuses used in inventory |
| 4 | Autonomous phases | **PASS** | Ye plan; ab se har phase auto (sirf credential/approval par rukna) |
| 5 | docs/FEATURE_INVENTORY.md | **PASS** | Exists, updated this session (WhatsApp rows) |
| 6 | Complete voice AI | **PARTIAL** | Wake+STT cascade+vosk fallback+TTS v2+ack+latency logs+hotkeys+tray+adaptive endpoint = built/tested. **Gaps:** voice **settings UI panel** (mic select/meter/waveform/provider status), hold-to-talk, wake-word configurable, offline Roman Urdu STT |
| 7 | Windows desktop control | **PARTIAL** | 23 actions PASS (open/close/focus/type/read/file ops/window mgmt). **Gap:** GUI automation (pyautogui/UIAutomation/OCR), mouse actions |
| 8 | YouTube + browser | **PASS** | YouTube open/search/play/control live PASS (2026-12-19); Playwright read-only browser LIVE (by design — spec §15 limit) |
| 9 | WhatsApp workflows | **PARTIAL** | Desktop flow: contact lookup (99 contacts incl. import), ambiguous-name ask, readback, approval, deep-link send, verify, dedupe, pending retry, trusted rules = **live PASS**. **BLOCKED:** Cloud API (Meta keys), media/groups/inbound |
| 10 | Chief orchestrator | **PARTIAL** | Orchestrator + instant ack + background dispatch (mic never blocks) + task records (tasks table). **Gaps:** dependency graph execution, parallel independent subtasks, pause/resume |
| 11 | Multi-agent system | **PARTIAL** | Jarvis Brain + specialist agents, RBAC, audit, on-demand activation. **Gaps:** formal input/output schemas per agent, structured inter-agent messages, conflict detection, quality-review step |
| 12 | Approval center + emergency stop | **PASS** | Approvals page + per-action approvals + TTL + e-stop (hotkey activate-only, dashboard unlock) + audit history |
| 13 | Backend/DB/API completion | **PARTIAL** | 25 routers, RBAC, audit, WS, ratelimit, alembic baseline + **durable job queue (DB rows, backoff, dead-letter, stale-lock recovery, `GET /work/job-queue`, 13 tests)**. **Gaps:** PostgreSQL apply/RLS unverified, WS events only for notifications |
| 14 | Memory & personal context | **PASS** | Memory page (inspect/correct/delete, per-user), chat persistence, no secrets in memory |
| 15 | Health + self-recovery | **PARTIAL** | Health page (15s probes, hardware), mic self-heal, AI provider chain fallback, **resume detector (wall-clock gap → DB pool + Redis reset), listener WinError-64 retry, process watchdog (backend+listener, cooldown, boot script §8)** — tests `test_self_recovery.py` 15/15. **Gap:** task-recovery-on-restart |
| 16 | Trading (IBKR paper first) | **PARTIAL** | Paper complete: 8 tables, 16 endpoints, risk caps (D2), backtest, journal, 32 tests. **BLOCKED:** live broker adapter (needs broker choice + keys). No fabricated data |
| 17 | Dropshipping ZENVORA | **PARTIAL** | 24 routes, margin calc computed, CSV import, scheduler automation, 48 tests. **BLOCKED/BY DESIGN:** Shopify keys, research = demo-labeled |
| 18 | ZENVORA BI (competitor/profit/recovery/global/CEO) | **PARTIAL** | Profit calc + sales analytics real. **Gaps:** competitor intel, auto-recovery, global expansion, CEO daily brief |
| 19 | Sales/commission/settlements | **PARTIAL** | Finance module (invoices/outstanding/collected real). **BLOCKED:** provider settlement data needs payment creds |
| 20 | CRM + client acquisition | **PARTIAL** | CRM full + Client Finder flow tested + job drafts. **BLOCKED:** Places/Hunter/SMTP keys. No fake leads |
| 21 | Software dev department | **PARTIAL** | Tests/build/git/docs run by agent; computer page + jobs page. **Gaps:** in-product repo inspect/edit UI, code-review workflow |
| 22 | Productivity & ops | **PARTIAL** | Tasks/projects/workflows/documents/HR/inventory real. **Gaps:** calendar UI, meeting summaries, invoice mgmt UI depth |
| 23 | Integration & API management center | **PASS** | Integrations page + MCP + KEY_SETUP.md (exact dashboards/env names) + connection tests |
| 24 | **Premium futuristic JARVIS UI/UX** | **PARTIAL** | **Phase B done:** `JarvisCore` holographic core (state-driven: idle/listening/executing/approval/error/offline from REAL data) on login + Command Center hero, status chips, cinematic CSS (reduced-motion safe), hydration fix. **Gaps:** live waveform, department-specific cinematic screens, back/ops visual depth |
| 25 | 24/7 background assistant | **PARTIAL** | Startup scripts, tray, scheduler, health checks. Honest: laptop off = off (documented) |
| 26 | Security/permissions/privacy | **PASS** | JWT+MFA, RBAC, audit, injection guard, rate limit, encrypted creds, approval expiry, e-stop |
| 27 | Error handling & recovery | **PARTIAL** | Structured errors + honest messages everywhere. Queue recovery now real (retry+backoff, dead-letter visible, stale-lock reclaim). **Gaps:** partial-execution reporting granularity |
| 28 | Testing & E2E | **PASS** | **544 backend tests** (45 files) + **58 frontend vitest tests** (9 files) + **Playwright E2E 3/3** (guard / UI register / login→nav incl. YouTube+WhatsApp; `npm run test:e2e`, separate from `npm test`) (2027-01-02) + build PASS + **CI all 3 jobs green (run 52)** + live voice/WhatsApp/graph/OCR/invite/memory-recall/MCP-stdio runs + **Locust load baseline PASS** (2026-12-25) |
| 29 | Final documentation (10 docs) | **PASS** | All 8 named docs delivered (FINAL_REPORT, VOICE_SYSTEM, AGENT_SYSTEM, INTEGRATIONS, SECURITY, SETUP_GUIDE, TROUBLESHOOTING, TESTING) + FEATURE_INVENTORY, ARCHITECTURE, KEY_SETUP, USER_GUIDE, KNOWN_GAPS + dept docs — 24 total (2026-12-23) |
| 30 | Definition of complete | **PASS** | Ye hi bar hai — har phase is par check hoga |
| 31 | Execution instructions | **PASS** | Plan neeche; continuous execution jaari |

---

## 2. Phased plan (auto-execution, no "haan" waits)

Sirf ye rukta hai: credential, sensitive approval, destructive op,
unavoidable decision.

### Phase A — Audit + baseline ✅ (2026-12-21)
407 tests + build PASS + ye doc + WhatsApp commit `235c357`.

### Phase B — Premium cinematic UI (§24, biggest visible gap) ✅ (`30f1207`)
1. `JarvisCore` component: holographic rotating rings + particles,
   **state-driven** (idle/listening/thinking/executing/speaking/
   approval-pending/error/offline) — state = REAL system data
   (health endpoint, WS events, approvals count, agent runs, e-stop).
   Tick coordinates literals (Node vs Chrome `Math.sin` last-digit
   hydration mismatch fix).
2. Command Center upgrade: core + live waveform-ish activity strip +
   system chips — real backend data only (no fake gauges).
3. Design tokens: cinematic gradients (controlled), glass panels,
   motion = resource-aware + `prefers-reduced-motion` respected.
4. Proof: `next build` + browser screenshots + 0 console errors.

### Phase C — Voice control panel (§6 interface) ✅ (`b349910`)
- `/voice/status|config|tts` endpoints (real voice.log/file data,
  whitelist+clamp, RBAC `org.edit`, audit) + live UI panel: input level,
  measured latency, providers, wake/mic/TTS controls. Tests 10/10.
  Visual proof: LISTENER LIVE + RMS 2907 + real wake/stt/ack numbers.

### Phase D — Self-recovery (§15) ✅ (2026-12-21)
- Diagnose: outbound httpx = per-call fresh clients (safe), Redis
  timeouts 0.25s (safe) → wedge = stale pooled resources + listener's
  first post-sleep connection (WinError 64).
- Fix: `app/core/resume.py` wall-clock gap watcher → DB pool dispose +
  Redis client reset (lifespan, OFF in test env); listener
  `run_command_on_server` = 1 transient retry (timeout/HTTP no-retry);
  `infra/jarvis_watchdog.py` (health 3-strike backend restart, voice.log
  120s stale listener restart, 300s cooldown, pure `decide()`),
  boot script §8. Tests `test_self_recovery.py` **15/15**.

### Phase E — Orchestration depth (§10/§11)
- Dependency-aware task execution (parallel independent subtasks),
  agent I/O schemas, structured agent messages.

### Phase F — Docs completion (§29) ✅ (2026-12-23)
- Saare 8 docs delivered — real content, evidence-based
  (FINAL_REPORT, VOICE_SYSTEM, AGENT_SYSTEM, INTEGRATIONS, SECURITY,
  SETUP_GUIDE, TROUBLESHOOTING, TESTING).

### Phase G — Frontend tests + load baseline (§28) — COMPLETE
- ✅ Vitest install + 25 component/unit tests (2026-12-23)
- ✅ Lint cleanup: 53 problems → 0 errors / 0 warnings (2026-12-23)
- ✅ Locust load baseline (2026-12-25): light 5-user 63 reqs/0 fail
  p50 1.1s + 40-user burst 72 reqs/0 fail/no 429; server direct probes
  54-231ms during burst — `infra/loadtest/README.md` (multi-machine
  capacity = NOT IMPLEMENTED, honest limitation documented).

### Phase H — Company File Room: folders + Excel/CSV (2026-12-26) — COMPLETE
- ✅ Folder tree CRUD: depth max 5, cycle guard, sibling-name unique,
  path chars blocked; non-empty delete needs force=1 and **promotes
  files to root — folder delete never destroys a file**.
- ✅ Upload into folder + folder filter + rename/move files (PATCH).
- ✅ Excel/CSV engine `app/services/sheets.py` (openpyxl): bounded
  previews (5 sheets × 200 rows × 50 cols) stored on upload;
  `GET /documents/{id}/preview` serves them; `.xls` honestly reports
  "preview unavailable".
- ✅ Workers-sheet export: `GET /hr/employees/export?format=xlsx|csv`
  — real .xlsx (PK zip, reopens in openpyxl) / CSV with UTF-8 BOM.
- ✅ Frontend: folder tree sidebar + breadcrumbs + per-card move
  dropdown + sheet-preview modal + HR export buttons.
- ✅ Proof: `tests/test_file_room.py` 4 tests PASS + live API script
  7/7 + browser screenshots (folder nav + preview modal).

### Phase H2 — File Room power batch (Batch 1-4, 2026-12-26) — COMPLETE
- ✅ **Batch 1 content search**: `GET /documents?q=` now matches name +
  extracted text + **sheet cells** (JSON preview), global across folders;
  UI search box with 400ms debounce. Live proof: query for a cell value
  inside an .xlsx returned exactly that file.
- ✅ **Batch 2 AI agent file tools**: `list_folders` (tree paths + file
  counts) + `read_document` (sheet rows or extracted text) registered for
  the document specialist; heuristic rules route "folders dikhao" and
  "<file>.xlsx ka content" locally (no LLM round-trip); routing sends
  file-extension goals to the document specialist (fixes "inventory"
  tripping stock triggers). Live proof: agent answered folder name +
  count in 4.2s, and read "Widget / zz-sheet-token-5151" out of the
  spreadsheet in 9.0s.
- ✅ **Batch 3 drag & drop**: drop a file anywhere on the upload card →
  same scan/upload path. Live browser proof: dropped .txt →
  "uploaded and scanned clean".
- ✅ **Batch 4 auto-categorize**: honest keyword heuristic (invoice/
  contract/resume/policy/report) on filename + extracted text, only when
  the user left category=general; explicit choice never overridden;
  response flags `auto_categorized`. Live proof: INVOICE text →
  category=invoice, auto=true.
- ✅ Tests: `test_file_room.py` grew 4 → 8 (content search, auto-cat,
  agent tools end-to-end, heuristic + routing units).

### Phase H3 — File Room completeness (2026-12-27) — COMPLETE
- ✅ **Host file browser (Choose File fix)**: the embedded webview
  blocks the native file dialog, so the UI gained "🖥 Browse computer" —
  `GET /documents/fs/list` (drives + Home/Desktop/Documents/Downloads,
  path bar, up-nav, 500-entry cap, permission-denied handled) +
  `POST /documents/fs/ingest` (copies the picked file through the SAME
  scan/store/extract pipeline, `doc.manage` + audited with source_path).
  Upload pipeline refactored into a shared `_ingest_bytes` (ext gate
  still BEFORE the body is read). Live browser proof: picked a .txt from
  disk → "taken from this computer and scanned clean".
- ✅ **File versioning**: `document_versions` table + `documents.version_no`.
  Same filename + new bytes = version bump on the SAME row (old bytes
  snapshotted first — append-only, nothing ever lost); same bytes =
  honest `duplicate` (no second row). Endpoints: `GET /{id}/versions`
  (history + current), `GET .../versions/{vid}/download` (exact old
  bytes), `POST .../restore` (snapshots current first → reversible,
  blocked if the scan rejects the old bytes). UI: `v2` badge + history
  modal with Download/Restore. Org isolation + guards covered.
- ✅ **Folder sharing (ACL)**: `document_folder_shares` table — first
  share RESTRICTS the folder (subtree inherits), zero shares = open
  (classic behaviour, nothing breaks), last revoked share re-opens it.
  `view` = read inside, `manage` = rename/move/upload/share; admin/owner
  bypass everything. Enforced on: list/search/read/download/preview/
  versions (view), upload/move/folder-CRUD/restore/delete (manage),
  AND the AI agent tools (`list_folders`/`search_documents`/
  `read_document`/`list_documents`) so Jarvis never leaks a file the
  asking user can't see. Share endpoints are `doc.manage` + audited +
  member-only targets. UI: 👥 button per folder, share modal with
  email + view/manage + Revoke, 🔒 badge on restricted folders. Live
  API proof 24/24 + browser screenshot of the share modal.

Har phase ke baad: tests → commit → push → agla phase. Inventory
(Feature/KNOWN_GAPS) update hoti rahegi.

---

## 3. Honest ceilings (kabhi fake nahi honge)

- **Local command reply ~0s** (no LLM) — already achieved.
- **AI reply 6–16s** = network-bound (DNS+TTFB measured); sub-second
  cloud AI impossible on this link — honest.
- **Big tasks 5–10s** = only for local deterministic work; LLM/video
  tasks take longer (measured, labeled).
- Credentials missing → dependent feature **BLOCKED**, baaki sab
  chalta hai (spec §3 rule).

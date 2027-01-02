# KNOWN GAPS — Kya abhi poora nahi hai

> **Ye document imandari ke liye hai.** Yahan har cheez likhi hai jo abhi
> kaam nahi karti, ya kaam karti hai lekin **partial** hai. Kuch cheezein
> **jaan boojh ki** aisi hain (honesty rules) — unhein bhi yahan bataya gaya
> hai ke woh kyun aisi hain.
>
> **Status legend:**
> - 🔴 **Nahi bana** — code hi nahi hai.
> - 🟡 **Partial** — bana hai lekin kuch had tak.
> - ⚪ **Jaana bujh ke aisa** — design decision, bug nahi.

---

## 1. 🟡 Scheduled aur kuch event workflows chalte hain

**Kya hai:** Backend ke saath ek **workflow scheduler** chalta hai
(`app/core/scheduler.py`). `trigger_type = schedule` wali workflows apne aap
chalti hain — `{"daily_at": "09:00"}` (din mein ek baar) ya
`{"interval_minutes": 30}` (har N minute) ke hisaab se. Har run **audit-log**
hota hai, `run_count`/`last_run_at` update hota hai, aur **emergency stop**
sab rok deta hai. Workflows page se **Run now** se abhi bhi chala sakte hain.

**Event triggers:** Ab CRM lead create/update aur task create/status-change
par matching active event workflow bhi chalti hai. Workflow form mein event
chunein; supported event ke baghair workflow save nahi hoti. Run creator ke
role, tenant scope, agent guards, approvals aur emergency stop ke saath hota
hai.

**Abhi ki had:** Sirf ye chaar events wired hain. Ab har run durable queue
(`app/jobs/queue.py`, DB rows) mein save hota hai — process restart/crash ke
baad bhi `tick()` row dobara claim kar ke chalata hai, failures exponential
backoff (30s base) ke saath retry hote hain, zyada fail = dead-letter mein
`last_error` ke saath visible (kabhi drop nahi), aur duplicate event
active-row idempotency se drop hote hain. Worker **in-process** hai —
distributed/multi-machine workers nahi. Proof: `test_job_queue.py` 13/13 +
`GET /work/job-queue` + Workflows page queue card (2027-01-02).

**Aage:** Baqi company events ke liye hooks, aur (zaroorat parne par)
distributed workers.

---

## 2. 🟢 Rate limiting Redis use karta hai; local dev fallback hai

**Kya hai:** Sliding-window rate limiter (`app/core/ratelimit.py`) — auth
endpoints par stricter budget, baaki API par normal. `REDIS_URL` set ho to
atomic Redis sorted-set window use hoti hai, jo workers/containers mein shared
hai. Redis unavailable ho to development mein local fallback hai.

**Production:** Shared limiter unavailable ho to API 503 deta hai (fail
closed); production deploy se pehle Redis reachable hona chahiye. Redis
security ke liye password/TLS ke saath configure karein.

---

## 3. 🟡 UI ka interface sirf English hai

**Kya hai:** **AI chat** teenon zubaanon ko samajhta hai — English, اردو,
Roman Urdu — aur **usi zubaan mein jawab** deta hai (language badge ke saath).
Organisation ki default locale set ki ja sakti hai.

**Kya nahi hai:** **Interface ka text** (menus, buttons, labels, page titles)
sirf English hai. Koi i18n dictionary/translation layer frontend mein nahi.

**Asar:** Chat Roman Urdu mein chalta hai, lekin buttons English mein
dikhte hain.

**Kaise theek karein:** Next.js `next-intl` ya aik simple `dictionaries/` layer
+ `useT()` hook. Har page ka text keys mein migrate karna padega.

---

## 4. ⚪ Payments `not_configured` hain (jaana bujh ke)

**Kya hai:** Stripe / JazzCash / Easypaisa ke liye **poora flow** bana hai —
checkout session, plan change, cancel, **Stripe webhook HMAC verification**.

**Kya nahi hai:** **Koi real merchant credentials nahi hain**, isliye
checkout `not_configured` return karta hai. JazzCash/Easypaisa
`requires_merchant_integration` return karte hain.

**Yeh bug NAHI hai.** Requirement yehi thi: *kabhi fake success mat
dikhao.* Isliye platform **jhooth nahi bolta** ke "payment successful".

**Kaise chalayein:** `.env` mein `STRIPE_SECRET_KEY`,
`STRIPE_PRICE_ID_<PLAN>`, aur `STRIPE_WEBHOOK_SECRET` daalen (webhook ke
liye HMAC signature verify zaroori hai).

---

## 5. ⚪ Email `not_sent_no_smtp` hai (jaana bujh ke)

**Kya hai:** Email service bana hai — SMTP configured ho to **asli mail**
jata hai; na ho to message **outbox** mein `not_sent_no_smtp` status ke saath
save ho jati hai.

**Kya nahi hai:** Aapke paas **SMTP credentials nahi hain** (koi app password
/ provider nahi). Isliye koi email **nahi jata**.

**Yeh bug nahi hai:** Platform **kabhi nahi bolta** ke "email sent" jab bheja
na gaya ho. Invite link screen par dikh jata hai — use khud share karein.

**Kaise chalayein:** `.env` mein `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`,
`SMTP_PASSWORD`, `SMTP_FROM` daalen (Gmail app-password, ya SendGrid/Mailgun).

---

## 6. 🟢 Ollama chal raha hai — model `qwen2.5:3b` pulled

**Kya hai:** Ollama **installed aur running** hai (`v0.40.21`), model
**`qwen2.5:3b` (1.9 GB) pulled** hai. Health `ai.ollama: true` dikhata hai,
aur chat ab **asli LLM** se jawab deta hai (`provider: "ollama"`,
`offline_fallback: false`). Provider ab **auto model discovery** karta hai:
agar configured model mojood na ho to jo bhi installed hai wahi
use ho jata hai — 404 par offline fallback nahi girta.

**Kya nahi hai:**
- **Internet unstable hai:** model pull do dafa beech mein toota (87% par
  EOF), aur 09-12-2026 ko models folder khaali mila — phir se pull karna
  pada. Pull **45 KB/s se 1.8 MB/s** ke beech fluctuate karti rahi; ek dafa
  R2 Cloudflare DNS lookup fail hua (resume ke saath baad mein complete hua).
- **GPU nahi hai** (Intel HD 520), isliye model RAM/CPU par chalta hai —
  pehla jawab ~15-25 second (load), uske baad CPU par 5-15 sec.

**Aage kaise behtar karein (aap ya koi bhi):**
1. Model re-download hone par: `ollama pull qwen2.5:3b` (resume support hai).
2. Ya `ollama pull qwen2.5:0.5b` (297 MB, tez) agar speed zyada chahiye.
3. Model change karne ke liye `backend/.env` mein `OLLAMA_MODEL=...` likhen
   aur backend restart karen.

**Note:** Models `ollama list` mein dikhenge; agar `NO MODELS` dikhe to upar
wala pull command chalayen.

---

## 7. 🔴 Docker images build/test nahi kiye

**Kya hai:** `infra/Dockerfile.backend`, `infra/Dockerfile.frontend`,
`infra/docker-compose.yml` likhe gaye hain, aur Dockerfile ke hisaab se
frontend **standalone output** par set kiya gaya hai.

**Kya nahi hai:** Aapki machine par **Docker installed hi nahi** hai, isliye
`docker build` **kabhi chala hi nahi**. Yeh files **untested** hain — typo ya
path ghalat ho sakta hai.

**Kaise verify karein:** Docker install karke:
```
docker compose -f infra/docker-compose.yml up --build
```

---

## 8. 🟢 CI pipeline GitHub par chal rahi hai (PASS)

**Kya hai:** `.github/workflows/ci.yml` — backend pytest, frontend build,
desktop agent self-test (3 jobs). GitHub Actions par **run 49 tak** execute
ho chuki hain; raw logs admin login maangte hain (403) isliye workflow
failures ko `::error::` annotations + `$GITHUB_STEP_SUMMARY` ke through
public run page par dikhaya jata hai.

**Status:** **PASS** — run 48 (`b2fcbcc`) aur run 49 (`7fc628d`) par **teeno
jobs green** (backend pytest, frontend build, desktop self-test). Pehle ke
runs (21–47) me 8 platform failures + desktop requirements + numpy/
SpeechRecognition missing the — sab fix ho chuke (commits `42a2a8a`,
`e7aded0`, `b2fcbcc`).

---

## 9. 🟡 Desktop agent — server-side pairing end-to-end test nahi

**Kya hai:**
- `desktop/agent.py` **`--self-test` PASS** hai (73 apps detected, injection
  guard + approval gate verified).
- File organizer actions: `preview_organize_files` sirf direct-child files ka
  extension-based plan dikhata; `organize_files` approval ke baad unhein
  type folders mein move karta. Hidden files/folders skip hote hain aur
  existing names overwrite nahi hote. Is action ke unit tests pass hain.
- Backend ke `desktop-token`, `desktop/pair`, `desktop-jobs`,
  `desktop-jobs/{id}/result` endpoints **tested hain** (pytest).

**Kya nahi hai:** **Live server ke against actual pairing loop** (agent.py →
HTTP → backend → job dispatch → result) **end-to-end kabhi chala nahi gaya**.
Har do hisse alag-alag test hue hain, jor nahi.

**Kaise test karein:**
1. Backend chalayen, Settings page se **pairing token** issue karen.
2. `python desktop\agent.py --pair --server http://localhost:8000` chalayen.
3. Token paste karen, phir `python desktop\agent.py --run` se job poll karen.

---

## 10. 🟡 Redis limiter ke liye use hota hai; queue/cache abhi nahi

**Kya hai:** `redis` requirements mein, config mein `redis_url`.

**Kya nahi hai:** Redis ab shared rate-limit ke liye use hota hai. Job queue
ab **DB-backed durable queue** se chalta hai (in-process drain; Redis-based
queue nahi) — cache abhi implement nahi. Session store SQL database mein hai.

**Asar:** Sab kuch chalta hai, lekin **multi-instance scale** par shared state
nahi hogi (rate-limit aur session ke liye).

---

## 11. 🟡 Alembic baseline hai; PostgreSQL deployment abhi verify nahi

**Kya hai:** Alembic async environment aur current models ka initial schema
revision ab maujood hai. Development SQLite par `create_all` chalta hai;
production startup ab database ko khud se badalne ke bajaye migration head
require karta hai.

**Abhi ki had:** Is workspace mein PostgreSQL par migration apply nahi hui.
Existing production database ko migrate karne se pehle backup aur schema
matching check zaroori hai; sirf tab `alembic stamp head` karein jab schema
initial revision se pehle se match karti ho.

**Commands** (backend directory se): `alembic upgrade head` nayi database par;
schema change ke liye `alembic revision --autogenerate -m "change summary"`
aur generated revision ko review karein. PostgreSQL, backups aur RLS abhi
production-grade verify nahi hue.

---

## 12. 🟡 Full i18n/RTL layout test nahi

**Kya hai:** Urdu (اردو) text kahin bhi toot-ta nahi, aur chat Urdu mein
jawab deta hai.

**Kya nahi hai:** **Poori UI par RTL (right-to-left) layout** apply nahi kiya
gaya. Urdu text dikh jata hai, lekin layout left-to-right hi rahega.

---

## 13. 🟡 Load/performance testing — basic baseline ho gaya, capacity proof pending

**Kya hai:** Locust 2.48.0 (`infra/loadtest/locustfile.py`) se **basic
read-only load baseline PASS** (2026-12-25, results:
`infra/loadtest/README.md`):

- Light run (5 users, 60 s): **63 reqs, 0 fail**, p50 1.1 s / p95 5.3 s.
- Burst (40 users, 45 s): **72 reqs, 0 fail**, no 429/crash — 120 req/min
  limiter kabhi hit nahi hui (max ~1.6 req/s).
- Cross-check: burst ke dauran direct `/auth/me` probes **54-231 ms** —
  server-side latency low rehti hai; locust ki p50 16 s mostly
  **generator-side queueing** hai (same 1.7 GB-free machine par).

**Kya nahi hai:** **true capacity proof nahi** — server aur load
generator **ek hi box** par hain, isliye throughput numbers
generator-bound hain. Alag machine se run karke sustained multi-user
capacity, write-path (login/job submit) load, aur heavy endpoints
(graph run, video, TTS) ka load test **NOT IMPLEMENTED**.

---

## 14. 🟡 Mobile app / desktop GUI nahi

**Kya hai:** Responsive web (chhote screen par sidebar collapse hota hai) +
Windows CLI desktop agent.

**Kya nahi hai:** Koi **native mobile app** nahi. Koi **desktop GUI client**
nahi (agent CLI hai). `_backup/` mein purani PNG files hain — woh **design
reference** hain, **kaam karta hua UI nahi**.

---

## 15. 🟡 Always-on voice listener ("Hey Jarvis") — kuch hadain

**Kya hai:** `desktop/voice.py` — Windows login par apne aap chalne wali
listener. Wake word **"Hey Jarvis" bilkul local** detect hota hai
(openWakeWord + ONNX, offline), phir command record hoti hai, backend ke
`POST /api/v1/agents/voice-command` par jati hai, aur jawab **Windows voice se
bola** jata hai. `--self-test` **6/6 PASS**.

**Kya nahi hai / hadain:**
- **Transcription free Google Web Speech API par hai** — internet chahiye aur
  **awaz vendor ko jati hai**. Koi API key nahi, lekin "fully offline" nahi hai.
  Koi paid/local STT isliye nahi lagaya: zero budget + no GPU constraint.
- **Roman Urdu transcribe nahi hota** (koi free recognizer nahi karta).
  `--lang en-US` ya `--lang ur-PK` chalein; Roman Urdu **type** karna chat
  page par hamesha chalta hai.
- **Windows OS level par system-wide hotword nahi hai** — ye hamari apni
  listener hai (apna mic stream). Agar koi aur app mic exclusively le le to
  listener 5s wait karke retry karta hai, warna `voice.log` mein likhta hai.
- **TTS Windows ki local voice** hai (`Microsoft David Desktop`). Urdu voice
  installed na ho to Urdu text angrezi accent mein bolega.
- **Backend ON hona zaroori hai** — listener sirf "sunta" hai, jawab backend
  deta hai (aur wahi RBAC/approval/audit/emergency-stop lagata hai).

**Verify:** `python desktop\voice.py --self-test` — aur log
`%LOCALAPPDATA%\JarvisX\voice.log`.

---

## 16. 🟡 LinkedIn job draft — khud se LinkedIn page fetch nahi hota

**Kya hai:** `draft_job_reply` tool **kaam karta hai** — job ka text (ya URL)
daalo, Jarvis us job ke liye **tailored application message** bana deta hai
(10 tests pass). `draft_followup` bhi asli CRM lead par match kar ke likhta hai.

**Kya nahi hai:**
- **LinkedIn ki koi free API nahi hai.** LinkedIn URLs aksar **login wall**
  ke peeche hain, isliye URL fetch karne par tool saaf-saaf bolta hai:
  *"Could not fetch that URL… Paste the job description text instead."*
  (jaan-boojh ke koi fake draft nahi banaya jata).
- **Kaam hamesha chalta hai:** job description **copy-paste** karo → draft
  mil jayega. URL sirf tab kaam karta hai jab page public ho.
- LinkedIn par **khud apply / khud message bhejna** nahi hai — woh approval
  gate ke baghair nahi ho sakta, aur bina credentials ke mumkin bhi nahi.

**Verify:** Chat mein bolen: *"ye job hai: <paste>… is ke liye application
message likho"*.

---

## 24. 🟡 Trading department — paper complete, live broker adapter pending

**Kya hai:** Poora trading department bana hai — 8 tables, 16 API
endpoints, EMA/RSI signals, risk limits + sticky halt, paper execution,
position auto-monitor (60s scheduler), backtest, journals, aur Trading
dashboard page (6 tabs). Market data Yahoo free se (`source: yahoo`)
labelled demo fallback ke saath. Tests: 22 PASS + voice instant replies.

**Kya nahi hai:**
- **Live broker adapter nahi juda** — `BROKER_API_KEY` daalne ke baad bhi
  real broker (Alpaca/Binance/waghera) ka API client abhi nahi hai; live
  path abhi honestly `BLOCKED` rehta hai. Broker chunne ke baad adapter.
- **ML price prediction jaan-boojh ke nahi** (honesty rule) — signal
  EMA/RSI compute hai, forecast nahi.
- Yahoo free tier par rate-limit ho sakta hai (429 → demo fallback).

**Setup:** `docs/TRADING.md`.

---

## 25. 🟡 Dropshipping + Shopify — flow complete, live keys/demo-data pending

**Kya hai:** 4 tables, **24 API endpoints**, margin calculator (explicit
inputs se computed, `margin_source: computed`), product research
(DummyJSON **demo-labeled**), supplier manual verification, order state
machine guards (`fulfillment_confirmed` / `refund_requested` audits), 5-tab
Dropshipping page, `dropship_status` voice tool. Tests: 48 PASS
(dropship + scheduler; suite total 340).

**D1 (product operations) added:**
- `PATCH /dropship/products/{id}` — inline edit, margin full-cost se
  recompute hota hai, status enum validated, null -> 422
- `POST /dropship/products/import` + `/suppliers/import` — CSV bulk
  import (dry-run preview, per-line row errors, in-file + org dedupe,
  500-row/1 MB caps); suppliers kabhi `verified` claim nahi karte
- `POST+DELETE /dropship/products/{id}/link-inventory` — same-org link
- `PATCH /dropship/research/{id}` — opt-in `auto_refresh` (default off)
- **Scheduler automation** (`app/modules/dropship/automation.py`):
  research refresh (max once/24h, still demo-labeled), Shopify sync
  (sirf keys hone par, warna honest `not_configured`), daily pending-order
  digest; sab EmergencyStop-aware, ek job fail ho to baaki chalti hain

**Kya nahi hai:**
- **Research data demo hai** — DummyJSON real market demand nahi hai.
  Asli research ke liye paid API chahiye (key nahi invent hui).
- **Shopify `not_configured`** — `SHOPIFY_STORE_DOMAIN` +
  `SHOPIFY_ADMIN_TOKEN` `.env` mein nahi hain. Keys aate hi live store
  data chalega (guide `docs/SHOPIFY.md`).
- Supplier auto-verification nahi (sirf manual `verified_manually`).
- Shopify webhooks / multi-store nahi (product push/pull code scheduler
  mein hai — keys ke bina wo zero network work karta hai).

**Setup:** `docs/DROPSHIPPING.md` + `docs/SHOPIFY.md`.

---

## 26. 🟢 Notifications (in-app bell) — built, external channels nahi

**Kya hai:** `notifications` table + list/unread-count/mark-read API +
topbar **🔔 bell** (30s refresh, unread badge, dropdown) + full
Notifications page. Events wired: **approval request**, **emergency-stop
on/off**, **trading risk halt**. Per-user + broadcast rows; apni hi
notifications mark hoti hain (doosron ki nahi). Tests: 5 PASS.

**Kya nahi hai:**
- **Email/SMS/push nahi** — sirf in-app. Email ke liye SMTP chahiye
  (#5), push ke liye service worker + VAPID (future).
- Har event ka notification nahi — sirf upar wale 3 hooks (baaki
  departments ke hooks baad me).
- Real-time WebSocket nahi — 30s polling.

---

## 27. 🟢 Naye dashboard pages — browser automation LIVE (read-only)

**Kya hai:** Ab pages hain: **Memory** (inspect/correct/delete AI memory,
per-user), **System Health** (15s auto-refresh live backend/db/Ollama
probes + hardware info + WebSocket LIVE badge), **Browser Automation**
ab **LIVE** — Playwright + headless Chromium install ho chuka hai:
backend module (`app/modules/browser`) + API (`/browser/status|open|
extract|screenshot`) + page par real buttons (extract text / screenshot /
open). Read-only ops, emergency-stop honored, har op audit-logged.
**Marketing & Analytics** (finance + social real aggregates),
**Notifications** (#26), **Uptime Monitors** (#33). Nav + permissions
wired; TypeScript 0 errors. Tests: `test_browser.py` 12 PASS (asli
Chromium se example.com E2E extract).

**Kya nahi hai:**
- Form-filling, clicks, logins, multi-step crawling nahi — sirf
  read-only research (jaan bujh ke, spec §15 ki had).
- Analytics me Instagram/LinkedIn metrics scopes pending (#22).

---

## 28. 🟡 WhatsApp messaging — flow complete, Meta keys pending

**Kya hai:** `whatsapp_send` tool + official Cloud API client + approval
gate (bina approval kuch nahi jaata) + CRM naam→number resolution (number
kabhi invent nahi) + **1-second honest voice replies** (keys missing /
phone missing / approval pending — en + roman_ur). Desktop voice sirf
"WhatsApp on karo" par app khola hai (local). Client Finder page par
WhatsApp badge. Tests: 15 PASS.

**Kya nahi hai:**
- **Keys pending:** `WHATSAPP_ACCESS_TOKEN` + `WHATSAPP_PHONE_NUMBER_ID`
  `.env` mein nahi (Meta developer app se lene hain — `docs/WHATSAPP.md`).
  Abhi har send honestly `not_configured` — fake "sent" kabhi nahi.
- **24h session window** (Meta rule): plain text sirf user ke reply ke
  24h ke baad nahi; marketing ke liye pre-approved template chahiye —
  abhi template flow nahi.
- Media/groups/incoming webhooks nahi — sirf 1:1 outbound text.
- Send-failure par retry nahi (honest error + audit trail).

**Setup:** `docs/WHATSAPP.md`.

---

## 29. 🟢 Gemini cloud AI — LIVE (key user ki, ~2s responses)

**Kya hai:** `GEMINI_API_KEY` (Google AI Studio) `.env` me set +
`DEFAULT_AI_PROVIDER=gemini`. Verified live: chat **1.8s**, tool-calling
**2.1s** (pehle local Ollama 79–184s). Chain: **gemini → ollama →
offline** — gemini down ho to local model, us par bhi ho to labeled
offline. 429/503 par auto-retry `gemini-flash-lite-latest` par (verified:
`gemini-3.5-flash-lite` default, `gemini-2.5-*` 404, non-lite 503).
Health dashboard → AI Brain + Gemini row. Tests: `test_gemini.py` 12 PASS.

**Known gaps (honest):**
- Streaming ab hai — `POST /ai/chat/stream` SSE (#31); `/ai/chat`
  (full agent + tools) abhi bhi single JSON response.
- Text + tool calls sirf — image/audio input nahi.
- Free-tier quotas Google ke; 429 → retry → Ollama hop sambhalta hai.
- Key chat me paste hui thi — user rotate kar sakta hai (aistudio.google.com).

**Setup:** `docs/AI_PROVIDERS.md`.

---

## 30. 🟢 WebSocket live status — notifications real-time

**Kya hai:** `POST`-free WS endpoint `/api/v1/ws?token=<access>` —
browser header nahi bhej sakta isliye token query me; galat/missing
token par honest close **4401**. Org-scoped hub (`app/core/ws.py`):
har `notify()` ab socket par bhi push hota hai (`notification` event) +
`hello`/`pong` keepalive. Frontend hook `useLiveStatus()` — auto-reconnect
(1s → 15s capped backoff, login ke baad apne aap reconnect), System
Health page par **● LIVE / ○ polling** badge. Tests: `test_ws.py` 9 PASS.

**Known gaps (honest):**
- Sirf notification events push hote hain; baqi pages abhi bhi 15s
  polling par — har endpoint ke liye WS events abhi nahi.
- Single-process hub: multi-worker deploy me har worker ka apna hub —
  reverse-proxy ke through cross-worker broadcast abhi nahi.

---

## 31. 🟢 Streaming chat — token-by-token SSE (spec §3)

**Kya hai:** `POST /ai/chat/stream` (Server-Sent Events): `delta`
frames live aate hain, `done` me `conversation_id`/`provider`/`language`.
Native streaming: Gemini + OpenAI-compat (SSE `data:` chunks), Ollama
(ndjson), offline (word-wise). Guard-blocked input = `blocked` event
aur model **bilkul nahi bila** (test verify). **Reply hamesha aati
hai:** native stream fail ho to `complete_with_fallback` chain
(gemini → ollama → offline) non-streamed reply bhejti hai — `done.note`
me honestly flagged. Conversation persistence `/ai/chat` jaisi hi
(user + assistant messages). Frontend chat page ab asli streaming
(ReadableStream reader + live bubble + typing indicator sirf tab jab
koi delta na aaya ho). Tests: `test_ai_stream.py` 9 PASS.

**Known gaps (honest):**
- Stream path **direct model text** hai — agent tools (create_task
  waghera) sirf non-streaming `/ai/chat` (full `run_agent`) par chalte
  hain; voice pipeline bhi wahi use karti hai.
- SSE POST hai (GET EventSource nahi) — auth header ki wajah se.

---

## 32. 🟢 Voice controls — tray, mic mute, push-to-talk, stop speech, e-stop

**Kya hai:** `desktop/voice.py` me live controls:
- **System tray icon** (pystray + Pillow): mute/unmute, push-to-talk,
  stop current speech, emergency stop, dashboard open, quit.
- **Global hotkeys:** `Ctrl+Alt+M` mic mute · `Ctrl+Alt+T` ya `F8`
  push-to-talk (agle command ke liye wake word nahi chahiye; extra hotkey
  `voice_config.json` → `ptt_hotkey`) ·
  `Ctrl+Alt+S` stop current Windows speech ·
  `Ctrl+Alt+Shift+E` **emergency stop** — sirf ACTIVATE (server par
  agent-token se); unlock sirf authenticated dashboard user (spec §19:
  hotkey lock karta hai, unlock kabhi nahi).
- **Command history** `voice_history.jsonl` + `voice.py --history`.
- **Wake debugging:** settings `%LOCALAPPDATA%/JarvisX/voice_config.json`
  (`wake_threshold` 0.15, `wake_need` 1, `stt_language` en-IN,
  `ptt_hotkey` f8 — CLI `--threshold/--patience/--lang` override);
  soft-wake fail clips `debug_clips/` (last 20); self-test me
  `wake settings` line.
- Missing library (`keyboard`/`pystray`) par honest degrade — ek log
  line, listener khud nahi marta.

Tests: `test_voice_controls.py` 10+ PASS + `test_desktop.py` e-stop
hotkey endpoint tests (activate-only + bad token 401).

**Known gaps (honest):**
- Push-to-talk ek recording cycle ke liye hai (hold-to-talk nahi).
- Hotkey `keyboard` library Windows global hooks use karti hai; koi
  admin-right zaroori nahi (normal case), lekin kuch AV software hooks
  block kar sakti hai — phir log line me honestly dikhega.
- Tray icon static hai (mic state ka visual indicator menu text me).

---

## 33. 🟢 Proactive monitors — website uptime + daily summary (spec §14)

**Kya hai:** `app/modules/monitors` + scheduler tick (har
`scheduler_interval_sec`):
- **Uptime probe:** har N min asli HTTP GET — `up`/`down` + latency +
  HTTP status; 5xx = down, connection error = down with the REAL error
  (koi fake "up" nahi). **State change par hi notification** (🔴 DOWN /
  🟢 RECOVERED) — outage spam nahi karta. History 7 din me prune.
- **API** `/monitors` (list / create / delete / check-now / history) —
  mutations = `workflow.manage`, sirf http/https URLs (file:// reject),
  org-scoped, audit-logged.
- **Dashboard page:** Admin → **Uptime Monitors** (add, check now,
  history, honest status badges).
- **Daily summary:** `daily_summary_hour` (default 9, local time) ke
  baad har org ko EK notification: Due today · Overdue · Pending
  approvals · New leads (24h) — sab DB counts, `Sites down` bhi.
  `daily_summary_logs` composite PK = per din exactly once (restart ke
  baad bhi duplicate nahi).

Tests: `test_monitors.py` 10 PASS (probe honesty, state-change notify,
interval respect, RBAC 403, bad scheme reject, summary exactly-once +
before-hour no-op).

**Known gaps (honest):**
- **Emergency stop monitoring ko NAHI rokta** — probing/summary passive
  observation (read-only) hain, system par action nahi (documented
  decision; workflow/agent runs e-stop par rukte rehte hain).
- Probe sirf plain GET — authenticated API check, SSL-certificate
  expiry warna, public status page nahi.
- Summary server-local timezone me; miss ho gaya din aage nahi judta
  (missed = missed), aur email channel nahi (SMTP pending #5) — sirf
  in-app + WebSocket.

---

## 34. 🟢 Voice latency + capture fixes (2026-12-15/16)

**Kya hua tha (user complaint):** "bhut time lag rha hai" + "jo bolo ya
nahi kar rh" (bola kuch aur command chali hi nahi).

**Root causes — asli WAV files analyze karke pakde** (`wake_20261215_190814_cmd.wav`):
1. **Capture threshold bahut high tha:** `max(150, noise*3)` — aapki mic
   speaking peak ~1500 (SAPI-clear speech ~30000 = 20x kam). Result: 5.6s
   me sirf **0.32s** speech count hui → `speech_s < 0.8` gate ne STT ko
   **chupke se skip** kar diya → command gayab, koi jawab nahi.
2. **Doosra LLM call (language rewrite):** Roman Urdu sawal par
   orchestrator pehle "generation language" decide karne doosra Gemini
   call karta tha → latency **double** (2 × 6-16s network).

**Fixes (sab tested):**
- Capture floor **150 → 60**, skip gate **0.8 → 0.4** — us asli lost
  WAV par speech **0.32s → 1.04s** (gate ab pass, STT chalega).
- `_autogain()` — peak < 4000 hone par audio ko ~8000 tak boost (cap 8x);
  quiet speech (peak 1504) Google ko **bina boost ke bhi** samajh aati
  hai (SAPI control test se prove: endpoint perfect hai, sirf mic low hai).
- STT cascade me **`en-PK`** added (Pakistani accent): `en-US, en-PK,
  ur-PK, hi-IN`.
- **Too-short path ab bol kar batata hai** ("Sorry, I did not catch
  that...") — chupke se command nahi ghumti (echo-drain ke saath).
- **Orchestrator:** primary = Gemini + key ho to `generation_language`
  seedha target (roman_ur) — **2nd rewrite call skip** (6-16s bachte hain);
  step-5b safety net wrong-language/fallback par phir bhi chalta hai.
- `--text` test hook ab **live loop jaisa** local-first chalta hai.
- `--self-test` mic **level** batata hai (peak < 800 = "TOO QUIET" +
  Windows Sound settings hint) — sirf rate nahi.

**Latency honest numbers (is machine par mape gaye):**
- Local reply (greeting/apps/tasks/math-chats): **0 LLM calls, ~0s**
  (sirf TTS speak time).
- AI question → **1 Gemini call = 6–16s** (network: DNS 2.9s, TTFB 13s
  mape gaye; Ollama cold 37s — isliye Gemini primary hai). TTS + 5s.
- Sub-second AI jawab **network se impossible** — honest ceiling.

Tests: `test_voice_controls.py` + `test_desktop.py` 21 PASS (6 naye:
quiet-voice capture, room-noise ignore, autogain, local chitchat ×2) +
`test_voice.py/test_voice_replies.py/test_language.py` 41 PASS total.

**Known gaps (honest):**
- Asli mic round-trip (speak → wake → STT → jawab) user ki awaz se hi
  test ho sakta — automation se speaker-loopback nahi (#19).
- Google STT (free) internet par depend; offline nahi.
- Sub-second AI reply network ki wajah se mumkin nahi (upar numbers).
- Windows par **intermittent**: venv python ke saath system-python
  "child" (same args) dikhta hai (venv parent = idle wrapper, child =
  active worker). Functional impact **0** — ek hi active listener
  (voice.log single cadence) aur port par ek hi backend; OS-level
  diagnostic (sitecustomize spawn-trace) se bhi capture nahi hua,
  root cause unresolved.

---

## Summary table

| # | Cheez | Status |
|---|---|---|
| 1 | Scheduled workflows auto-run | 🟢 Schedule + 4 CRM/task events; durable queue + retry/backoff + dead-letter + idempotency live (2027-01-02) |
| 2 | Redis-backed rate limiting | 🟢 Shared sliding window; dev fallback |
| 3 | UI translation (English/Urdu/Roman Urdu) | 🟡 Chat only |
| 4 | Real payments (Stripe/JazzCash/Easypaisa) | ⚪ Needs credentials |
| 5 | Real outbound email | ⚪ Needs SMTP |
| 6 | LLM-quality AI (Ollama model) | 🟢 `qwen2.5:3b` pulled (re-pull after models folder wiped); unstable network noted |
| 7 | Docker images build | 🔴 Docker not installed |
| 8 | CI pipeline execution | 🟢 PASS — runs 48/49 all 3 jobs green (2026-12-30) |
| 9 | Desktop agent pairing E2E | 🟡 Safety tests + approved file organizer; live pairing/device actions pending |
| 10 | Redis usage (cache/queue) | 🟡 Limiter uses Redis; cache/queue pending |
| 11 | PostgreSQL + Alembic migrations | 🟡 Alembic baseline; PostgreSQL apply/RLS pending |
| 12 | Full RTL layout | 🟡 Text works, layout LTR |
| 13 | Load/performance testing | 🟡 Basic Locust baseline PASS (2026-12-25); multi-machine capacity proof pending |
| 14 | Mobile app / desktop GUI | 🔴 Not built |
| 15 | Always-on voice listener ("Hey Jarvis") | 🟡 Self-test 6/6; STT needs internet, no Roman Urdu |
| 16 | LinkedIn job auto-fetch + auto-apply | 🟡 Draft works from pasted text; no free LinkedIn API |
| 17 | Remote MCP tool servers | 🟡 HTTPS Streamable HTTP **+ local stdio** (19 tests, real subprocess E2E), per-server tool allowlist and approval per call; OAuth/prompts/resources pending |
| 18 | Video Automation → YouTube | 🟡 Full local pipeline (script→TTS→slides→MP4+SRT) tested; YouTube upload needs Google OAuth creds |
| 19 | Voice listener hardening (wake/audio dump) | 🟡 Built+tested; live mic diagnosis pending user test |
| 20 | Social Media posting (FB/IG/X/LinkedIn) | 🟡 Full flow built+tested (AI caption+hashtags → approval → publish, 4 platforms); live publish needs Meta/X/LinkedIn credentials in `.env` |
| 21 | Content scheduler (auto-publish) | 🟢 Approved + due post khud publish; emergency-stop honored; tested |
| 22 | Social analytics | 🟡 FB/X real metrics; IG/LI scopes pending; no weekly report yet |
| 23 | Client Finder + Outreach | 🟡 Flow complete+tested; Places/Hunter/SMTP keys pending; follow-up = reminder task only |
| 24 | Trading department | 🟡 Paper complete+tested (32 tests incl. D2 risk caps: consec/daily-trades/RR/blackout/dedup); live broker adapter pending keys/choice |
| 25 | Dropshipping + Shopify | 🟡 Flow complete+tested (24 routes, 48 tests); D1 edit/CSV/link/auto-refresh shipped; research demo-labeled; Shopify keys pending |
| 26 | In-app notifications (bell) | 🟢 Built+tested (5); 3 event hooks; email/push channels pending SMTP/service |
| 27 | Memory/Health/Browser/Analytics pages | 🟢 Playwright LIVE (read-only open/extract/screenshot, 12 tests); IG/LI scopes pending |
| 28 | WhatsApp messaging | 🟡 Flow+approval+1s honest replies tested (15); Meta Cloud API keys pending |
| 29 | Gemini cloud AI | 🟢 LIVE — key set, ~2s chat+tools verified, chain gemini→ollama→offline (12 tests) |
| 30 | WebSocket live status | 🟢 Org-scoped hub + notify() push + useLiveStatus hook + LIVE badge (9 tests); sirf notification events |
| 31 | Streaming chat (SSE) | 🟢 Native stream (Gemini/Ollama/offline) + fallback-always-replies + live UI (9 tests); tools sirf non-stream par |
| 32 | Voice controls (tray/mute/PTT/stop-speech/e-stop) | 🟢 Tray + 4 global hotkeys + history + activate-only e-stop; hold-to-talk nahi |
| 33 | Proactive monitors | 🟢 Uptime probes + change-notifications + daily summary exactly-once (10 tests); e-stop se nahi rukta (documented) |
| 34 | Voice latency + capture fixes | 🟢 Threshold/autogain/gate fixes proven on real lost WAV (0.32s→1.04s), 2nd LLM call skip (halved), mic-level self-test (41 tests); mic level user ka low — Windows boost hint built-in |

**Sab se zaroori 3 cheezein** (agar aage badhana ho):
1. **Bada Ollama model** (`ollama pull qwen2.5:3b`) → AI jawab behtar ho jayega (#6).
2. **SMTP set** → invites/emails asli mein jayenge (#5).
3. **Stripe credentials** → payments live ho jayenge (#4).

---

## 17. 🟡 Remote MCP tools — controlled support

**Kya hai:** Integrations page se public HTTPS Streamable HTTP server **ya
local stdio server** (argv list, jaise `["npx","-y","my-server"]` — direct
exec, kabhi shell nahi) register kar sakte hain, probe karke uske tools dekh
sakte hain, specific tools allow kar sakte hain, phir server activate/pause
ya remove kar sakte hain. Bearer token encrypted store hota hai. Agent ko
sirf active server ke allowlisted tools dikhte hain; har external call
pehle approval queue mein jati hai. HTTP endpoint public IP par resolve
hona chahiye; redirects follow nahi hote. stdio ke liye command argv list
validate hoti hai (max 20 entries, 500 chars har entry, NUL nahi) aur
server ko15s handshake/op timeout par band kiya jata hai — 19 tests
(`test_mcp_stdio.py`) asli subprocess ke saath E2E.

**Abhi ki had:** MCP OAuth, prompts/resources, automatic catalog refresh
aur multiple continuation turns mein MCP tool results ko model ke saath
jorna abhi nahi bana. MCP server ka returned data untrusted input mana
jata hai. Is integration se laptop ya system ko blanket control nahi
milta.

---

## 18. 🟡 Video Automation — YouTube upload ke liye OAuth chahiye

**Kya hai:** Poora local pipeline bana hai aur test hua hai — topic → LLM
script (title/description/hashtags/5 scenes) → edge-tts voiceover (word
timings) → Pillow 1080p slides → ffmpeg render → **MP4 + SRT + metadata.txt**
burned captions ke saath. Roman Urdu/Urdu/English options. Dashboard page
(`Video Automation`) live progress, preview aur downloads ke saath.
Permissions: `video.create` (employee+), `video.upload` (manager+).

**Live E2E test (2026-12-11):** script generation **116s** mein complete
(5 scenes) — CPU inference ~4.4 tok/s ki wajah se lamba time lagta hai.
Isi liye video script call par **per-call timeout = 600s** lagaya hai
(`providers.py` mein `timeout` kwarg); chat ab bhi 120s par fail-fast
rehti hai.

**Kya nahi hai:**
- **YouTube upload live test nahi hua** — `GOOGLE_CLIENT_ID` /
  `GOOGLE_CLIENT_SECRET` `.env` mein set nahi hain (user ko OAuth client
  banana hai). Step-by-step guide: `docs/VIDEO_AUTOMATION.md`.
- **Video jobs background task mein chalti hain** — process restart ho jaye to
  `queued`/`running` job stuck reh sakti hai (retry logic nahi).
- Ek saath **multiple videos render** karne par CPU contention hogi — abhi
  queue/concurrency limit nahi.
- **Copyright-free music / B-roll / images** nahi — sirf gradient slides.
- Scheduled/auto video generation (daily ek video) nahi — sirf manual trigger.

**Kaise chalayein:** Guide `docs/VIDEO_AUTOMATION.md` mein hai — Google Cloud
console se OAuth client banayein, redirect URI
`http://localhost:8000/api/v1/video/youtube/callback`, `.env` mein keys,
phir dashboard se **Connect YouTube**.

## 19. 🟡 Voice listener — speaker-loopback se E2E test nahi ho sakta

**Kya fix hua (2026-12-12):** `desktop/voice.py` mein asli "nahi sun
pa raha" bugs the — sab fixed:
- **Always-on file logging** (`%LOCALAPPDATA%/JarvisX/voice.log`) — ab
  listener black box nahi hai; wake scores, STT, replies sab log hote hain.
- **Sliding-window wake detection** — Windows mic buffers speech ke
  beech frames drop karte the; ab 1.2s window me 2 hits = wake.
- **Model lag RMS gate** — model ~1s buffer lag ke saath score deta hai;
  gate ab last-1s ke loudest RMS par lagta hai (asli "Hey Jarvis" kabhi
  reject nahi hoga).
- **Noise floor = scanning ka median** — post-wake calibration user ke
  command par land karke threshold 3× kar deta tha (0.0s speech);
  ab wait_for_wake ke doran ka room median use hota hai.
- **Multi-language STT cascade** (en-US → ur-PK → hi-IN) + **hallucination
  filter** (noise par Google ke garbled jawab filter hote hain).
- **Echo-loop drains** — Jarvis ki apni awaz (greeting/reply) wake word
  ko re-trigger karke endless "nothing understood" cycle banati thi; ab
  greeting/reply ke baad 3s deaf.
- **Mic stall self-heal** — fresh WASAPI streams ~20-30s digital silence
  dete hain aur device change par stream dead ho jati hai; ab 8s pure
  zeros = auto-reopen, startup par warm-up drain.
- **180s server timeout** — video render ke CPU/Ollama load par backend
  reply 90s me nahi aati thi ("I could not reach the server" — user ke
  "jawab nahi de raha" ka asli cause).
- Speech-duration gate (<0.8s = STT skip) + speech-silence threshold
  floor 150.

**Kya abhi bhi limited hai:**
- **Speaker → mic loopback test unreliable hai** — Windows AEC (acoustic
  echo cancellation) laptop speakers ki awaz mic se cancel karta hai,
  isliye automated "wav play karke test" weak pickup par atak jata hai.
  Component-level proof hai: wake detect ✓ (real speech par multiple
  baar), STT ✓ (direct audio + asli Roman Urdu transcription), backend
  ✓ (voice-command E2E), speak ✓. **Insani seedhi awaz AEC se cancel
  nahi hoti — user ko seedha mic ke saamne bolna chahiye.**
- Google Web Speech STT **internet mangta hai** (offline nahi).
- Roman Urdu words en-US me often theek transcribe hote hain; spoken
  Urdu ur-PK cascade par jaati hai.

## 20. 🟡 Social Media posting — flow complete, credentials pending

**Kya hai:** Dashboard → *Social Media* page + API + agent/voice tool
`create_social_post`. Flow: topic → **AI caption + 8 trending-style
hashtags** (local Ollama, template fallback agar LLM down) → **approval
(`social_publish`, 48h expiry)** → publish to **Facebook / Instagram /
X / LinkedIn**. Approval hook khud publish karta hai; "Publish / Retry"
button se dobara bhi chal sakta hai.
Permissions: `social.create` (employee+), `social.publish` (manager+).
Voice se: *"facebook post banao …"* → draft + approval note.

**Kya nahi hai:**
- **Live publish abhi nahi chala** — `FACEBOOK_PAGE_ID/TOKEN`,
  `INSTAGRAM_USER_ID/TOKEN`, `X_BEARER_TOKEN`, `LINKEDIN_ACCESS_TOKEN`
  `.env` mein nahi hain. Credentials ke baghar post honest
  `not_configured` rehti hai (jo test bhi verify karta hai) — fake
  "published" kabhi nahi dikhta.
- **Real-time trending hashtags ka koi free API nahi hai** — hashtags
  topic ke hisaab se AI se popular-style banaye jate hain.
- Instagram ke liye **public image URL zaroori** hai (Graph API text-only
  post support nahi karta); image upload/hosting feature nahi.
- ~~Scheduled post nahi~~ → **ab bana hai** (#21).

**Setup:** `docs/SOCIAL_MEDIA.md` — Meta developer app / X developer
portal se keys lekar `.env` mein daalein aur backend restart karein.

---

## 21. 🟢 Content scheduler — approved post khud publish hoti hai

**Kya hai:** Create karte waqt **Schedule** (`publish_at`) daalo. Flow:
post `pending_approval` → approval ke baad `approved` (abhi publish nahi
hoti, `social_scheduled` jawab ke saath) → scheduler har minute due posts
publish karta hai. **Emergency stop** active ho to scheduled publish bhi
skip (workflows jaisi honesty). Sirf **approved + due** post publish hoti
hai — pending ya future post ko scheduler chhuta nahi (tests verify).

**Kya nahi hai:**
- Schedule sirf create-time par set hota hai — **baad me edit/reschedule
  button nahi** (regenerate caption se schedule rehta hai).
- Timezone server-local hai (Windows local time) — UTC me sochna padega.
- Ek post ke multiple slots (recurring daily post) nahi — har baar naya
  draft banayein.

---

## 22. 🟡 Social analytics — FB/X real metrics; Instagram/LinkedIn limited

**Kya hai:** Published post par **Metrics** button → platform APIs se asli
likes/comments/retweets/impressions (`fetched_at` ke saath store) +
`/social/analytics` totals. Numbers kabhi estimate nahi hote.

**Kya nahi hai:**
- **Instagram** → `not_configured`: Graph API insights ke liye alag
  permission scope chahiye (abhi integrated nahi).
- **LinkedIn** → `not_supported`: member post stats sirf Community Metrics
  API se milte hain (org admin scope) — integrated nahi.
- Scheduled/organic **reach, profile visits, link clicks** nahi (platform
  APIs unhe alag endpoints dete hain — baad me).
- Weekly auto email report nahi — dashboard totals hi hain.

---

## 23. 🟡 Client Finder + Outreach — flow complete, keys pending

**Kya hai:** Dashboard → *Client Finder* + API + agent/voice tool
`find_clients`. Flow: search (Google Places free-text / Hunter domain) →
CRM **Leads** import (email-dedup) → **AI proposal** (English/Roman Urdu,
template fallback) → **edit** → `send_email` **approval** → SMTP send →
**follow-up reminder task** (1-14 din). Keys ke bagair search honest
`not_configured` — fake leads kabhi nahi (tests verify).

**Kya nahi hai:**
- **Keys pending:** `GOOGLE_PLACES_API_KEY`, `HUNTER_API_KEY` `.env` mein
  nahi (SMTP bhi #5 ke saath). Abhi sirf **manual CRM leads** par poora
  flow chalta hai.
- Places **email nahi deta** — sirf business details; email ke liye
  domain+Hunter ya manual entry.
- **Auto follow-up email nahi** — abhi reminder *task* banta hai; khud
  dobara bhejna padta hai (workflow-based auto-reply baad me).
- Email **open/click tracking** nahi; bounce handling nahi.
- LinkedIn/Twitter **DM outreach** nahi — sirf email.

**Setup:** `docs/OUTREACH.md`.

---

## 35. 🟡 31-part spec audit (2026-12-16) — modes complete; baki PARTIAL list

Poora codebase spec ke against read-only audit hua. **STUB/FAKE: 0** —
har feature real backend endpoint ya real external API call karta hai
(koi decorative button/stat nahi mila).

**Is audit ke baad complete hua:**
- 🟢 **Operating modes (Part 28)** — research / assisted / authorized.
  Settings → Operating Mode card; change ke liye account password +
  `org.edit`; `org.mode_changed` audit. Research mode external/system
  tools ko handler se PEHLE `blocked_mode` se rokta hai (koi orphan row
  nahi); authorized mode approvals auto-execute karta hai — har ek
  `approval.auto_approved` audit ke saath, asli outcome note ke saath
  (misal: SMTP na hone par `not_sent_no_smtp`, kabhi fake send nahi).
  E-stop aur live-trading `authorize-live` gate is se ALAG rehte hain.
  5 tests: `backend/tests/test_modes.py`.
- 🟢 **4 missing dashboard pages (Part 22)** — Voice Assistant, Computer
  Control, LinkedIn & Jobs, Logs & Reports + jobs backend (CRUD + AI CV
  score: real answer par hi save, warna honest 422 aur score NULL).
  9 tests: `backend/tests/test_jobs.py`. Desktop capability catalog ka
  parity test `desktop/agent.py` ke ACTIONS dict se drift nahi hone deta.

**Baki PARTIAL/MISSING (imandar list — aglay phases):**
1. ✅ **Trading risk caps (D2 — done):** consecutive-loss limit (default
   3, sticky halt), max daily trades (default 10, daily reset, non-sticky),
   minimum reward:risk (default 1.0), blackout window (HH:MM UTC, midnight
   wrap, dono side ya clear), duplicate-signal dedup (default 30 min).
   Sab `TradingRiskLimit` me, gate `check_order` + `generate_signal` me,
   UI Risk tab me; 0 = cap off. Tests: 32 (`test_trading.py`).
   News calendar window abhi nahi (blackout manual hai).
2. 🟡 **Task Verification Engine (Part 12):** expected-vs-actual
   verification ka koi abstraction nahi — tool confirmation ko hi "done"
   maana jata hai.
3. ✅ **TTS controls (Part 3 — done):** persistent PowerShell SAPI engine
   (`SAY/STATE/STOP/PAUSE/RESUME/RATE/VOLUME` line protocol) — har reply
   par naya process nahi. Rate −10..10 + volume 0..100 (`voice_settings.json`,
   clamp + persist + live apply), pause/resume, instant interrupt
   (`Ctrl+Alt+S`/tray/PTT, ~85ms); spawn-fail/crash par one-shot fallback
   (kabhi chup nahi). Tests: `test_voice_controls.py` 28. Baqi gap: awaz
   se (AEC bina) bol rahi TTS rokna nahi — hotkey/tray/PTT se rokein.
4. 🟡 **Wake WORD itself configurable nahi** — fixed `hey_jarvis`;
   `--wake-word` flag nahi. Sensitivity/need/STT-language/PTT-hotkey ab
   `voice_config.json` me hain (CLI `--threshold`/`--patience`/`--lang`
   override karta hai).
5. 🟡 **GUI automation (Part 14):** pyautogui / UIAutomation / OCR
   integrate nahi — desktop agent ke 23 actions (open/type/read/file
   ops + window list/focus/minimize/maximize/close) tak mehdood.
6. 🟡 **Workflow engine:** parallel branches nahi (sequential
   `run_workflow`); queue/retries ab durable DB queue se live (backoff +
   dead-letter + idempotency, 13 tests); visual builder = form + raw JSON
   textarea, drag-drop canvas nahi.
7. 🟡 **Self-healing (Part 24):** ab PARTIAL-advanced: process
   watchdog (`infra/jarvis_watchdog.py` — backend health 3-strike
   restart + voice.log heartbeat listener restart, 300s cooldown,
   boot script §8) + sleep-resume recovery (`app/core/resume.py` —
   wall-clock gap → DB pool dispose + Redis reset; listener WinError-64
   ek retry) + AI provider fallback + mic self-heal. **Baqi:** task-
   recovery-on-restart, auto-rollback.
8. 🟡 **LinkedIn:** job fetch / auto-apply nahi (free official API nahi
   + platform ToS) — tracker + AI score + draft reply hi asli hai.
9. 🟡 **YouTube:** analytics aur scheduled auto-video nahi (upload +
   OAuth + pipeline complete hain).
10. 🔴 **Docker build / CI run / PostgreSQL apply** —
    #7, #8, #11 me pehle se documented, abhi bhi pending.
    Load testing = basic Locust baseline **ho chuka** (2026-12-25, #13);
    multi-machine capacity proof pending.


## 36. 🟡 Part 1 (2026-12-20) — Phase 2 voice overhaul + Phase 3 YouTube/WhatsApp (naya)

**Kya naya banaya:**
1. Latency instrumentation: har command ka `latency:` log line
   (wake/stt/endpoint/ack/dispatch/server/e2e) targets ke verdict ke
   saath (wake<500ms, stt<1500ms, ack<1000ms, local dispatch<500ms).
2. Instant ack "Samajh gaya. Main kaam shuru kar raha hoon." + background
   dispatch (server call ab loop ko block nahi karta — mic wake-scan me
   alive rehta hai, jawab _REPLY_Q se bolta hai, wait_for_wake ke andar
   bhi flush hota hai).
3. Adaptive endpoint: fluent command = 1s rukawat, fragmented/short =
   3-5s (endpoint_fluent_s / endpoint_pause_s / endpoint_pre_s config).
4. Mic device selection (voice_config `mic_device` + `--list-mics`).
5. STT fallback: Google cascade fail/khali -> offline vosk (en-IN model
   %LOCALAPPDATA%\JarvisX\models me installed). Urdu offline model
   NOT IMPLEMENTED (honest "").
6. TTS engine v2: VOICE command (voice selection), settings me `voice`
   key; v1 script sirf ek baar upgrade hota hai (user edit preserve).
7. YouTube playback control: media keys (pause/resume/next/prev/volume/
   mute/stop) + honest verification chain (winrt media session ->
   window+pycaw heuristic -> "verify nahi" kabhi jhoot nahi).
8. WhatsApp approval-send flow (desktop/whatsapp.py): contact lookup
   (2 match = poochho), draft+readback, approval (default DENY, 3 min
   TTL), official deep link only (whatsapp:// -> wa.me), window+Enter
   verify, 15-min duplicate block, pending recovery ("whatsapp retry"),
   trusted-contact rules (default OFF). CLI: `--approve`, `--dry-run`.

**Abhi bhi BLOCKED / pending (honest):**
- Physical voice E2E (wake, speaker, echo feel) — user hardware chahiye.
- WhatsApp LIVE send — real contact + user approval chahiye (dummy
  number par hi test kiya gaya hai).
- Winrt media session browser tab ka exact state nahi pakadta —
  fallback heuristic hai (label me likha hota hai).
- Backend WhatsApp Cloud API — Meta keys absent (#28 jaari).
- ~~Frontend tests, integrations/MCP tests — 0~~ → ab PASS: FE 40
  vitest (5 files) + `test_mcp_stdio.py` 19 (2026-12-30).

**Proof:** test_voice_controls.py 32 + test_voice_phase23.py 12 +
test_whatsapp_flow.py 11 = 55 voice/WhatsApp tests green; baseline
full suite 375 passed (dobara chalaya, checkpoint results nahi maane).

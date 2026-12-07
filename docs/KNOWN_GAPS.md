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

## 1. 🟡 Scheduled workflows ab chalte hain — event triggers abhi nahi

**Kya hai:** Backend ke saath ek **workflow scheduler** chalta hai
(`app/core/scheduler.py`). `trigger_type = schedule` wali workflows apne aap
chalti hain — `{"daily_at": "09:00"}` (din mein ek baar) ya
`{"interval_minutes": 30}` (har N minute) ke hisaab se. Har run **audit-log**
hota hai, `run_count`/`last_run_at` update hota hai, aur **emergency stop**
sab rok deta hai. Workflows page se **Run now** se abhi bhi chala sakte hain.

**Kya nahi hai:** `trigger_type = event` (data change par chalna) abhi bhi
**implement nahi** — sirf `manual` aur `schedule` chalte hain.

**Asar:** Daily/interval automation kaam karta hai. Event-based automation
("jab bhi naya lead aaye kaam shuru karo") planned hai, running nahi.

**Kaise theek karein:** Mutation hooks (lead/task create) mein
`event` workflows ka scan — `scheduler.py` ka `tick()` hi dobara call karna
hai, sirf trigger-filters badalne hain.

---

## 2. 🟡 Rate limiting sirf in-process hai (Redis nahi)

**Kya hai:** Sliding-window rate limiter (`app/core/ratelimit.py`) — auth
endpoints par stricter budget, baaki API par normal. Tests mein iska kaam
verify kiya gaya hai.

**Kya nahi hai:** Buckets **sirf usi process ke andar** hain. `redis` package
`requirements.txt` mein hai aur config mein `redis_url` maujood hai, lekin
**Redis adapter implement nahi kiya**.

**Asar:** Single-process dev mein theek. **`--workers 2+` ya multiple
containers** par har apna counter rakhega → limit dobara se lag sakti hai
(dosa nahi, sirf kam strict).

**Kaise theek karein:** `ratelimit.py` mein Redis-backed bucket (INCR + EXPIRE
ya sorted-set sliding window), `REDIS_URL` set hone par auto-switch.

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

## 6. 🟡 Ollama install nahi — AI offline fallback par hai

**Kya hai:** Provider chain: **Ollama (default) → offline fallback**. Ollama
na mile to `OfflineFallbackProvider` chalta hai — platform **poora usable
rehta hai** (chat jawab deta hai, agents tools chalate hain, badges batate
hain ke `OFFLINE MODE` hai).

**Kya nahi hai:** Aapki machine par **Ollama installed nahi hai** (aur
download karne ke liye aapki permission chahiye). Isliye AI ke jawab
**rule-based/template wale** hain, **LLM-quality nahi**.

**Kaise chalayein:**
1. `https://ollama.com` se Ollama install karen (aap khud).
2. `ollama pull llama3.2:3b` (8 GB RAM ke liye chhota model — 3B best hai).
3. Backend restart karen. Health check `ai.ollama: true` dikha dega.

**Note:** Intel HD 520 (no GPU) par bhi 3B model CPU par chalta hai — slow
hoga (2–10 sec), lekin chalega.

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

## 8. 🔴 CI pipeline GitHub par run nahi hui

**Kya hai:** `.github/workflows/ci.yml` — backend pytest, frontend build,
desktop agent self-test (3 jobs).

**Kya nahi hai:** Repo par **koi git commit hi nahi hua** (abhi tak), aur
GitHub remote nahi bana. Isliye CI **kabhi execute nahi hui**.

**Kaise chalayein:** git user configure → commit → GitHub repo push → Actions
apne aap chalega.

---

## 9. 🟡 Desktop agent — server-side pairing end-to-end test nahi

**Kya hai:**
- `desktop/agent.py` **`--self-test` PASS** hai (73 apps detected, injection
  guard + approval gate verified).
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

## 10. 🟡 Redis optional hai — aur abhi bilkul unused

**Kya hai:** `redis` requirements mein, config mein `redis_url`.

**Kya nahi hai:** Koi bhi code Redis ko **actually use nahi karta** (na cache,
na queue, na rate-limit). Session store SQLite/DB mein hai.

**Asar:** Sab kuch chalta hai, lekin **multi-instance scale** par shared state
nahi hogi (rate-limit aur session ke liye).

---

## 11. 🟡 Production database PostgreSQL par migrate nahi kiya

**Kya hai:** SQLAlchemy models portable hain. `DATABASE_URL` badalne se
PostgreSQL lag jata hai. `infra/` mein Dockerfile bhi Postgres ke liye
taayar hain.

**Kya nahi hai:** **Aaj tak kabhi Postgres par run hi nahi kiya gaya** — sirf
SQLite (`data/jarvis_dev.db`) par development + tests. Migrations tool
(Alembic) **setup nahi**.

**Asar:** Schema changes ke liye abhi `create_all` hai — production data par
schema evolution risky hai.

**Kaise theek karein:** Alembic init → `alembic revision --autogenerate` →
`alembic upgrade head`. Phir CI mein migration check.

---

## 12. 🟡 Full i18n/RTL layout test nahi

**Kya hai:** Urdu (اردو) text kahin bhi toot-ta nahi, aur chat Urdu mein
jawab deta hai.

**Kya nahi hai:** **Poori UI par RTL (right-to-left) layout** apply nahi kiya
gaya. Urdu text dikh jata hai, lekin layout left-to-right hi rahega.

---

## 13. 🔴 Load/performance testing nahi hui

**Kya hai:** 79 automated tests (isolation, RBAC, MFA, billing honesty,
injection guard, rate-limit, scheduler, desktop actions) pass hote hain.

**Kya nahi hai:** **koi load test nahi** (Locust/k6), **koi benchmark nahi**.
Isliye "kitne users handle honge" ka koi measured jawab nahi hai —
**andaza nahi lagaya jayega**.

---

## 14. 🟡 Mobile app / desktop GUI nahi

**Kya hai:** Responsive web (chhote screen par sidebar collapse hota hai) +
Windows CLI desktop agent.

**Kya nahi hai:** Koi **native mobile app** nahi. Koi **desktop GUI client**
nahi (agent CLI hai). `_backup/` mein purani PNG files hain — woh **design
reference** hain, **kaam karta hua UI nahi**.

---

## Summary table

| # | Cheez | Status |
|---|---|---|
| 1 | Scheduled workflows auto-run | 🟡 Schedule works; event triggers not built |
| 2 | Redis-backed rate limiting | 🟡 In-process only |
| 3 | UI translation (English/Urdu/Roman Urdu) | 🟡 Chat only |
| 4 | Real payments (Stripe/JazzCash/Easypaisa) | ⚪ Needs credentials |
| 5 | Real outbound email | ⚪ Needs SMTP |
| 6 | LLM-quality AI (Ollama model) | 🟡 Offline fallback active |
| 7 | Docker images build | 🔴 Docker not installed |
| 8 | CI pipeline execution | 🟡 Committed; GitHub remote/Actions pending |
| 9 | Desktop agent pairing E2E | 🟡 Halves tested separately |
| 10 | Redis usage (cache/queue) | 🟡 Package only |
| 11 | PostgreSQL + Alembic migrations | 🟡 SQLite only, no Alembic |
| 12 | Full RTL layout | 🟡 Text works, layout LTR |
| 13 | Load/performance testing | 🔴 Not done |
| 14 | Mobile app / desktop GUI | 🔴 Not built |

**Sab se zaroori 3 cheezein** (agar aage badhana ho):
1. **Ollama install** → AI ka jawab foran behtar ho jayega (#6).
2. **SMTP set** → invites/emails asli mein jayenge (#5).
3. **Stripe credentials** → payments live ho jayenge (#4).

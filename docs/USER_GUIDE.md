# JARVIS X Enterprise — User Guide

> Ye guide har us cheez ke liye hai jo **aapko khud karni hai**. Har step
> simple Roman Urdu mein. Technical setup ke liye `README.md` dekhein.

---

## 1. Pehli baar — apna workspace banana

**Aap kya karte hain:**

1. Browser mein `http://localhost:3000` kholen (frontend chalne par).
2. **"Start free"** ya **"Create your workspace"** par click karen.
3. Ye bharin:
   - **Company / Organization name** — aapki company ka naam.
   - **Your full name** — aapka asal naam.
   - **Work email** — ek asli email (fake domain wala nahi chalega).
   - **Password** — kam se kam 8 characters, upper + lower + digit + symbol
     ka aik combo.
   - **Interface language** — English / Roman Urdu / اردو (Urdu), jo aapko
     pasand ho.
4. **"Create workspace free"** dabayen.

**Kya hota hai:**
- Aapki company ka aik **alag database boundary** ban jata hai (multi-tenant
  isolation) — koi doosri company aapka data nahi dekh sakti.
- Aap khud **Owner** ban jate hain (sab se oonchi role).
- **Free plan** automatically lag jata hai (3 seats, local AI, core modules).

**Agar account pehle se hai:** Login page par email + password daal kar
**Sign in** karen.

---

## 2. Login aur MFA (Two-Factor)

**Normal login:**
1. `/login` par email + password → **Sign in**.

**MFA lagana (recommended):**
1. **Security Center** (`/dashboard/security`) kholen.
2. **"Set up MFA"** par click karen.
3. Screen par jo **secret** aaye, use apne authenticator app mein daalen
   (Google Authenticator, Authy, 1Password — koi bhi).
4. App se mila **6-digit code** box mein daal kar **"Verify & enable"** dabayen.

**Ab se:** har login par woh 6-digit code bhi mangega. Code bhool jayen to
account lock nahi hota — bas code dobara generate karein.

**MFA hatana:** Security Center → **Disable MFA** → current TOTP code daalen.

---

## 3. Team member kaise add karen

**Aap kya karte hain:**

1. **Team** (`/dashboard/team`) kholen.
2. **"+ Invite member"** par click karen.
3. Email aur role chunein:
   - **viewer** — sirf dekh sakta hai (read-only).
   - **employee** — roz marra ka kaam (tasks, apni records, AI chat).
   - **manager** — approvals, team oversight, CRM/HR management.
   - **admin** — sab kuch + billing aur security.
   - **owner** — poora control (sirf aik owner khud hota hai).
4. **"Create invitation"** dabayen.

**Zaroori baatein:**
- Aap **apni role se oonchi ya barabar role** kisi ko nahi de sakte. (Rank
  limitation — authority kabhi leak nahi hoti.)
- Invitation ka **link** screen par aata hai. **Copy** karen aur member ko
  bhejen.
- SMTP configured na ho to **email khud nahi jata** — platform ye jhoot nahi
  bolta ke "sent". Link aap hi share karein.

**Role badalna:** Team table mein role ke dropdown se badlein.
**Member hatana:** Row par **Remove** → confirm karein.
  - Aap khud ko nahi hata sakte.
  - Aakhri **owner** ko nahi hata sakte (system rok deta hai).

---

## 4. Roz marra ka kaam

### Tasks & Projects — `/dashboard/tasks`
- **"+ New task"** → title, priority, due date, assignee.
- Status badlein: `todo → in progress → review → done`.
- Projects banaen aur tasks ko projects mein daalen.

### CRM — `/dashboard/crm`
- **Leads** (prospects) → **Customers** → **Deals** (pipeline stages).
- Har stage par deals move karen; pipeline value khud calculate hoti hai.

### HR — `/dashboard/hr`
- **Employees** — company roster, status, designation, department.
- **Leave** — leave requests ka approve/reject.
- **Candidates** — recruitment pipeline (applied → screening → interview →
  offer → hired/rejected).

### Finance — `/dashboard/finance`
- **Invoices** — banaen, `sent`, `paid`, `overdue` mark karen.
- **Quotations** — clients ko quote bhejen.
- Outstanding aur collected amount real records se nikalta hai.

### Inventory — `/dashboard/inventory`
- **Products** banaen: SKU, quantity, reorder level, unit price.
- Reorder level se neeche gir jaye to product **low stock** mark ho jata hai
  aur Command Center par dikhta hai.

### Documents — `/dashboard/documents`
- **Files** tab: koi bhi file upload karen. Har upload par **scan** chalta hai
  (executables, macros, active content block hote hain).
  - `clean` = safe. `blocked` = kisi wajah se accept nahi hua.
- **Meeting notes** tab: transcript paste karen → **"Generate summary"** →
  summary + action items (local compute, koi bahar nahi jata).

### Workflows — `/dashboard/workflows**
- Automation: **trigger** (manual / schedule / event) → **steps** → result.
- Steps JSON mein likhein, jaise:
  `{"steps":[{"agent":"finance","goal":"summarize overdue invoices"}]}`
- **Pause / Activate / Delete** ek click se.
- **Run now** — koi bhi workflow abhi foran chalayein (result usi waqt).

**Event workflow:** Trigger mein `event` chunein, phir lead create/update ya
task create/status-change select kar ke automatic run enable karein. Event
workflow har matching change par chalegi. Is waqt sirf ye chaar events hain.
Har run ab **durable queue** mein DB row ban kar save hota hai — server
restart/crash ke baad bhi apne aap dobara chalta hai, fail hone par retry
hote hain, aur zyada fail = Workflows page ki queue card par `dead` list mein
dikhte hain (`GET /work/job-queue`).

**Daily scheduler kaise set karein (apne aap kaam):**
1. **+ New workflow** → **Simple — apni zubaan mein** mode chunein.
2. Likhen **Jarvis ko kya karna hai** — misal `company overview dikhao`.
   (Agent chunna optional hai — warna platform khud chunta hai.)
3. Trigger mein **schedule** chunein:
   - **Daily at a fixed time** — misal `09:00` (server ke local time par).
   - **Every N minutes** — misal `60` (har ghanta).
4. **"Abhi se apne aap chalna shuru kar dein"** par tick lagayein → **Create**.
   - Bina tick ke workflow ban jati hai lekin **paused** rehti hai
     (card par **Activate** dabayen).
5. Har run **Approvals / Agents → Runs** mein nazar aata hai, aur audit-log
   mein `workflow.run` save hota hai.

**Zaroori baatein:**
- Scheduler backend ke saath chalta hai — backend band ho to scheduled runs
  uske dobara chalne par ho jate hain (daily time guzar chuka ho to ek baar
  chal jati hai).
- **Emergency active** ho to koi scheduled workflow nahi chalegi.
- Ek hi workflow dobara dobara ek saath nahi chalti (overlap protection).

---

## 5. Jarvis se baat karna (AI Chat)

**Aap kya karte hain:**
1. **Chat** (`/dashboard/chat`) kholen.
2. Apni zubaan mein likhen — English, اردو, ya **Roman Urdu** — Jarvis tees
   khud pehchan leta hai.
3. **Send ➤** (ya Enter dabayen; Shift+Enter = nayi line).

**Sawal ke misal:**
> "Meri company ki outstanding invoices batao"

**Kya hota hai:**
- Jarvis aik **plan** banata hai, phir **tools** chalata hai (jaise
  `company_overview`), aur real data se jawab deta hai.
- Screen par **provider badge** dikhta hai:
  - `OFFLINE MODE` = koi model server nahi mila, platform **local fallback**
    se jawab de raha hai (kaam rukta nahi).
  - `OLLAMA` = aapka local model chal raha hai.
- **Language badge** (`ROMAN UR`, `URDU`, `ENGLISH`) batata hai ke jawab kis
  zubaan mein hai.

**Approval gate (bahut zaroori):**
> Jarvis **kabhi** khud email nahi bhejta, delete nahi karta, payment nahi
> karta aur computer control nahi chalata. Aisi har cheez **Approvals
> Center** mein pending aa jati hai — **aap** approve ya reject karte hain.

**Agar jawab slow aaye:** Ollama ab installed hai (`qwen2.5:1.5b`), par
**pehla jawab ~20 sec** leta hai (model load hota hai) — CPU hai, GPU nahi.
Agar `OFFLINE MODE` badge dikhe to Ollama band hoga: `ollama serve` chalayen.

### Voice — bolen, Jarvis khud likh kar bhej de

**Aap kya karte hain:**
1. Chat page par neeche **🎤** dabayen.
2. Pehli baar browser mic ki **ijazat maangega** → **Allow** karen.
3. **Zubaan chunein** — `English` ya `اردو (Urdu)`.
4. Bolna shuru karen. Aapki awaz **live** box mein likhti jayegi.
5. Rukne par Jarvis **khud send** kar deta hai — alag se Send dabane ki
   zaroorat nahi. Ya beech mein **◼** dabayen (tab bhi bhej deta hai).

**Awaaz se jawab sunna:** Har jawab ke neeche **🔊 Sunen** — Windows ki
local voice use hoti hai (internet ki zaroorat nahi).

**Imandari se 3 baatein:**
- **Bolna Chrome ya Edge mein kaam karta hai** (Windows 10 par Edge pehle se
  maujood hai). Firefox mein sirf sunna chalta hai, bolna nahi.
- **Sunne ki service online hai** — Chrome Google ko, Edge Microsoft ko awaz
  bhejta hai. Iske liye koi paid API key nahi chahiye, lekin awaz aap ke
  computer par process **nahi** hoti.
- **"Roman Urdu" bolna = English mein recognize hoga.** Urdu ke liye `اردو`
  chunein to sahi likhega; English chunein to Roman-Urdu accent par angrezi
  lafz likhega (accuracy kam hoti hai).

### Hey Jarvis — laptop khulta hi Jarvis bolne lagta hai (desktop listener)

Ye **browser se alag** cheez hai: ek chhoti si background service jo Windows
login par apne aap chalu ho jati hai aur **mic band kiye baghair** sunti rehti
hai. Aapko page kholna nahi parta.

**Aap kya karte hain (sirf ek dafa):**
1. Terminal mein (venv wale Python se):
   `python desktop\voice.py --self-test`
   → Saari 6 cheezein `OK` aani chahiye (config, server, wake model, mic,
   transcribe, speak).
2. Sunne ke liye:
   `python desktop\voice.py`
   Ya phir: `python desktop\agent.py --voice`
3. Ab bolen **"Hey Jarvis"** → ek **beep** hogi → apna hukum bolen → Jarvis
   **bol kar jawab** dega.
4. `--install-autostart` kar chuke hain to ye **har Windows login par apne aap**
   shuru ho jata hai (Startup entry `JarvisXAgent.bat` dono ko start karti hai).

**Zubaan:** default `voice_config.json` ki `stt_language` (ab `en-IN`,
South Asian accent ke liye behtar) ya CLI `--lang ur-PK` (Urdu speech).
Roz ki setting: Startup entry mein `--lang` likha hota hai — badalna ho to
`python desktop\agent.py --install-autostart` dobara chalayen.

**Imandari se — 4 baatein:**
- **"Hey Jarvis" sunna bilkul local hai** (openWakeWord + ONNX). Kuch bhi
  internet par nahi jata jab tak wake word na sunayi de.
- **Aapka hukum sunna (transcription) free Google service par hai** — iske liye
  internet chahiye aur **awaz internet par jati hai**. Koi API key nahi chahiye.
- **Roman Urdu free mein transcribe nahi hota** — bolen English ya Urdu
  (`--lang ur-PK`). Roman Urdu type karna chat page par hamesha chalta hai.
- **Server (backend) ON hona zaroori hai**, warna Jarvis jawab nahi de sakta.
  Agar mic kisi aur app mein busy ho to 5 second baad khud try karta hai.

**Debug:**
- Listener ka log (pythonw mein console nahi hota):
  `%LOCALAPPDATA%\JarvisX\voice.log`
- **Wake settings:** `%LOCALAPPDATA%\JarvisX\voice_config.json` —
  `wake_threshold` (0.15, pehle 0.25), `wake_need` (1, pehle 2),
  `stt_language` (en-IN), `ptt_hotkey` (f8). File edit karke listener
  restart karein; CLI `--threshold 0.4` / `--patience 2` ek run ke liye
  override karta hai.
- **Wake nahi pakda?** Soft-wake fail par audio clip
  `%LOCALAPPDATA%\JarvisX\debug_clips\` me save hoti hai (last 20) —
  clip sun kar pata chalta hai: accent, background speech, ya mic quiet.
- **Bagair wake word ke test:** `F8` (ya `Ctrl+Alt+T`) dabayein — agla
  command seedha record hota hai.
- Sirf ek dafa test karna ho: `python desktop\voice.py --once`
- Sab kuch check: `python desktop\voice.py --self-test` (ab `wake
  settings` line bhi — threshold/need/stt/ptt).

---

## 6. Approvals Center — `/dashboard/approvals`

**Aap kya karte hain:**
1. Pending approval par **Approve** ya **Reject** dabayen.
2. Approve → action asli mein chalta hai. Reject → cancel, audit log mein
   record ho jata hai.

Yahan ye cheezein aati hain: emails, deletions, payments, computer-control
commands. Koi bhi sensitive action **bina aapki ijazat** nahi chal sakta.

---

## 7. Agents & Runs — `/dashboard/agents`

- **Start a run:** goal likhen (jaise *"Create a task to call the supplier
  tomorrow"*), agent chunein, **▶ Run agent**.
- **Run history:** har run ka status, steps aur result.
- **Specialist catalog:** 10 specialist agents (research, finance, HR, CRM,
  marketing, support, documents, security, computer control, HR ops).
- **🛑 Emergency stop:** ek click se **poore organization** ke saare agent
  runs ruk jate hain. Wajah audit log mein likhi jati hai. Wapas chalane ke
  liye **▶ Resume agents**.

---

## 8. Security Center — `/dashboard/security)

Yahan aapki **asli security posture** dikhti hai (real data se):
- **MFA coverage** — kitne members protected hain.
- **Active sessions** — kitne log abhi logged in hain.
- **Audit events (7d)** — pichlay hafte kitni activities record hui.
- **Failed logins (7d)** — brute-force ka shak ho to yahan dikhega.
- **Recommendations** — system khud mashwara deta hai (jaise "enable MFA").
- **Audit log** — kaunsi action, kab, kisne, kis entity par. Filter karen
  (action, actor).

---

## 9. Billing & Plans — `/dashboard/billing)

- **Plans tab** — Free / Starter / Pro / Business / Enterprise ki limits aur
  features.
- **Usage tab** — aap is period mein kitna use kar chuke hain (seats, AI
  tokens, agent runs, storage) aur kitna bacha hai.
- **Tickets tab** — support ticket kholen aur replies dekhen.
- **Licenses tab** — on-prem/desktop distribution ke liye **signed license**
  issue karen (HMAC signature ke saath).

**Payment ke baare mein sach:**
- Payments sirf **real providers** se hote hain: **Stripe, JazzCash, Easypaisa**.
- Credentials set na hon to platform **`not_configured`** dikhata hai —
  **kabhi fake success nahi dikhata**.
- Iska matlab: aap pehle official credentials set karein (`README.md` /
  `.env.example`), phir checkout kaam karega.

---

## 10. Integrations — `/dashboard/integrations)

- Email, CRM, accounting, storage waghera ke **official OAuth** connections.
- **Connect** dabayen → aap official consent page par jate hain (koi fake
  flow nahi).
- Credentials set na hon to **"Needs env: ...`** likha aata hai — kaunsi
  variable chahiye, wohi likhi hoti hai.
- **Webhooks:** apne systems ko signed events bhejen (signing secret ek dafa
  dikhta hai — copy karke safe jagah rakhen).
- **MCP servers:** Jarvis agents ko extra tools dene ke liye register karen.

---

## 11. Settings — `/dashboard/settings)

- **Organization profile** — naam, industry, country, default locale badlein.
- **Windows desktop agent:**
  1. **"Issue pairing token"** (admin/owner) → token screen par (ek dafa).
  2. Copy karen.
  3. Apne PC par chalayen:
     `python desktop\agent.py --pair --server http://localhost:8000`
  4. Jab token maange, paste karen.
  - Phir bhi: har computer-control action ko **aap approve** karte hain.
  - Emergency stop se dispatch foran ruk jata hai.

**Agent kya-kar sakta hai (laptop control):**
| Action | Kya karta hai | Default policy |
|---|---|---|
| `system_info`, `list_apps` | PC ki maloomat, installed apps | allow |
| `list_dir`, `search_files` | Folder ki listing, file dhoondhna | allow |
| `preview_organize_files` | Top-level files ke type-based folders ka preview; koi move nahi | allow |
| `organize_files` | Top-level files ko extension ke hisaab se folders mein move; hidden files/folders untouched, overwrite nahi | ask |
| `open_app`, `open_file`, `open_url` | App/file/website kholna | ask |
| `read_file`, `screenshot` | File parhna, screen shot | ask |
| `create_folder`, `move_file`, `copy_file` | Folder banana, file move/copy | ask |
| `close_app`, `type_text` | Band karna, type karna | close=ask, type=**deny** |
| `list_windows` | Visible windows ki listing (title / process / pid) | allow |
| `focus_window`, `minimize_window`, `maximize_window`, `close_window` | Window focus/min/max/close — title substring match; multiple match par action nahi (candidates milte hain) | ask |
| `delete_file`, `run_command` | Delete ya koi command chalana | **deny** (opt-in) |

- **ask** = har baar server approval + aapki local "Allow?" haan chahiye.
- **deny** = kabhi nahi chalta — sirf aap `agent.json` ki policy badal kar
  (aur server approval le kar) enable kar sakte hain.
- `agent.json` mein saved local policy ab waqai apply hoti hai. `allow` sirf
  local prompt skip karta hai; server approval phir bhi lazmi hai. Local "No"
  ya `deny` ka faisla server par rejected aur audit-log mein record hota hai.
- File actions sirf **user folders** (home, OneDrive, Documents) tak mehdood
  hain — `C:\Windows` jaisi jagah par rejected ho jate hain.
- Har action `LOCALAPPDATA\JarvisX\agent.log` mein audit hota hai.

**Agent khud start ho (laptop sambhalne ke liye):**
1. Paired hone ke baad chalayen:
   `python desktop\agent.py --install-autostart`
2. Ye `%APPDATA%\...\Startup\JarvisXAgent.bat` bana deta hai — **admin rights
   ki zaroorat nahi**, aur har Windows login par **dono cheezein** apne aap
   chalti hain: (a) desktop agent, aur (b) **"Hey Jarvis" voice listener**.
3. Check karna ho to: `python desktop\agent.py --status`
4. Wapas hatana ho: `python desktop\agent.py --uninstall-autostart`

> **Zaroori:** Laptop control server par **`COMPUTER_USE_ENABLED=true`** ke
> baghair OFF rehta hai (safety default). Local `backend/.env` mein ye likha
> hona chahiye aur backend restart hona chahiye.
>
> **Voice listener chalane ke liye Python venv use karen**
> (`backend\.venv\Scripts\python.exe`) — usi mein mic/wake-word packages
> installed hain. Aur backend (port 8000) on hona chahiye.
- **About** — aapka account, organization, role, MFA status.

---

## 12. Jald jawab dene wale sawalat

**Q: Password bhool gaya?**
A: Login page → password reset (SMTP set ho to email jayega). SMTP na ho to
admin aapki role change/reset kar sakta hai (Team page).

**Q: Data doosri company ko dikh raha hai?**
A: Nahi. Har query organization ke boundary ke andar hi chalti hai. Aap khud
test kar sakte hain: doosre account se aapki record 404 milti hai.

**Q: Jarvis ne ghalat kaam kar diya?**
A: Sensitive actions approval ke bina chalte hi nahi. Aur har run ka pura
step-by-step record **Agents → Run history** aur **Audit log** mein hai.

**Q: AI slow hai / jawab nahi aa raha?**
A: Ollama install karen (`README.md`). Uske baghair bhi platform chalta hai
(offline fallback) — bas jawab generic honge.

**Q: Kitna kharcha aayega?**
A: Free plan $0. Paid plans sirf tab jab aap upgrade karein — aur payment
sirf real provider ke through.

---

## 13. Emergency — sab kuch rokna hai

1. **Agents & Runs** → **🛑 Emergency stop** → wajah likhen.
2. Saare agent runs foran ruk jate hain (organization-wide).
3. Audit log mein record ho jata hai.
4. Wapas chalane ke liye **▶ Resume agents**.

---

## Kahan madad milegi

| Cheez | File |
|---|---|
| Setup & architecture | `README.md`, `docs/ARCHITECTURE.md` |
| Phase 1 inspection | `docs/PHASE1_INSPECTION.md` |
| **Kya abhi poora nahi hai** | `docs/KNOWN_GAPS.md` |
| Environment variables | `.env.example` |

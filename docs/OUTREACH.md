# Client Finder + Outreach — leads → AI proposal → approval → email

> Jarvis naye clients dhundhta hai, unhe CRM me daalta hai, AI proposal
> likhta hai — **email hamesha approval ke baad jati hai**. Keys missing
  hon to search honest `not_configured` deta hai — **kabhi bane-banaye
  fake leads nahi**.

## Flow

1. **Find** — Dashboard → *Client Finder*:
   - Free text (misal: `software house`, `cafes in Karachi`) → **Google
     Places** se businesses (naam, phone, website, address).
   - Domain (misal: `example.com`) → **Hunter.io** se us domain ke work
     emails.
   - Places results ko Hunter se **email enrich** bhi kiya jata hai (jab
     dono keys hon).
2. **Import** — results me se jo chune unhe *Import selected* → CRM
   **Leads** (email se dedupe: duplicate skip, honest count).
3. **Draft** — lead + offer + language (English / Roman Urdu) do → AI
   proposal (subject + body) likhta hai. Draft **edit kar sakte ho**.
4. **Send** → `send_email` **approval** ban jati hai. Approvals Center me
   manzoori ke baad hi SMTP se asli email jati hai (SMTP na ho to outbox
   me `not_sent_no_smtp` — fake "sent" kabhi nahi).
5. **Follow-up** — reminder task (1/2/3/7/14 din baad) Tasks system me ban
   jata hai, due date ke saath.

## Credentials (backend/.env) — sab free tier

| Key | Kaise milta hai | Free limit |
|-----|-----------------|------------|
| `GOOGLE_PLACES_API_KEY` | [cloud.google.com](https://cloud.google.com) → project → **Places API (New)** → API key | har month free credit |
| `HUNTER_API_KEY` | [hunter.io](https://hunter.io) → free plan → API key | **50 searches/month** |
| SMTP (`SMTP_*`) | Gmail app password (2FA on karke) | free |

- Keys ke bagair bhi **import → draft → approval → follow-up** poora chalta
  hai (apne CRM ke leads par) — sirf automated **search** disabled rehta hai.
- `.env` me daal kar **backend restart** karein; status page par banner
  dikhta hai.

## Permissions

- `crm.view` — find + draft dekhna (employee+)
- `crm.lead.manage` — import + send request (manager+)
- `task.create` — follow-up reminder
- `approval.decide` — email manzoori (manager+)

## Voice / agent se

> *"Clients dhundo software house Karachi me"* → `find_clients` tool

Status seedha bolta hai: *"Google Places ki key set nahi hai — backend/.env
me GOOGLE_PLACES_API_KEY daalein"* (ya asli results, jab key ho).

## API

| Endpoint | Kaam |
|----------|------|
| `GET /api/v1/outreach/status` | provider keys ka honest status |
| `POST /api/v1/outreach/find` | search (query/location/limit) |
| `POST /api/v1/outreach/import` | candidates → CRM leads (dedupe) |
| `POST /api/v1/outreach/draft` | AI proposal (subject/body) — draft only |
| `POST /api/v1/outreach/send` | approval-gated email request |
| `POST /api/v1/outreach/followup` | reminder task (days) |

## Tests

`backend/tests/test_grow.py` — 13 outreach tests (key honesty, search
`not_configured`, import dedupe, draft fallback, approval gate, follow-up
task, cross-org isolation) + 7 scheduler/analytics + 6 finder unit tests.

## Known limits

- Google Places sirf business details deta hai — **email nahi**; email ke
  liye domain + Hunter chahiye (ya lead khud CRM me daalein).
- Follow-up abhi **reminder task** hai — automatic re-email workflow
  (`docs/KNOWN_GAPS.md` #22) baad me.
- Email open/click tracking nahi (SMTP simple send tak).

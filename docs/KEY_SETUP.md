# KEY SETUP — Jarvis X (kaunsi key kahan se banti hai)

> **Rules (non-negotiable):** keys SIRF `backend/.env` me jaati hain — kabhi
> chat/logs/commits me nahi. Har key ke baad `backend` service restart.
> Status vocabulary: jo key set ho gayi us feature ka status `PASS`,
> warna honest `not_configured` (aaj ke inventory jaisa hi).

Current honest status (2026-12-21): neeche ki SARI keys `not_configured` hain.
Desktop voice/YouTube/WhatsApp-desktop flow BINA in keys ke chalta hai
(sirf backend integrations/billing/AI-cloud ko chahiye).

---

## Priority 1 — AI cloud (backend `DEFAULT_AI_PROVIDER` ko enable karta hai)

| .env key | Kahan se banayein | Kaise verify |
|---|---|---|
| `OPENAI_API_KEY` | https://platform.openai.com/api-keys → Create new secret key | `backend/.env` me daalein → dashboard AI test |
| `ANTHROPIC_API_KEY` | https://console.anthropic.com/settings/keys → Create Key | idem |
| `GEMINI_API_KEY` (optional) | https://aistudio.google.com/apikey → Create API key | idem |

Note: abhi `DEFAULT_AI_PROVIDER=offline` hai — offline chalta rehta hai;
keys sirf cloud AI options enable karti hain.

## Priority 2 — WhatsApp Cloud API (backend integration, #28)

| .env key | Kahan se banayein |
|---|---|
| `WHATSAPP_ACCESS_TOKEN` | https://developers.facebook.com → Create App (type: Business) → Add product **WhatsApp** → API Setup → **Permanent access token** (System user se banao taaki expire na ho) |
| `WHATSAPP_PHONE_NUMBER_ID` | Usi WhatsApp → API Setup → **Phone number ID** |

Verify: `POST /v1/<PHONE_NUMBER_ID>/messages` test curl se 200.
Note: yeh BACKEND (Cloud API) integration hai — desktop voice WhatsApp
flow (Phase 3) in keys ke BINA kaam karta hai.

## Priority 3 — Email (SMTP)

| .env key | Kahan se banayein |
|---|---|
| `SMTP_HOST` / `SMTP_PORT` | Gmail: `smtp.gmail.com` / `587` (Gmail me **App Password** zaroori — Google Account → 2-Step Verification → App passwords). Ya Brevo (brevo.com, free tier): `smtp-relay.brevo.com` / `587` |
| `SMTP_USER` / `SMTP_PASSWORD` | Apna email + app password |
| `SMTP_FROM` | Wahi email jisse send karna hai |

## Priority 4 — Payments

| .env key | Kahan se banayein |
|---|---|
| `STRIPE_SECRET_KEY` | https://dashboard.stripe.com/test/apikeys (test mode default) |
| `STRIPE_WEBHOOK_SECRET` | Dashboard → Developers → Webhooks → endpoint add → signing secret (`whsec_...`) |
| `STRIPE_PRICE_ID_STARTER/PRO/BUSINESS` | Dashboard → Products → har plan ka Price ID (`price_...`) |
| `JAZZCASH_MERCHANT_ID`, `JAZZCASH_PASSWORD`, `JAZZCASH_INTEGRATOR_ID` | https://merchantportal.jazzcash.com.pk → Merchant account (Pakistan cards) |
| `EASYPAISA_MERCHANT_ID`, `EASYPAISA_PASSWORD` | https://easypaisa.com.pk → Merchant/Easypaisa for Business |

## Priority 5 — Login / Maps / Enrichment

| .env key | Kahan se banayein |
|---|---|
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | https://console.cloud.google.com → APIs & Services → Credentials → **OAuth client ID (Web)** → Authorized redirect URI: `https://<aapka-domain>/api/v1/auth/google/callback` (local: `http://localhost:8000/...`) |
| `GOOGLE_PLACES_API_KEY` | Same console → Enable **Places API** → Credentials → API key (restrict: Places API only) |
| `HUNTER_API_KEY` | https://hunter.io/api-keys (email finder) |
| `MS_CLIENT_ID` / `MS_CLIENT_SECRET` (optional) | https://portal.azure.com → App registrations |
| `SLACK_CLIENT_ID` / `SLACK_CLIENT_SECRET` (optional) | https://api.slack.com/apps → Create New App |

## Priority 6 — Social posting

| .env key | Kahan se banayein |
|---|---|
| `FACEBOOK_PAGE_ID`, `FACEBOOK_PAGE_TOKEN` | https://developers.facebook.com → Graph API Explorer → Page access token |
| `INSTAGRAM_USER_ID`, `INSTAGRAM_ACCESS_TOKEN` | Same app → Instagram Graph API product |
| `X_BEARER_TOKEN` | https://developer.x.com → App → Keys and tokens → Bearer token |
| `LINKEDIN_ACCESS_TOKEN`, `LINKEDIN_AUTHOR_URN` | https://developer.linkedin.com → OAuth 2.1 (w_member_social scope) |

## Priority 7 — Commerce / Trading

| .env key | Kahan se banayein |
|---|---|
| `SHOPIFY_STORE_DOMAIN` | `<store>.myshopify.com` |
| `SHOPIFY_ADMIN_TOKEN` | Shopify admin → Settings → Apps → Develop apps → custom app → Admin API access token (`shpat_...`) |
| `SHOPIFY_API_KEY` | Usi custom app ka API key |
| `BROKER_API_KEY`, `BROKER_API_SECRET` | Aapke trading broker ke portal se (jo bhi broker `TRADING_DATA_PROVIDER` me use karna hai) |

---

## Install ke baad (har key group)

1. `backend/.env` me key name = value (double quotes optional)
2. Backend restart (uvicorn)
3. Dashboard/feature page par status check — `not_configured` → `PASS`
4. Commit SIRF `.env.example` (agar naya key name add hua) — `.env` KABHI commit nahi

## Abhi ke liye zaroori nahi (honest)

- Desktop voice (Phase 2), YouTube control, WhatsApp desktop flow
  (Phase 3) — SAB BINA KEYS ke PASS hain (398 tests).

# WhatsApp Messaging — JARVIS X

> **Official Meta WhatsApp Business Cloud API.** Keys nahi hain to
> **honestly `not_configured`** — Jarvis message ka jawab deta hai ke
> *"nahi gaya, keys missing hain"*, **kabhi fake "sent" nahi bolta.**

---

## Kya bana hai

| Area | Detail |
|---|---|
| **Module** | `app/modules/whatsapp/` — `status()`, `send_message()` (Cloud API, honest delivery status) |
| **Agent tool** | `whatsapp_send` — voice/chat: *"whatsapp pe Ali ko message karo …"* |
| **Approval gate** | Message **approval ke baghar kabhi nahi jaata** (Approvals Center → Approved → tabhi send) |
| **CRM resolution** | Naam diya ho to CRM lead ka saved number use hota hai — **number khud nahi invent hota**; na mile to honest `need_phone` jawab |
| **1-second voice reply** | Keys missing / phone missing / approval pending — teeno ka **instant** (bina LLM) jawab en + roman_ur me |
| **Status UI** | Dashboard → Client Finder → "WhatsApp (messages)" badge (exact key hint ke saath) |
| **Desktop voice** | Sirf *"WhatsApp on karo"* (bina message intent) → desktop app kholta hai (local, 0 sec) |
| **Tests** | `tests/test_whatsapp.py` (15) — routing, approval, honesty, voice replies |

---

## Setup (apni Meta account se)

1. [developers.facebook.com](https://developers.facebook.com) → apna
   app banao → **WhatsApp > API setup** product add karo.
2. **To** number (Meta ka test number ya apna business number) verify karo.
3. **Permanent access token** banao (System User → Generate token,
   scopes: `whatsapp_business_messaging`) — temporary token 24h me
   expire hota hai.
4. **Phone number id** usi page se copy karo.
5. `backend/.env`:

```env
WHATSAPP_ACCESS_TOKEN=EAAG...
WHATSAPP_PHONE_NUMBER_ID=111222333444
# WHATSAPP_API_VERSION=v21.0   # optional
```

6. Backend restart → Client Finder page par badge **Ready** ho jayega.

> **Note:** Cloud API **free tier** har mahine 1,000 service conversations
> deta hai (Meta pricing check karein). Marketing templates ke liye
> alag (pre-approved) template chahiye — abhi sirf **utility/text**
> session messages bhejte hain.

---

## Kaise chalta hai (flow)

```
User (voice/chat): "whatsapp pe Ali ko message karo kya haal hai"
        │
        ├─ heuristic rule → whatsapp_send tool (~0 LLM)
        │     ├─ keys nahi  → instant: "message nahi gaya — keys missing"
        │     ├─ naam/CRM   → CRM ka saved number
        │     ├─ number na mile → instant: "need_phone (+923...)"
        │     └─ keys hain  → approval request (bell 🔔 + Approvals Center)
        │
        └─ Aap approve karo → Cloud API call → whatsapp_sent (message id)
                              ya honest whatsapp_send_failed (API error)
```

- **Reject** kiya to kuch nahi jaata (audit trail rehti hai).
- Approval ke baad API error aaye to `whatsapp_send_failed: <reason>`
  likha jata hai — **kabhi "sent" fake nahi**.

---

## Known gaps

- **Session window:** Cloud API me user ke message ke 24h ke baad sirf
  **template messages** bhej sakte hain (Meta rule) — abhi plain text.
- **Media (image/PDF) nahi** — sirf text.
- **Group messages nahi** — sirf 1:1 numbers.
- **Chat history/read receipts nahi** — sirf outbound send.
- Contact book sirf CRM leads se — WhatsApp ke apne contacts sync
  nahi hote.
- Webhook (incoming messages) nahi — abhi one-way outbound.

---

## Verify

```bash
# status (keys ke baghair — honest):
curl http://localhost:8000/api/v1/outreach/status
# → "whatsapp": {"configured": false, "status": "not_configured", "hint": "Set WHATSAPP_ACCESS_TOKEN ..."}

# tests:
cd backend && .venv\Scripts\python.exe -m pytest tests/test_whatsapp.py -q
# → 15 passed
```

Voice se: *"whatsapp pe Ali ko message karo kya haal hai"* — keys na
hon to **1 second me** jawab aayega ke message nahi gaya aur kya karna
hai.

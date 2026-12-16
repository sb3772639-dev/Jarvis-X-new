# Shopify Integration — JARVIS X

> **Official Admin API `2024-10`**, token auth. Keys nahi hain to **sab
> kuch honestly `not_configured`** — koi fake orders/products/inventory
> kabhi nahi dikhta.

---

## Kya bana hai

| Area | Detail |
|---|---|
| **Client** | `app/modules/shopify/__init__.py` — `status()`, `admin_call()`, `list_products`, `list_orders`, `update_product`, `inventory_levels`, `sales_report` |
| **API (6)** | `/api/v1/dropship/shopify/products`, `products/{id}` (PATCH), `orders`, `inventory`, `sales-report`, `status` |
| **Frontend** | Dashboard → Dropshipping → **Shopify** tab (status badge + data buttons) |
| **Tests** | `test_dropship.py` me 2 shopify test (not_configured honesty + audit) |

---

## Setup (apni key apne account se)

1. Shopify admin → **Settings → Apps → Develop apps** → naya custom app
   banao.
2. **Admin API scopes** select karo (minimum):
   `read_products, write_products, read_orders, read_inventory`
3. **Install app** → copy **Admin API access token** (starts with `shpat_`).
4. `backend/.env` mein:

```env
SHOPIFY_STORE_DOMAIN=your-store.myshopify.com
SHOPIFY_ADMIN_TOKEN=shpat_xxxxxxxxxxxxxxxx
```

5. Backend restart → Dashboard → Dropshipping → Shopify tab me status
   `configured` ho jayega, phir Products/Orders/Inventory/Sales report
   buttons **asli store data** dikhayenge.

---

## Honesty behavior (keys ke baghair)

| Endpoint | Response |
|---|---|
| `GET /dropship/shopify/products` | `{"status": "not_configured", "configured": false, "hint": "SHOPIFY_STORE_DOMAIN ... "}` |
| `GET .../orders`, `.../inventory`, `.../sales-report` | same — exact `.env` key name hint ke saath |
| `PATCH .../products/{id}` | `not_configured` + **audit log** me attempt record |

- `status` endpoint hamesha batata hai: `configured` / `not_configured`
  + kaunsi key missing hai.
- Keys milne par bhi **har write operation audit-log** me rehta hai.

---

## Safety

- Token backend `.env` me rehta hai — frontend ko kabhi nahi bheja jata.
- API errors me token/raw response **log me redact** hota hai.
- Shopify se koi order **khud fulfill/refund nahi** hota — sirf read
  (+ product price update jo `dropship.manage` permission ke saath hai).
- Dropship order guards (fulfillment confirm / refund flow) Shopify
  sync par bhi laagu hain.

---

## Known gaps

- **Webhooks** (order paid, inventory low) abhi nahi — polling style
  manual refresh.
- **Multi-store** support nahi — ek store per deployment.
- OAuth (per-user granular scopes) nahi — custom app permanent token.
- Product push ab **scheduler me** hai (`automation.py::shopify_sync`):
  sirf `selected` products, sirf keys hone par, aur listing hamesha
  **`draft`** hoti hai — kabhi auto-publish nahi, owner review karta hai.
  Pending-order pull bhi isi tick me hai (pulled orders `shipped` tak
  jaate hain, `fulfilled` kabhi nahi — spec §10 human confirmation).
  Keys ke bina: zero network work + honest `not_configured`.

---

## Verify

```bash
# backend ke saath (keys ke baghair — honest response):
curl http://localhost:8000/api/v1/dropship/shopify/status
# → {"status": "not_configured", "hint": "SHOPIFY_STORE_DOMAIN ..."}
```

Tests: `pytest tests/test_dropship.py -q` → shopify honesty tests PASS.

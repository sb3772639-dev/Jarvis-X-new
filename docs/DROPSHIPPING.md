# Dropshipping Department — JARVIS X

> **Zero-cost research + transparent margins + honest orders.** Research
> data **demo-labeled** hai (DummyJSON free catalog) — demand/live sales
> claim **kabhi nahi** hota.

---

## Kya bana hai

| Area | Detail |
|---|---|
| **Tables (4)** | `drop_products`, `drop_suppliers`, `drop_orders`, `drop_research_queries` |
| **API (24)** | `/api/v1/dropship/...` — research (+ auto-refresh toggle), margin, products CRUD + **PATCH edit** + **CSV import** + **inventory link**, suppliers + verify + **CSV import**, orders + transitions, shopify proxies |
| **Engine** | `app/modules/dropship/` — `margin_snapshot()` (explicit inputs se computed), `research_products()` (DummyJSON, labeled), **`csv_import.py`** (bulk CSV, dry-run + per-line errors), **`automation.py`** (scheduler: research refresh 24h / Shopify sync keys-gated / daily order digest — EmergencyStop-aware) |
| **Frontend** | Dashboard → **Dropshipping** (5 tabs: Research / Products / Suppliers / Orders / Shopify) |
| **Agent** | Voice/chat: *"dropship status"* → `dropship_status` tool + instant reply |
| **Permissions** | `dropship.view` (employee+), `dropship.manage` (manager+) |
| **Tests** | `tests/test_dropship.py` (12) + voice tests — sab PASS |

---

## Margin math (honesty rule)

Margin **hamesha explicit inputs se compute** hota hai — koi guessed
number nahi:

```
platform_fee = price × fee_pct / 100
profit       = price − unit_cost − shipping − platform_fee − ads_cost
margin_pct   = profit / price × 100
```

- Har product par `margin_source: "computed"` likha hota hai.
- **50%+ target** flag: `meets_50_target` (calculator + product list).
- UI me profit/margin seedha table me — koi "estimated earnings" nahi.

---

## Research honesty

- Provider: **DummyJSON** free demo catalog → `provider: "dummyjson_demo"`.
- **Har result par `source: "demo"`** badge — ye asli demand data NAHI hai.
- Provider down ho to `status: "unavailable"` + static **niche ideas**
  (joke asli results dikhawe me na aayein).
- Har research run `drop_research_queries` me history me save hota hai
  (provider + result_count + note ke saath).

---

## Order state machine (guards)

```
pending → ordered_from_supplier → shipped → fulfilled
   ↘ cancelled                    ↘ refund_requested → refunded
```

- **`fulfilled` ke liye `fulfillment_confirmed=true` zaroori hai** —
  supplier ne bheja/delivery confirm kiye bagair order fulfilled nahi
  hota (422 + exact hint).
- **`refunded` sirf `refund_requested` ke baad** (422 otherwise) — pehle
  refund maanga jata hai, phir mark hota hai.
- Har transition **audit-log** me record hota hai.
- Suppliers default `not_verified` → sirf **manual human verify**
  (`verified_manually`) — koi auto "trusted supplier" claim nahi.

---

## Kaise use karein

1. Dashboard → **Dropshipping** → **Research** tab me query daalo
   (demo-labeled results + margin calculator).
2. Pasand aaya to **Products** tab me save karo (margin auto-computed).
3. **Suppliers** tab me supplier add karo → khud verify karo (call/sample).
4. **Orders** tab me manual order banao → `→ next` button se state
   aage badhao (fulfilled par confirmation dialog).

---

## Known gaps (imandari se)

- **Demand data demo hai** — DummyJSON real market demand nahi hai.
  Asli Amazon/Google Trends research ke liye paid API chahiye (budget
  constraint — koi key nahi invent hui).
- **Supplier auto-verification nahi** — sirf manual. Dropshipping
  directories (AliExpress API waghera) integration pending keys.
- **Auto order placement supplier ko** nahi — manual order + tracking
  number. Supplier API mil to automate ho sakta hai.
- Shopify live data ke liye keys chahiye → **SHOPIFY.md** dekhein.

---

## Tests

```bash
cd backend
.venv\Scripts\python.exe -m pytest tests/test_dropship.py -q
```

Expected: **12 passed**.

# Trading Department — JARVIS X

> **Paper-first, honesty-first.** Live trading **hamesha owner approval +
> broker key** ke baad hi unlock hota hai. Koi fill/price/predictions
> kabhi fabricate nahi hoti.

---

## Kya bana hai

| Area | Detail |
|---|---|
| **Tables (8)** | `trading_accounts`, `trading_risk_limits`, `trading_strategies`, `trading_signals`, `trading_orders`, `trading_positions`, `trading_journals`, `market_candles` |
| **API (16)** | `/api/v1/trading/...` — status, accounts, risk, strategies + backtest, signals, orders + authorize, positions + close, performance, candles, journals |
| **Engine** | `app/modules/trading/` — EMA/RSI signal evaluation, order checks, paper execution, position monitor, backtest |
| **Scheduler** | `monitor_positions()` har 60s tick me — open position ko stop/target par auto-close karta hai (emergency-stop orgs skip) |
| **Frontend** | Dashboard → **Trading** (6 tabs: Dashboard / Risk / Strategies / Signals / Orders / Journal) |
| **Agent** | Voice/chat: *"trading status bolo"* → `trading_status` tool + 1-second instant reply (LLM round-trip nahi) |
| **Permissions** | `trading.view` (employee+), `trading.manage` (manager+) |
| **Tests** | `tests/test_trading.py` (22) + voice reply tests — sab PASS |

---

## Safety rules (code-enforced)

1. **Default mode = `paper`.** Live order tabhi jaata hai jab
   `live_trading_enabled` ho **aur** owner ne `authorize` kiya ho.
2. **Live ke liye `BROKER_API_KEY` chahiye** — key khaali ho to order
   honestly `rejected` / `BLOCKED` hota hai with exact hint. **Kabhi fake
   fill nahi.**
3. **Risk limits** (`trading_risk_limits`): max risk/trade, max daily loss,
   max drawdown %, max open positions. Limit cross → order reject +
   **sticky halt**. Halt hatane ke liye admin/owner + `confirm=true`.
4. **Risk caps (D2):**
   - `max_consecutive_losses` (default 3) — loss streak → **sticky halt**.
   - `max_daily_trades` (default 10) — aaj ke orders ka cap; rejected
     order cap consume **nahi** karta; reset har naye din (lazy, gate me).
   - `min_risk_reward` (default 1.0) — signal isse neeche R:R ho to
     entry `no_signal` (honest reason) hoti hai.
   - `blackout_start/end` (HH:MM UTC) — window me naye orders reject;
     midnight wrap supported (22:00→02:00). Set: dono side; clear: dono
     khaali. Identical times = 422 (poora din block ho jata).
   - `signal_dedup_minutes` (default 30) — same instrument+direction ka
     duplicate signal window me `duplicate` status se return hota hai.
   - Numeric caps me **0 = off**; UI Risk tab me sab inputs + live
     counters (`daily_trade_count`, `consecutive_losses`).
5. **`None` limits** model defaults par coerce hote hain (column defaults
   pre-flush par apply nahi hote) — test-covered.
6. **Market data**: Yahoo Finance free (`NQ=F` for MNQ) → agar na mile to
   labeled `demo` random-walk fallback. **Har candle/signal par `source`
   field** (`yahoo` / `demo`) — UI me bhi color-coded.

---

## Market data honesty

- `GET /trading/candles?instrument=MNQ&timeframe=1d` → `source: "yahoo"`
  (asli) ya `source: "demo"` (fallback, **labelled**).
- Backtest stats `demo` source par chalein to result me `source: "demo"`
  likha aata hai — usko "backtested on real data" nahi kaha jata.
- Signal confidence computed hai (EMA/RSI formula), **prediction nahi**.

---

## Kaise use karein

1. Dashboard → **Trading** → pehla account banao (paper, capital USD).
2. **Risk** tab me limits set karo (defaults sane hain).
3. **Strategies** me rules banao → **Backtest** button se historical
   stats dekho (source label ke saath).
4. **Signals** tab me generated signals → **Orders** me paper execute.
5. Order history + **Journal** tab me notes/lessons.

### Live trading kab unlock hoga?

```
backend/.env:
  BROKER_API_KEY=...
  BROKER_API_SECRET=...
→ backend restart
→ Trading → Risk → "Enable live trading" (admin/owner)
→ har live order phir bhi authorize step se guzarta hai
```

> **Aaj tak:** live trading **band** hai. Key + explicit owner approval
> ke baghair koi live order nahi chalega — yeh design hai, bug nahi.

---

## Known gaps (imandari se)

- **Broker integration abhi stub hai** — `BROKER_API_KEY` ke saath bhi
  real broker API (e.g. Alpaca/Binance) ka adapter abhi nahi juda; abhi
  live path `BLOCKED` honest reason deta hai. Adapter add hoga broker
  chunne ke baad.
- **Yahoo rate limits** possible hain (free tier) — 429 par demo fallback
  label ke saath chalta hai.
- **No ML/AI price prediction** — jaan-boojh ke nahi (honesty rule).
- Backtest **vector-less simple engine** hai (EMA/RSI rules) — full
  event-driven backtester baad me.

---

## Tests

```bash
cd backend
.venv\Scripts\python.exe -m pytest tests/test_trading.py tests/test_voice_replies.py -q
```

Expected: **26 passed** (22 trading + 4 voice).

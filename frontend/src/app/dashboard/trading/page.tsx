"use client";

/** Trading Department — paper-first dashboard, risk gates, honest data. */
import { useCallback, useEffect, useState } from "react";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorNote,
  Input,
  SectionTitle,
  Select,
  Spinner,
  StatCard,
  SuccessNote,
} from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDateTime, fmtMoney } from "@/lib/format";

type TradingStatus = {
  mode_default: string;
  live_trading_enabled: boolean;
  live_status: string;
  broker_status: string;
  broker_hint: string;
  data_provider: string;
  halted: boolean;
  halt_reason: string | null;
  accounts: number;
  risk: Risk;
};

type Risk = {
  max_risk_per_trade_usd: number;
  max_daily_loss_usd: number;
  max_drawdown_pct: number;
  max_open_positions: number;
  live_trading_enabled: boolean;
  halted: boolean;
  halt_reason: string | null;
  daily_realized_pnl_usd: number;
  daily_loss_reset_on: string | null;
  // risk caps (D2) — numeric caps 0 = off; null = backend default
  max_consecutive_losses: number | null;
  max_daily_trades: number | null;
  min_risk_reward: number | null;
  signal_dedup_minutes: number | null;
  blackout_start: string | null;
  blackout_end: string | null;
  daily_trade_count: number;
  consecutive_losses: number;
};

type Account = {
  id: string;
  name: string;
  mode: string;
  instrument: string;
  timeframe: string;
  capital_usd: number;
  equity_usd: number;
  peak_equity_usd: number;
  status: string;
  live_authorized: boolean;
};

type Strategy = {
  id: string;
  name: string;
  description: string | null;
  timeframe: string;
  rules: Record<string, unknown>;
  status: string;
  last_backtest: Record<string, number | string> | null;
};

type Signal = {
  id: string;
  instrument: string;
  timeframe: string;
  direction: string;
  price: number;
  stop_loss: number | null;
  take_profit: number | null;
  confidence: number;
  reason: string | null;
  source: string;
  status: string;
  created_at: string | null;
};

type Order = {
  id: string;
  account_id: string;
  instrument: string;
  side: string;
  qty: number;
  order_type: string;
  limit_price: number | null;
  stop_loss: number | null;
  take_profit: number | null;
  mode: string;
  status: string;
  filled_price: number | null;
  filled_at: string | null;
  rejection_reason: string | null;
  source: string;
  created_at: string | null;
};

type Position = {
  id: string;
  account_id: string;
  instrument: string;
  side: string;
  qty: number;
  entry_price: number;
  exit_price: number | null;
  stop_loss: number | null;
  take_profit: number | null;
  realized_pnl_usd: number | null;
  status: string;
  close_reason: string | null;
  mode: string;
  opened_at: string | null;
  closed_at: string | null;
};

type Perf = {
  closed_trades: number;
  open_positions: number;
  wins: number;
  losses: number;
  win_rate_pct: number;
  net_pnl_usd: number;
  avg_win_usd: number;
  avg_loss_usd: number;
  best_trade_usd: number;
  worst_trade_usd: number;
  daily_realized_pnl_usd: number;
  halted: boolean;
  note: string;
};

type Journal = {
  id: string;
  title: string;
  notes: string | null;
  emotion: string | null;
  lesson: string | null;
  created_at: string | null;
};

type Candle = { ts: string; close: number; source: string };

const TABS = [
  "Dashboard",
  "Risk",
  "Strategies",
  "Signals",
  "Orders",
  "Journal",
] as const;

function errText(e: unknown): string {
  if (e instanceof ApiError) return e.detail || `Request failed (${e.status})`;
  return e instanceof Error ? e.message : "Something went wrong";
}

export default function TradingPage() {
  const { can } = useAuth();
  const canView = can("trading.view");
  const canManage = can("trading.manage");
  const isAdmin = can("security.manage"); // admin+ proxy for live/resume

  const [tab, setTab] = useState<(typeof TABS)[number]>("Dashboard");
  const [status, setStatus] = useState<TradingStatus | null>(null);
  const [risk, setRisk] = useState<Risk | null>(null);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [strategies, setStrategies] = useState<Strategy[]>([]);
  const [signals, setSignals] = useState<Signal[]>([]);
  const [orders, setOrders] = useState<Order[]>([]);
  const [positions, setPositions] = useState<Position[]>([]);
  const [perf, setPerf] = useState<Perf | null>(null);
  const [journals, setJournals] = useState<Journal[]>([]);
  const [candles, setCandles] = useState<Candle[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  // forms
  const [acctName, setAcctName] = useState("");
  const [acctInstrument, setAcctInstrument] = useState("MNQ");
  const [stratName, setStratName] = useState("");
  const [stratTimeframe, setStratTimeframe] = useState("5m");
  const [orderAcct, setOrderAcct] = useState("");
  const [orderSide, setOrderSide] = useState("buy");
  const [orderQty, setOrderQty] = useState("1");
  const [orderSl, setOrderSl] = useState("");
  const [orderTp, setOrderTp] = useState("");
  const [orderMode, setOrderMode] = useState("paper");
  const [journalTitle, setJournalTitle] = useState("");
  const [journalNotes, setJournalNotes] = useState("");
  const [journalEmotion, setJournalEmotion] = useState("");

  const load = useCallback(async () => {
    if (!canView) return;
    try {
      const [st, rk, ac, st2, sg, od, ps, pf, jr, cd] = await Promise.all([
        api<TradingStatus>("/trading/status"),
        api<Risk>("/trading/risk"),
        api<Account[]>("/trading/accounts"),
        api<Strategy[]>("/trading/strategies"),
        api<Signal[]>("/trading/signals?limit=50"),
        api<Order[]>("/trading/orders?limit=50"),
        api<Position[]>("/trading/positions?limit=100"),
        api<Perf>("/trading/performance"),
        api<Journal[]>("/trading/journals?limit=50"),
        api<{ candles: Candle[]; source: string; note?: string | null }>(
          "/trading/candles?instrument=MNQ&limit=120",
        ),
      ]);
      setStatus(st);
      setRisk(rk);
      setAccounts(ac);
      setStrategies(st2);
      setSignals(sg);
      setOrders(od);
      setPositions(ps);
      setPerf(pf);
      setJournals(jr);
      setCandles(cd.candles);
      if (!orderAcct && ac.length) setOrderAcct(ac[0].id);
      setError("");
    } catch (e) {
      setError(errText(e));
    } finally {
      setLoading(false);
    }
  }, [canView, orderAcct]);

  useEffect(() => {
    setTimeout(() => void load(), 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canView]);

  async function run(fn: () => Promise<string | void>, ok?: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const msg = await fn();
      setNotice(ok ?? (msg ?? "Done."));
      await load();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  // ------------------------------------------------------------ actions
  const createAccount = () =>
    run(async () => {
      await api("/trading/accounts", {
        method: "POST",
        json: { name: acctName, instrument: acctInstrument },
      });
      setAcctName("");
      return "Paper account banaya gaya (paper mode — default).";
    });

  const saveRisk = () =>
    run(async () => {
      await api("/trading/risk", {
        method: "PUT",
        json: {
          max_risk_per_trade_usd: Number(risk?.max_risk_per_trade_usd),
          max_daily_loss_usd: Number(risk?.max_daily_loss_usd),
          max_drawdown_pct: Number(risk?.max_drawdown_pct),
          max_open_positions: Number(risk?.max_open_positions),
          // risk caps (D2): null = backend ko value chhodne do
          max_consecutive_losses: risk?.max_consecutive_losses ?? null,
          max_daily_trades: risk?.max_daily_trades ?? null,
          min_risk_reward: risk?.min_risk_reward ?? null,
          signal_dedup_minutes: risk?.signal_dedup_minutes ?? null,
          // "" = clear; warna dono side HH:MM chahiye (backend validate)
          blackout_start: risk?.blackout_start ?? "",
          blackout_end: risk?.blackout_end ?? "",
        },
      });
      return "Risk limits save ho gayin.";
    });

  const resumeRisk = () =>
    run(async () => {
      await api("/trading/risk/resume?confirm=true", { method: "POST" });
      return "Risk halt clear ho gaya (audit me record hua).";
    });

  const toggleLive = () =>
    run(async () => {
      if (!risk) return;
      const next = !risk.live_trading_enabled;
      if (
        next &&
        !window.confirm(
          "LIVE trading enable karna hai? Ye high-risk hai. Paper trading hi recommended hai.",
        )
      )
        return "Cancel kiya gaya.";
      await api("/trading/risk", {
        method: "PUT",
        json: { live_trading_enabled: next },
      });
      return next
        ? "Live trading enabled (ab bhi broker key chahiye — warna orders honestly reject hongi)."
        : "Live trading disabled. Sirf paper.";
    });

  const createStrategy = () =>
    run(async () => {
      await api("/trading/strategies", {
        method: "POST",
        json: {
          name: stratName,
          timeframe: stratTimeframe,
          rules: { preset: "ema_pullback_rsi" },
        },
      });
      setStratName("");
      return "Strategy banayi gayi. Ab Backtest chalao.";
    });

  const runBacktest = (id: string) =>
    run(async () => {
      const stats = await api<Record<string, number | string>>(
        `/trading/strategies/${id}/backtest?candles=300`,
        { method: "POST" },
      );
      return `Backtest: ${stats.trades} trades, win rate ${stats.win_rate_pct}%, net ${stats.net_pnl_usd} USD (source: ${stats.source}).`;
    });

  const generateSignal = (strategyId: string) =>
    run(async () => {
      const res = await api<{
        status: string;
        reason?: string;
        source?: string;
        signal?: { direction: string; price: number };
      }>(`/trading/signals/generate?strategy_id=${strategyId}`, {
        method: "POST",
      });
      if (res.status === "no_signal")
        return `Koi setup nahi mila: ${res.reason}`;
      return `Signal: ${res.signal?.direction} @ ${res.signal?.price} (source: ${res.source})`;
    });

  const placeOrder = () =>
    run(async () => {
      const res = await api<Order>("/trading/orders", {
        method: "POST",
        json: {
          account_id: orderAcct,
          side: orderSide,
          qty: Number(orderQty) || 1,
          mode: orderMode,
          stop_loss: orderSl ? Number(orderSl) : null,
          take_profit: orderTp ? Number(orderTp) : null,
        },
      });
      if (res.status === "rejected")
        return `Order rejected: ${res.rejection_reason}`;
      if (res.status === "pending_approval")
        return "Live order pending approval (admin/owner authorize karega).";
      return `Paper order FILLED @ ${res.filled_price}.`;
    });

  const authorizeOrder = (id: string) =>
    run(async () => {
      const res = await api<Order>(`/trading/orders/${id}/authorize`, {
        method: "POST",
      });
      if (res.status === "rejected")
        return `Honest block: ${res.rejection_reason}`;
      return `Order ${res.status}.`;
    });

  const closePosition = (id: string) =>
    run(async () => {
      const res = await api<Position>(`/trading/positions/${id}/close`, {
        method: "POST",
        json: { reason: "manual" },
      });
      return `Position band — realized PnL: ${res.realized_pnl_usd} USD.`;
    });

  const addJournal = () =>
    run(async () => {
      await api("/trading/journals", {
        method: "POST",
        json: {
          title: journalTitle,
          notes: journalNotes || null,
          emotion: journalEmotion || null,
        },
      });
      setJournalTitle("");
      setJournalNotes("");
      setJournalEmotion("");
      return "Journal entry save hui.";
    });

  // -------------------------------------------------------------- render
  if (!canView)
    return (
      <EmptyState
        title="Trading view permission nahi hai"
        hint="Owner se trading.view access maangein."
      />
    );
  if (loading) return <Spinner label="Trading data load ho raha hai" />;

  const openPos = positions.filter((p) => p.status === "open");
  const closedPos = positions.filter((p) => p.status === "closed");

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <SectionTitle
          title="📈 Trading Department"
          subtitle="Paper trading default — live kabhi bina owner approval ke nahi. Koi bhi number fake nahi."
        />
        <div className="flex gap-1 rounded-lg border border-white/10 p-1">
          {TABS.map((t) => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={`rounded-md px-3 py-1.5 text-xs font-semibold ${
                tab === t
                  ? "bg-zinc-500/20 text-zinc-300"
                  : "text-jx-muted hover:text-white"
              }`}
            >
              {t}
            </button>
          ))}
        </div>
      </div>

      {error ? <ErrorNote message={error} /> : null}
      {notice ? <SuccessNote message={notice} /> : null}

      {status?.halted ? (
        <div className="jx-card border-zinc-500/40 p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="font-bold text-zinc-300">
                🛑 Risk halt active
              </div>
              <div className="text-sm text-jx-muted">
                {status.halt_reason} — naye orders block hain.
              </div>
            </div>
            {isAdmin ? (
              <Button variant="danger" disabled={busy} onClick={resumeRisk}>
                Resume (confirm)
              </Button>
            ) : (
              <span className="text-xs text-jx-muted">
                Sirf admin/owner resume kar sakta hai
              </span>
            )}
          </div>
        </div>
      ) : null}

      {tab === "Dashboard" ? (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <StatCard
              label="Equity (paper)"
              value={fmtMoney(accounts.reduce((s, a) => s + a.equity_usd, 0))}
              hint={`${accounts.length} account(s)`}
              accent
            />
            <StatCard
              label="Net PnL (closed)"
              value={fmtMoney(perf?.net_pnl_usd ?? 0)}
              hint={`${perf?.closed_trades ?? 0} trades`}
            />
            <StatCard
              label="Win rate"
              value={`${perf?.win_rate_pct ?? 0}%`}
              hint={`${perf?.wins ?? 0}W / ${perf?.losses ?? 0}L`}
            />
            <StatCard
              label="Open positions"
              value={openPos.length}
              hint={`daily PnL ${fmtMoney(perf?.daily_realized_pnl_usd ?? 0)}`}
            />
          </div>

          <Card>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-bold">Status</h3>
              <div className="flex gap-2">
                <Badge status="paper" label={`mode: ${status?.mode_default}`} />
                <Badge
                  status={status?.broker_status === "configured" ? "ok" : "not_configured"}
                  label={`broker: ${status?.broker_status}`}
                />
                <Badge status="info" label={status?.data_provider ?? ""} />
              </div>
            </div>
            <p className="text-sm text-jx-muted">{status?.live_status}</p>
            {status?.broker_hint ? (
              <p className="mt-1 text-xs text-zinc-300/90">
                {status.broker_hint}
              </p>
            ) : null}
            {candles.length ? (
              <div className="mt-4">
                <div className="mb-1 flex items-center gap-2 text-xs text-jx-muted">
                  <span>MNQ last {candles.length} closes</span>
                  <Badge
                    status={candles[0].source === "yahoo" ? "ok" : "not_supported"}
                    label={`source: ${candles[0].source}`}
                  />
                </div>
                <Sparkline values={candles.map((c) => c.close)} />
              </div>
            ) : null}
          </Card>

          <Card>
            <h3 className="mb-3 font-bold">Accounts</h3>
            {accounts.length === 0 ? (
              <EmptyState
                title="Koi account nahi"
                hint="Neeche se pehla paper account banao."
              />
            ) : (
              <div className="space-y-2">
                {accounts.map((a) => (
                  <div
                    key={a.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-white/10 p-3 text-sm"
                  >
                    <div>
                      <span className="font-semibold">{a.name}</span>{" "}
                      <span className="text-jx-muted">
                        {a.instrument} · {a.timeframe}
                      </span>
                    </div>
                    <div className="flex items-center gap-3">
                      <Badge status={a.mode} />
                      <span>
                        {fmtMoney(a.equity_usd)}{" "}
                        <span className="text-jx-muted">
                          / {fmtMoney(a.capital_usd)}
                        </span>
                      </span>
                      {a.mode === "paper" && isAdmin && status?.live_trading_enabled ? (
                        <Button
                          variant="ghost"
                          disabled={busy}
                          onClick={() =>
                            run(async () => {
                              await api(
                                `/trading/accounts/${a.id}/authorize-live`,
                                { method: "POST" },
                              );
                              return "Account live-authorized (owner approval recorded).";
                            })
                          }
                        >
                          Authorize live
                        </Button>
                      ) : null}
                    </div>
                  </div>
                ))}
              </div>
            )}
            {canManage ? (
              <div className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-[1fr_140px_auto]">
                <Input
                  label="Account name"
                  value={acctName}
                  onChange={(e) => setAcctName(e.target.value)}
                  placeholder="MNQ Paper"
                />
                <Select
                  label="Instrument"
                  value={acctInstrument}
                  onChange={(e) => setAcctInstrument(e.target.value)}
                >
                  <option value="MNQ">MNQ</option>
                  <option value="NQ">NQ</option>
                  <option value="ES">ES</option>
                  <option value="MES">MES</option>
                </Select>
                <div className="flex items-end">
                  <Button
                    disabled={busy || !acctName.trim()}
                    onClick={createAccount}
                  >
                    + Paper account
                  </Button>
                </div>
              </div>
            ) : null}
          </Card>

          <Card>
            <h3 className="mb-3 font-bold">Positions</h3>
            {positions.length === 0 ? (
              <EmptyState
                title="Koi position nahi"
                hint="Orders tab se paper order lagao."
              />
            ) : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs uppercase text-jx-muted">
                    <th className="py-1">Side</th>
                    <th>Instrument</th>
                    <th>Qty</th>
                    <th>Entry</th>
                    <th>Exit</th>
                    <th>PnL</th>
                    <th>Status</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {positions.slice(0, 20).map((p) => (
                    <tr key={p.id} className="border-t border-white/5">
                      <td className="py-2">
                        <Badge status={p.side === "long" ? "ok" : "rejected"} />
                      </td>
                      <td>{p.instrument}</td>
                      <td>{p.qty}</td>
                      <td>{p.entry_price}</td>
                      <td>{p.exit_price ?? "—"}</td>
                      <td
                        className={
                          (p.realized_pnl_usd ?? 0) >= 0
                            ? "text-zinc-300"
                            : "text-zinc-300"
                        }
                      >
                        {p.realized_pnl_usd !== null
                          ? fmtMoney(p.realized_pnl_usd)
                          : "—"}
                      </td>
                      <td>
                        <Badge status={p.status} />
                        {p.close_reason ? (
                          <span className="ml-1 text-xs text-jx-muted">
                            {p.close_reason}
                          </span>
                        ) : null}
                      </td>
                      <td className="text-right">
                        {p.status === "open" && canManage ? (
                          <Button
                            variant="ghost"
                            disabled={busy}
                            onClick={() => closePosition(p.id)}
                          >
                            Close
                          </Button>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        </div>
      ) : null}

      {tab === "Risk" && risk ? (
        <div className="grid gap-4 md:grid-cols-2">
          <Card>
            <h3 className="mb-3 font-bold">Risk limits</h3>
            <div className="space-y-3">
              <Input
                label="Max risk per trade ($)"
                type="number"
                value={risk.max_risk_per_trade_usd}
                onChange={(e) =>
                  setRisk({ ...risk, max_risk_per_trade_usd: Number(e.target.value) })
                }
              />
              <Input
                label="Max daily loss ($)"
                type="number"
                value={risk.max_daily_loss_usd}
                onChange={(e) =>
                  setRisk({ ...risk, max_daily_loss_usd: Number(e.target.value) })
                }
              />
              <Input
                label="Max drawdown (%)"
                type="number"
                value={risk.max_drawdown_pct}
                onChange={(e) =>
                  setRisk({ ...risk, max_drawdown_pct: Number(e.target.value) })
                }
              />
              <Input
                label="Max open positions"
                type="number"
                value={risk.max_open_positions}
                onChange={(e) =>
                  setRisk({ ...risk, max_open_positions: Number(e.target.value) })
                }
              />
              <div className="grid grid-cols-2 gap-3">
                <Input
                  label="Max consecutive losses (0 = off)"
                  type="number"
                  value={risk.max_consecutive_losses ?? ""}
                  placeholder="3"
                  onChange={(e) =>
                    setRisk({
                      ...risk,
                      max_consecutive_losses:
                        e.target.value === "" ? null : Number(e.target.value),
                    })
                  }
                />
                <Input
                  label="Max trades per day (0 = off)"
                  type="number"
                  value={risk.max_daily_trades ?? ""}
                  placeholder="10"
                  onChange={(e) =>
                    setRisk({
                      ...risk,
                      max_daily_trades:
                        e.target.value === "" ? null : Number(e.target.value),
                    })
                  }
                />
                <Input
                  label="Min reward:risk (0 = off)"
                  type="number"
                  step="0.1"
                  value={risk.min_risk_reward ?? ""}
                  placeholder="1.0"
                  onChange={(e) =>
                    setRisk({
                      ...risk,
                      min_risk_reward:
                        e.target.value === "" ? null : Number(e.target.value),
                    })
                  }
                />
                <Input
                  label="Signal dedup minutes (0 = off)"
                  type="number"
                  value={risk.signal_dedup_minutes ?? ""}
                  placeholder="30"
                  onChange={(e) =>
                    setRisk({
                      ...risk,
                      signal_dedup_minutes:
                        e.target.value === "" ? null : Number(e.target.value),
                    })
                  }
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <Input
                  label="Blackout start (HH:MM UTC)"
                  placeholder="22:00"
                  value={risk.blackout_start ?? ""}
                  onChange={(e) =>
                    setRisk({ ...risk, blackout_start: e.target.value })
                  }
                />
                <Input
                  label="Blackout end (HH:MM UTC)"
                  placeholder="02:00"
                  value={risk.blackout_end ?? ""}
                  onChange={(e) =>
                    setRisk({ ...risk, blackout_end: e.target.value })
                  }
                />
              </div>
              <p className="text-xs text-jx-muted">
                Live counters — aaj ke trades: {risk.daily_trade_count} /{" "}
                {risk.max_daily_trades ?? 10} · Consecutive losses:{" "}
                {risk.consecutive_losses} / {risk.max_consecutive_losses ?? 3}
                {risk.blackout_start && risk.blackout_end
                  ? ` · Blackout: ${risk.blackout_start}-${risk.blackout_end} UTC`
                  : ""}
                {canManage ? null : " (read-only — manage permission chahiye)"}
              </p>
              {canManage ? (
                <Button disabled={busy} onClick={saveRisk}>
                  Save limits
                </Button>
              ) : null}
            </div>
          </Card>
          <Card>
            <h3 className="mb-3 font-bold">Live trading master switch</h3>
            <p className="text-sm text-jx-muted">
              Default OFF — sirf paper orders chalti hain. ON karne ke baad
              bhi: broker key (BROKER_API_KEY) ke bagair koi live order
              kabhi execute nahi hogi — honest rejection milegi, fake fill
              nahi.
            </p>
            <div className="mt-3 flex items-center gap-3">
              <Badge status={risk.live_trading_enabled ? "pending" : "active"}
                label={risk.live_trading_enabled ? "LIVE ON" : "paper only"} />
              {canManage ? (
                <Button
                  variant={risk.live_trading_enabled ? "danger" : "primary"}
                  disabled={busy}
                  onClick={toggleLive}
                >
                  {risk.live_trading_enabled ? "Disable live" : "Enable live"}
                </Button>
              ) : null}
            </div>
            <div className="mt-6 border-t border-white/10 pt-4 text-sm text-jx-muted">
              <div>
                Daily realized PnL:{" "}
                <span className="text-white">
                  {fmtMoney(risk.daily_realized_pnl_usd)}
                </span>
              </div>
              <div>Last reset: {risk.daily_loss_reset_on ?? "—"}</div>
              <div className="mt-2">
                Halt:{" "}
                {risk.halted ? (
                  <span className="text-zinc-300">{risk.halt_reason}</span>
                ) : (
                  <span className="text-zinc-300">clear</span>
                )}
              </div>
            </div>
          </Card>
        </div>
      ) : null}

      {tab === "Strategies" ? (
        <div className="space-y-4">
          <Card>
            <h3 className="mb-3 font-bold">Strategies</h3>
            {strategies.length === 0 ? (
              <EmptyState
                title="Koi strategy nahi"
                hint="EMA pullback + RSI preset ke saath nayi strategy banao."
              />
            ) : (
              <div className="space-y-3">
                {strategies.map((s) => (
                  <div
                    key={s.id}
                    className="rounded-lg border border-white/10 p-3"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <span className="font-semibold">{s.name}</span>{" "}
                        <span className="text-xs text-jx-muted">
                          {s.timeframe}
                        </span>
                        <Badge status={s.status} />
                      </div>
                      <div className="flex gap-2">
                        <Button
                          variant="ghost"
                          disabled={busy}
                          onClick={() => runBacktest(s.id)}
                        >
                          ▶ Backtest
                        </Button>
                        {canManage ? (
                          <Button
                            disabled={busy}
                            onClick={() => generateSignal(s.id)}
                          >
                            Signal
                          </Button>
                        ) : null}
                      </div>
                    </div>
                    {s.last_backtest ? (
                      <div className="mt-2 flex flex-wrap gap-3 text-xs text-jx-muted">
                        <span>trades: {String(s.last_backtest.trades)}</span>
                        <span>
                          win: {String(s.last_backtest.win_rate_pct)}%
                        </span>
                        <span>
                          net: {String(s.last_backtest.net_pnl_usd)} USD
                        </span>
                        <span>
                          maxDD: {String(s.last_backtest.max_drawdown_pct)}%
                        </span>
                        <Badge
                          status={
                            String(s.last_backtest.source) === "yahoo"
                              ? "ok"
                              : "not_supported"
                          }
                          label={`data: ${String(s.last_backtest.source)}`}
                        />
                      </div>
                    ) : (
                      <div className="mt-2 text-xs text-jx-muted">
                        Kabhi backtest nahi hua — stats tabhi dikhenge jab
                        real computation hogi.
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
            {canManage ? (
              <div className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-[1fr_140px_auto]">
                <Input
                  label="Strategy name"
                  value={stratName}
                  onChange={(e) => setStratName(e.target.value)}
                  placeholder="EMA pullback 5m"
                />
                <Select
                  label="Timeframe"
                  value={stratTimeframe}
                  onChange={(e) => setStratTimeframe(e.target.value)}
                >
                  <option value="1m">1m</option>
                  <option value="5m">5m</option>
                  <option value="15m">15m</option>
                  <option value="1h">1h</option>
                  <option value="1d">1d</option>
                </Select>
                <div className="flex items-end">
                  <Button
                    disabled={busy || !stratName.trim()}
                    onClick={createStrategy}
                  >
                    + Strategy
                  </Button>
                </div>
              </div>
            ) : null}
            <p className="mt-3 text-xs text-jx-muted">
              Backtest sirf diye gaye candles par compute hota hai — past
              performance future guarantee kabhi nahi.
            </p>
          </Card>
        </div>
      ) : null}

      {tab === "Signals" ? (
        <Card>
          <h3 className="mb-3 font-bold">Signals</h3>
          {signals.length === 0 ? (
            <EmptyState
              title="Koi signal nahi"
              hint="Strategies tab se 'Signal' button dabao — setup na mile to honest 'no signal' aayega."
            />
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs uppercase text-jx-muted">
                  <th className="py-1">Time</th>
                  <th>Dir</th>
                  <th>Price</th>
                  <th>SL</th>
                  <th>TP</th>
                  <th>Reason</th>
                  <th>Source</th>
                </tr>
              </thead>
              <tbody>
                {signals.map((s) => (
                  <tr key={s.id} className="border-t border-white/5">
                    <td className="py-2 text-xs text-jx-muted">
                      {fmtDateTime(s.created_at)}
                    </td>
                    <td>
                      <Badge
                        status={s.direction === "long" ? "ok" : "rejected"}
                      />
                    </td>
                    <td>{s.price}</td>
                    <td>{s.stop_loss ?? "—"}</td>
                    <td>{s.take_profit ?? "—"}</td>
                    <td className="max-w-[280px] truncate text-xs text-jx-muted">
                      {s.reason}
                    </td>
                    <td>
                      <Badge
                        status={s.source === "yahoo" ? "ok" : "not_supported"}
                        label={s.source}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      ) : null}

      {tab === "Orders" ? (
        <div className="space-y-4">
          {canManage ? (
            <Card>
              <h3 className="mb-3 font-bold">Naya order (paper default)</h3>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <Select
                  label="Account"
                  value={orderAcct}
                  onChange={(e) => setOrderAcct(e.target.value)}
                >
                  {accounts.length === 0 ? (
                    <option value="">pehle account banao</option>
                  ) : (
                    accounts.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name} ({a.instrument})
                      </option>
                    ))
                  )}
                </Select>
                <Select
                  label="Side"
                  value={orderSide}
                  onChange={(e) => setOrderSide(e.target.value)}
                >
                  <option value="buy">Buy (long)</option>
                  <option value="sell">Sell (short)</option>
                </Select>
                <Input
                  label="Qty"
                  type="number"
                  min={1}
                  value={orderQty}
                  onChange={(e) => setOrderQty(e.target.value)}
                />
                <Select
                  label="Mode"
                  value={orderMode}
                  onChange={(e) => setOrderMode(e.target.value)}
                >
                  <option value="paper">Paper</option>
                  <option value="live">Live (needs full auth)</option>
                </Select>
                <Input
                  label="Stop loss (price)"
                  type="number"
                  value={orderSl}
                  onChange={(e) => setOrderSl(e.target.value)}
                  placeholder="20980"
                />
                <Input
                  label="Take profit (price)"
                  type="number"
                  value={orderTp}
                  onChange={(e) => setOrderTp(e.target.value)}
                  placeholder="21100"
                />
                <div className="flex items-end sm:col-span-2">
                  <Button
                    disabled={busy || !orderAcct}
                    onClick={placeOrder}
                  >
                    Place order
                  </Button>
                </div>
              </div>
              <p className="mt-2 text-xs text-jx-muted">
                Risk gate khud check karta hai: halt, max positions,
                per-trade risk, consecutive-loss halt, daily trade cap,
                blackout window. SL ke bagair risk estimate market price se
                hota hai.
              </p>
            </Card>
          ) : null}

          <Card>
            <h3 className="mb-3 font-bold">Orders</h3>
            {orders.length === 0 ? (
              <EmptyState title="Koi order nahi" hint="Upar se paper order lagao." />
            ) : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs uppercase text-jx-muted">
                    <th className="py-1">Time</th>
                    <th>Side</th>
                    <th>Qty</th>
                    <th>Mode</th>
                    <th>Status</th>
                    <th>Filled @</th>
                    <th>Reason</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {orders.map((o) => (
                    <tr key={o.id} className="border-t border-white/5">
                      <td className="py-2 text-xs text-jx-muted">
                        {fmtDateTime(o.created_at)}
                      </td>
                      <td>
                        <Badge
                          status={o.side === "buy" ? "ok" : "rejected"}
                          label={o.side}
                        />
                      </td>
                      <td>{o.qty}</td>
                      <td>
                        <Badge status={o.mode} />
                      </td>
                      <td>
                        <Badge status={o.status} />
                      </td>
                      <td>{o.filled_price ?? "—"}</td>
                      <td className="max-w-[320px] truncate text-xs text-zinc-300/90">
                        {o.rejection_reason ?? ""}
                      </td>
                      <td className="text-right">
                        {o.status === "pending_approval" && isAdmin ? (
                          <Button
                            variant="ghost"
                            disabled={busy}
                            onClick={() => authorizeOrder(o.id)}
                          >
                            Authorize
                          </Button>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        </div>
      ) : null}

      {tab === "Journal" ? (
        <div className="space-y-4">
          {canManage ? (
            <Card>
              <h3 className="mb-3 font-bold">Journal entry</h3>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <Input
                  label="Title"
                  value={journalTitle}
                  onChange={(e) => setJournalTitle(e.target.value)}
                  placeholder="Pullback entry — wait kiya"
                />
                <Select
                  label="Emotion"
                  value={journalEmotion}
                  onChange={(e) => setJournalEmotion(e.target.value)}
                >
                  <option value="">—</option>
                  <option value="calm">calm</option>
                  <option value="confident">confident</option>
                  <option value="fomo">fomo</option>
                  <option value="fearful">fearful</option>
                  <option value="revenge">revenge</option>
                </Select>
                <div className="flex items-end">
                  <Button
                    disabled={busy || !journalTitle.trim()}
                    onClick={addJournal}
                  >
                    + Save
                  </Button>
                </div>
              </div>
              <div className="mt-3">
                <Input
                  label="Notes / lesson"
                  value={journalNotes}
                  onChange={(e) => setJournalNotes(e.target.value)}
                  placeholder="Kya sahi tha, kya galat — discipline rakhna hi asli kaam hai"
                />
              </div>
            </Card>
          ) : null}
          <Card>
            <h3 className="mb-3 font-bold">Entries</h3>
            {journals.length === 0 ? (
              <EmptyState
                title="Koi entry nahi"
                hint="Har trade ke baad notes likho — psychology agent yahi padhta hai."
              />
            ) : (
              <div className="space-y-3">
                {journals.map((j) => (
                  <div
                    key={j.id}
                    className="rounded-lg border border-white/10 p-3"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-semibold">{j.title}</span>
                      <span className="text-xs text-jx-muted">
                        {fmtDateTime(j.created_at)}
                      </span>
                    </div>
                    {j.emotion ? (
                      <Badge status="info" label={j.emotion} />
                    ) : null}
                    {j.notes ? (
                      <p className="mt-1 text-sm text-jx-muted">{j.notes}</p>
                    ) : null}
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>
      ) : null}

      <p className="text-xs text-jx-muted">
        {perf?.note ??
          "Stats aapke recorded paper trades se compute hote hain — koi simulated profit nahi."}
      </p>
      {closedPos.length === 0 && perf && perf.closed_trades === 0 ? (
        <p className="text-xs text-jx-muted">
          (Empty history = zeros — hum numbers invent nahi karte.)
        </p>
      ) : null}
    </div>
  );
}

/** Lightweight SVG sparkline — real closes, no chart library needed. */
function Sparkline({ values }: { values: number[] }) {
  if (values.length < 2) return null;
  const w = 600;
  const h = 80;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const pts = values
    .map((v, i) => {
      const x = (i / (values.length - 1)) * w;
      const y = h - ((v - min) / span) * (h - 8) - 4;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return (
    <svg
      viewBox={`0 0 ${w} ${h}`}
      className="h-20 w-full"
      preserveAspectRatio="none"
      aria-label="price sparkline"
    >
      <polyline
        points={pts}
        fill="none"
        stroke="currentColor"
        className="text-zinc-400"
        strokeWidth="2"
      />
    </svg>
  );
}

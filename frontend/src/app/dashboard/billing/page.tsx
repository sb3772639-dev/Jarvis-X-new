"use client";

/** Billing & Plans — subscription, honest checkout, usage, tickets, licenses. */
import { useCallback, useEffect, useState } from "react";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  Input,
  SectionTitle,
  Select,
  Spinner,
  Textarea,
} from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate, fmtDateTime } from "@/lib/format";

type Plan = {
  code: string;
  name: string;
  price_monthly: number;
  price_yearly: number;
  currency: string;
  trial_days: number;
  limits: Record<string, number>;
  features: string[];
};

type Subscription = {
  status: string;
  provider: string;
  plan: {
    code: string;
    name: string;
    price_monthly: number;
    currency: string;
    limits: Record<string, number>;
    features: string[];
  } | null;
  period_start: string | null;
  period_end: string | null;
  trial_ends_at: string | null;
  cancel_at_period_end: boolean;
  usage: {
    plan: string;
    period: string;
    metrics: Record<
      string,
      { used: number; limit: number | null; remaining: number | null }
    >;
  };
};

type Ticket = {
  id: string;
  subject: string;
  category: string;
  priority: string;
  status: string;
  created_at: string | null;
};

type License = {
  id: string;
  license_key: string;
  edition: string;
  status: string;
  issued_at: string | null;
  expires_at: string | null;
};

type Tab = "plans" | "usage" | "tickets" | "licenses";

export default function BillingPage() {
  const { can } = useAuth();
  const canManage = can("billing.manage");
  const [tab, setTab] = useState<Tab>("plans");
  const [plans, setPlans] = useState<Plan[]>([]);
  const [sub, setSub] = useState<Subscription | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState("");

  const load = useCallback(async () => {
    try {
      const [p, s] = await Promise.all([
        api<Plan[]>("/billing/plans"),
        api<Subscription>("/billing/subscription").catch(() => null),
      ]);
      setPlans(Array.isArray(p) ? p : []);
      setSub(s);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setTimeout(() => void load(), 0);
  }, [load]);

  async function checkout(planCode: string, provider: string) {
    setBusy(planCode);
    setNote("");
    setError("");
    try {
      const res = await api<{
        status: string;
        message?: string;
        required_env?: string[];
        url?: string;
      }>("/billing/checkout", {
        method: "POST",
        json: { plan_code: planCode, provider },
      });
      if (res.status === "not_configured") {
        setNote(
          `⚠️ ${res.message ?? "Payment provider not configured."}` +
            (res.required_env?.length
              ? ` Required: ${res.required_env.join(", ")}.`
              : ""),
        );
      } else if (res.status === "redirect" && res.url) {
        window.location.assign(res.url);
        return;
      } else {
        setNote(`Status: ${res.status}`);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Checkout failed");
    } finally {
      setBusy("");
    }
  }

  async function changePlan(planCode: string) {
    setBusy(planCode);
    setNote("");
    try {
      const res = await api<{ status: string; message?: string; plan: string; note?: string }>(
        "/billing/change-plan",
        { method: "POST", json: { plan_code: planCode } },
      );
      setNote(
        res.status === "payment_required"
          ? `⚠️ ${res.message}`
          : `Plan changed to ${res.plan}. ${res.note ?? ""}`,
      );
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Change failed");
    } finally {
      setBusy("");
    }
  }

  async function cancel() {
    if (!confirm("Cancel your subscription at the period end?")) return;
    try {
      const res = await api<{ status: string }>("/billing/cancel", {
        method: "POST",
        json: { at_period_end: true, reason: "user request" },
      });
      setNote(`Subscription: ${res.status.replace(/_/g, " ")}.`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Cancel failed");
    }
  }

  if (loading) return <Spinner label="Loading billing" />;

  return (
    <div>
      <SectionTitle
        title="Billing & Plans"
        subtitle={
          sub
            ? `Current plan: ${sub.plan?.name ?? sub.usage.plan} · ${sub.status}`
            : "Plans, usage and support"
        }
        action={
          <div className="flex gap-2">
            {(["plans", "usage", "tickets", "licenses"] as Tab[]).map((t) => (
              <button
                key={t}
                onClick={() => setTab(t)}
                className={`jx-btn !py-1.5 !text-sm ${tab === t ? "jx-btn-primary" : "jx-btn-ghost"}`}
              >
                {t}
              </button>
            ))}
          </div>
        }
      />

      {error && (
        <div role="alert" className="mb-4 rounded-lg border border-zinc-500/40 bg-zinc-500/10 px-3 py-2 text-sm text-zinc-200">
          {error}
        </div>
      )}
      {note && (
        <div className="mb-4 rounded-lg border border-zinc-500/40 bg-zinc-500/10 px-3 py-2 text-sm text-zinc-200">
          {note}
        </div>
      )}

      {sub?.cancel_at_period_end && (
        <div className="mb-4 rounded-lg border border-zinc-500/40 bg-zinc-500/10 px-3 py-2 text-sm text-zinc-200">
          Your subscription is set to cancel at period end (
          {fmtDate(sub.period_end)}).
        </div>
      )}

      {tab === "plans" && (
        <>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
            {plans.map((p) => {
              const current = sub?.plan?.code === p.code;
              return (
                <Card
                  key={p.code}
                  className={`flex flex-col !p-5 ${current ? "ring-1 ring-zinc-400/50" : ""}`}
                >
                  <div className="flex items-center justify-between">
                    <h3 className="text-lg font-bold text-white">{p.name}</h3>
                    {current && <Badge status="active" label="current" />}
                  </div>
                  <div className="mt-2">
                    <span className="text-3xl font-extrabold jx-grad-text">
                      {p.price_monthly === 0 ? "Free" : `$${p.price_monthly}`}
                    </span>
                    {p.price_monthly > 0 && (
                      <span className="text-sm text-jx-muted">/mo</span>
                    )}
                    {p.price_yearly > 0 && (
                      <div className="text-xs text-jx-muted">
                        ${p.price_yearly}/year · {p.trial_days}-day trial
                      </div>
                    )}
                  </div>

                  <ul className="mt-4 flex-1 space-y-1.5 text-sm text-jx-muted">
                    {p.features.map((f) => (
                      <li key={f} className="flex gap-2">
                        <span className="text-zinc-400">✓</span>
                        {f}
                      </li>
                    ))}
                  </ul>

                  <div className="mt-4 space-y-2">
                    {!current && p.price_monthly === 0 && canManage && (
                      <Button
                        variant="ghost"
                        className="w-full"
                        disabled={busy === p.code}
                        onClick={() => void changePlan(p.code)}
                      >
                        Switch to Free
                      </Button>
                    )}
                    {!current && p.price_monthly > 0 && canManage && (
                      <>
                        <Button
                          className="w-full"
                          disabled={busy === p.code}
                          onClick={() => void changePlan(p.code)}
                        >
                          Choose {p.name}
                        </Button>
                        <div className="flex gap-1.5">
                          {["stripe", "jazzcash", "easypaisa"].map((prov) => (
                            <button
                              key={prov}
                              className="flex-1 rounded-lg border border-jx-line px-2 py-1.5 text-[11px] uppercase tracking-wide text-jx-muted transition hover:border-zinc-400/60 hover:text-zinc-300"
                              disabled={busy === p.code}
                              onClick={() => void checkout(p.code, prov)}
                            >
                              {prov}
                            </button>
                          ))}
                        </div>
                      </>
                    )}
                    {current && p.price_monthly > 0 && canManage && (
                      <Button variant="danger" className="w-full" onClick={() => void cancel()}>
                        Cancel at period end
                      </Button>
                    )}
                    {!canManage && (
                      <p className="text-center text-xs text-jx-muted">
                        Requires billing.manage
                      </p>
                    )}
                  </div>
                </Card>
              );
            })}
          </div>

          <p className="mt-4 text-xs text-jx-muted">
            💳 Payments run only through real providers (Stripe / JazzCash /
            Easypaisa). Without official credentials the platform reports{" "}
            <code>not_configured</code> — it never simulates a successful
            payment.
          </p>
        </>
      )}

      {tab === "usage" && sub && <UsagePanel sub={sub} />}

      {tab === "tickets" && <TicketsPanel />}

      {tab === "licenses" && <LicensesPanel canManage={canManage} />}
    </div>
  );
}

/* ----------------------------------------------------------------- usage */
function UsagePanel({ sub }: { sub: Subscription }) {
  const metrics = Object.entries(sub.usage.metrics);
  return (
    <div>
      <div className="mb-4 text-sm text-jx-muted">
        Billing period: <strong>{sub.usage.period}</strong> · plan{" "}
        <strong>{sub.usage.plan}</strong>
      </div>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {metrics.map(([name, m]) => {
          const pct =
            m.limit && m.limit > 0
              ? Math.min(Math.round((m.used / m.limit) * 100), 100)
              : null;
          const unlimited = m.limit === null || m.limit < 0;
          return (
            <Card key={name}>
              <div className="text-xs font-semibold uppercase tracking-wider text-jx-muted">
                {name.replace(/_/g, " ")}
              </div>
              <div className="mt-1.5 text-xl font-bold text-white">
                {m.used}
                <span className="text-sm font-normal text-jx-muted">
                  {" "}
                  / {unlimited ? "∞" : m.limit ?? "—"}
                </span>
              </div>
              {!unlimited && m.limit !== null && (
                <div className="mt-2 h-2 overflow-hidden rounded-full bg-jx-line">
                  <div
                    className={`h-full rounded-full ${
                      (pct ?? 0) >= 90
                        ? "bg-zinc-400"
                        : (pct ?? 0) >= 70
                          ? "bg-zinc-400"
                          : "bg-gradient-to-r from-zinc-400 to-zinc-500"
                    }`}
                    style={{ width: `${pct ?? 0}%` }}
                  />
                </div>
              )}
              <div className="mt-1 text-xs text-jx-muted">
                {unlimited ? "Unlimited" : `${m.remaining ?? 0} remaining`}
              </div>
            </Card>
          );
        })}
      </div>
    </div>
  );
}

/* --------------------------------------------------------------- tickets */
function TicketsPanel() {
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [loading, setLoading] = useState(true);
  const [form, setForm] = useState({
    subject: "", body: "", category: "general", priority: "normal",
  });
  const [note, setNote] = useState("");

  const load = useCallback(async () => {
    try {
      const data = await api<Ticket[]>("/billing/tickets");
      setTickets(Array.isArray(data) ? data : []);
    } catch {
      /* shown by empty state */
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setTimeout(() => void load(), 0);
  }, [load]);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setNote("");
    try {
      await api("/billing/tickets", { method: "POST", json: form });
      setForm({ subject: "", body: "", category: "general", priority: "normal" });
      setNote("Ticket created — our team will reply here.");
      await load();
    } catch (err) {
      setNote(err instanceof ApiError ? err.message : "Create failed");
    }
  }

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
      <div>
        <h2 className="mb-3 text-sm font-bold uppercase tracking-wider text-jx-muted">
          Your tickets
        </h2>
        {loading ? (
          <Spinner label="Loading tickets" />
        ) : tickets.length === 0 ? (
          <EmptyState title="No support tickets" hint="Create one on the right." />
        ) : (
          <div className="space-y-2">
            {tickets.map((t) => (
              <Card key={t.id} className="!p-3.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium text-white">{t.subject}</span>
                  <Badge status={t.status} />
                </div>
                <div className="mt-1 text-xs text-jx-muted">
                  {t.category} · {t.priority} · {fmtDateTime(t.created_at)}
                </div>
              </Card>
            ))}
          </div>
        )}
      </div>

      <div>
        <h2 className="mb-3 text-sm font-bold uppercase tracking-wider text-jx-muted">
          Open a ticket
        </h2>
        <Card>
          <form onSubmit={create} className="space-y-3">
            {note && <div className="text-sm text-zinc-300">{note}</div>}
            <Input
              label="Subject"
              required
              value={form.subject}
              onChange={(e) => setForm({ ...form, subject: e.target.value })}
            />
            <Textarea
              label="Describe the issue"
              rows={4}
              required
              value={form.body}
              onChange={(e) => setForm({ ...form, body: e.target.value })}
            />
            <div className="grid grid-cols-2 gap-3">
              <Select
                label="Category"
                value={form.category}
                onChange={(e) => setForm({ ...form, category: e.target.value })}
              >
                {["general", "billing", "bug", "feature", "security"].map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </Select>
              <Select
                label="Priority"
                value={form.priority}
                onChange={(e) => setForm({ ...form, priority: e.target.value })}
              >
                {["low", "normal", "high", "urgent"].map((p) => (
                  <option key={p} value={p}>{p}</option>
                ))}
              </Select>
            </div>
            <Button type="submit">Submit ticket</Button>
          </form>
        </Card>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------- licenses */
function LicensesPanel({ canManage }: { canManage: boolean }) {
  const [licenses, setLicenses] = useState<License[]>([]);
  const [loading, setLoading] = useState(true);
  const [form, setForm] = useState({ edition: "pro", seats: 5, days: 365 });
  const [issued, setIssued] = useState<{ key: string; sig: string } | null>(null);
  const [note, setNote] = useState("");

  const load = useCallback(async () => {
    try {
      const data = await api<License[]>("/billing/licenses");
      setLicenses(Array.isArray(data) ? data : []);
    } catch {
      /* empty state */
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setTimeout(() => void load(), 0);
  }, [load]);

  async function issue(e: React.FormEvent) {
    e.preventDefault();
    setNote("");
    try {
      const res = await api<{ license_key: string; signature: string }>(
        "/billing/licenses",
        { method: "POST", json: form },
      );
      setIssued({ key: res.license_key, sig: res.signature });
      await load();
    } catch (err) {
      setNote(err instanceof ApiError ? err.message : "Issue failed");
    }
  }

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
      <div>
        <h2 className="mb-3 text-sm font-bold uppercase tracking-wider text-jx-muted">
          Issued licenses
        </h2>
        {loading ? (
          <Spinner label="Loading licenses" />
        ) : licenses.length === 0 ? (
          <EmptyState
            title="No licenses"
            hint="Signed licenses for on-prem / desktop distribution."
          />
        ) : (
          <div className="space-y-2">
            {licenses.map((l) => (
              <Card key={l.id} className="!p-3.5">
                <div className="flex items-center justify-between gap-2">
                  <code className="truncate text-xs text-zinc-300">
                    {l.license_key}
                  </code>
                  <Badge status={l.status} />
                </div>
                <div className="mt-1 text-xs text-jx-muted">
                  {l.edition} · issued {fmtDate(l.issued_at)} · expires{" "}
                  {fmtDate(l.expires_at)}
                </div>
              </Card>
            ))}
          </div>
        )}
      </div>

      <div>
        <h2 className="mb-3 text-sm font-bold uppercase tracking-wider text-jx-muted">
          Issue a license
        </h2>
        <Card>
          <form onSubmit={issue} className="space-y-3">
            {note && <div className="text-sm text-zinc-300">{note}</div>}
            <Select
              label="Edition"
              value={form.edition}
              onChange={(e) => setForm({ ...form, edition: e.target.value })}
              disabled={!canManage}
            >
              {["free", "starter", "pro", "business", "enterprise"].map((ed) => (
                <option key={ed} value={ed}>{ed}</option>
              ))}
            </Select>
            <div className="grid grid-cols-2 gap-3">
              <Input
                label="Seats"
                type="number"
                min={1}
                value={form.seats}
                onChange={(e) => setForm({ ...form, seats: Number(e.target.value) })}
                disabled={!canManage}
              />
              <Input
                label="Days valid"
                type="number"
                min={1}
                value={form.days}
                onChange={(e) => setForm({ ...form, days: Number(e.target.value) })}
                disabled={!canManage}
              />
            </div>
            <Button type="submit" disabled={!canManage}>
              Sign & issue
            </Button>
          </form>

          {issued && (
            <div className="mt-3 rounded-lg border border-zinc-500/40 bg-zinc-500/10 p-3 text-xs text-zinc-200">
              <strong>License key:</strong>
              <code className="mt-1 block break-all">{issued.key}</code>
              <strong className="mt-2 block">HMAC signature:</strong>
              <code className="mt-1 block break-all">{issued.sig}</code>
              <p className="mt-2 text-[11px]">
                Verify offline: HMAC-SHA256(payload, LICENSE_SECRET) must equal
                the signature.
              </p>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}

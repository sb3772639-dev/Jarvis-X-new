"use client";

/** Finance — invoices, quotations, real aggregate summary. */
import { useEffect, useState } from "react";
import { DataTable, useCreateDone, type Column } from "@/components/DataTable";
import { Badge, Button, Input, SectionTitle, Select, StatCard, Spinner, Textarea } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate, fmtMoney } from "@/lib/format";

type Tab = "invoices" | "quotations";

type Invoice = {
  id: string;
  number: string;
  customer_name: string | null;
  issue_date: string;
  due_date: string | null;
  status: string;
  total: number;
  currency: string;
  tax_rate: number;
  items: Array<{ description: string; qty: number; unit_price: number }>;
};

type Quotation = {
  id: string;
  number: string;
  customer_name: string | null;
  issue_date: string;
  valid_until: string | null;
  status: string;
  total: number;
  currency: string;
};

type Summary = {
  currency_note: string;
  invoices_by_status: Record<string, { count: number; total: number }>;
  collected_total: number;
  outstanding_total: number;
  quotations_total: number;
};

const INV_STATUSES = ["draft", "sent", "paid", "overdue", "cancelled"];

export default function FinancePage() {
  const { can } = useAuth();
  const [tab, setTab] = useState<Tab>("invoices");
  const [summary, setSummary] = useState<Summary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    const load = () =>
      api<Summary>("/finance/summary")
        .then((s) => {
          if (alive) {
            setSummary(s);
            setError("");
          }
        })
        .catch((e) => {
          if (alive) setError(e instanceof Error ? e.message : "Failed to load");
        })
        .finally(() => {
          if (alive) setLoading(false);
        });
    void load();
    const t = setInterval(load, 30_000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);

  return (
    <div>
      <SectionTitle
        title="Finance"
        subtitle="Invoices, quotations and cash position — computed from your records"
        action={
          <div className="flex gap-2">
            {(["invoices", "quotations"] as Tab[]).map((t) => (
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
        <div role="alert" className="mb-4 rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-200">
          {error}
        </div>
      )}

      {loading ? (
        <Spinner label="Loading finances" />
      ) : summary ? (
        <>
          <div className="mb-5 grid grid-cols-1 gap-4 sm:grid-cols-3">
            <StatCard label="Collected" value={fmtMoney(summary.collected_total)} hint="Paid invoices" accent />
            <StatCard label="Outstanding" value={fmtMoney(summary.outstanding_total)} hint="Sent + overdue" />
            <StatCard label="Quotations" value={fmtMoney(summary.quotations_total)} hint="All quotations" />
          </div>

          <div className="mb-5 flex flex-wrap gap-2">
            {Object.entries(summary.invoices_by_status).map(([s, v]) => (
              <div key={s} className="jx-card px-3 py-2">
                <Badge status={s} />
                <span className="ml-2 text-sm font-semibold text-white">
                  {v.count} · {fmtMoney(v.total)}
                </span>
              </div>
            ))}
          </div>
          <p className="mb-4 text-xs text-jx-muted">{summary.currency_note}</p>
        </>
      ) : null}

      {tab === "invoices" ? (
        <InvoicesTab canManage={can("finance.invoice.manage")} />
      ) : (
        <QuotationsTab canManage={can("finance.invoice.manage")} />
      )}
    </div>
  );
}

/* --------------------------------------------------------------- invoices */
function InvoicesTab({ canManage }: { canManage: boolean }) {
  const done = useCreateDone();
  const [form, setForm] = useState({
    customer_name: "",
    issue_date: new Date().toISOString().slice(0, 10),
    due_date: "",
    tax_rate: 0,
    currency: "USD",
    status: "draft",
    items: [{ description: "", qty: 1, unit_price: 0 }],
  });

  const subtotal = form.items.reduce(
    (s, i) => s + Number(i.qty) * Number(i.unit_price), 0,
  );
  const total = subtotal + subtotal * (Number(form.tax_rate) / 100);

  const columns: Column<Invoice>[] = [
    { key: "number", header: "Number", render: (r) => (
      <span className="font-mono text-xs text-cyan-300">{r.number}</span>
    )},
    { key: "customer", header: "Customer", render: (r) => (
      <span className="text-sm text-white">{r.customer_name ?? "—"}</span>
    )},
    { key: "dates", header: "Dates", render: (r) => (
      <span className="text-sm text-jx-muted">
        {fmtDate(r.issue_date)} · due {fmtDate(r.due_date)}
      </span>
    )},
    { key: "total", header: "Total", render: (r) => (
      <span className="font-semibold text-white">{fmtMoney(r.total, r.currency)}</span>
    )},
    { key: "status", header: "Status", render: (r) => <Badge status={r.status} />},
  ];

  return (
    <DataTable<Invoice>
      title="Invoices"
      subtitle="Draft → sent → paid, with automatic numbering"
      endpoint="/finance/invoices"
      columns={columns}
      searchField="number"
      statusField="status"
      statuses={INV_STATUSES}
      canCreate={canManage}
      createLabel="+ New invoice"
      emptyTitle="No invoices yet"
      emptyHint="Create an invoice — totals, tax and numbering are calculated for you."
      rowActions={(r) =>
        canManage && r.status !== "paid" && r.status !== "cancelled" ? (
          <button
            className="text-xs text-emerald-400 hover:text-emerald-300"
            onClick={async () => {
              try {
                await api(`/finance/invoices/${r.id}`, {
                  method: "PATCH", json: { status: "paid" },
                });
                done();
              } catch (e) {
                alert(e instanceof ApiError ? e.message : "Update failed");
              }
            }}
          >
            Mark paid
          </button>
        ) : null
      }
      createForm={
        <form
          className="space-y-4"
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              await api("/finance/invoices", {
                method: "POST",
                json: {
                  ...form,
                  due_date: form.due_date || null,
                  tax_rate: Number(form.tax_rate),
                },
              });
              done();
            } catch (ex) {
              alert(ex instanceof ApiError ? ex.message : "Create failed");
            }
          }}
        >
          <Input label="Customer name" required value={form.customer_name}
            onChange={(e) => setForm({ ...form, customer_name: e.target.value })} />
          <div className="grid grid-cols-2 gap-3">
            <Input label="Issue date" type="date" required value={form.issue_date}
              onChange={(e) => setForm({ ...form, issue_date: e.target.value })} />
            <Input label="Due date" type="date" value={form.due_date}
              onChange={(e) => setForm({ ...form, due_date: e.target.value })} />
          </div>

          <div>
            <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-jx-muted">
              Line items
            </span>
            <div className="space-y-2">
              {form.items.map((item, idx) => (
                <div key={idx} className="flex gap-2">
                  <input
                    className="jx-input flex-1"
                    placeholder="Description"
                    required
                    value={item.description}
                    onChange={(e) => {
                      const items = [...form.items];
                      items[idx] = { ...item, description: e.target.value };
                      setForm({ ...form, items });
                    }}
                  />
                  <input
                    className="jx-input !w-16"
                    type="number" min={1} required title="Quantity"
                    aria-label={`Quantity item ${idx + 1}`}
                    value={item.qty}
                    onChange={(e) => {
                      const items = [...form.items];
                      items[idx] = { ...item, qty: Number(e.target.value) };
                      setForm({ ...form, items });
                    }}
                  />
                  <input
                    className="jx-input !w-24"
                    type="number" min={0} step="0.01" required title="Unit price"
                    aria-label={`Unit price item ${idx + 1}`}
                    value={item.unit_price}
                    onChange={(e) => {
                      const items = [...form.items];
                      items[idx] = { ...item, unit_price: Number(e.target.value) };
                      setForm({ ...form, items });
                    }}
                  />
                  {form.items.length > 1 && (
                    <button
                      type="button"
                      className="jx-btn jx-btn-danger !px-2"
                      aria-label={`Remove item ${idx + 1}`}
                      onClick={() =>
                        setForm({ ...form, items: form.items.filter((_, i) => i !== idx) })
                      }
                    >
                      ✕
                    </button>
                  )}
                </div>
              ))}
            </div>
            <button
              type="button"
              className="mt-2 text-xs text-cyan-400 hover:text-cyan-300"
              onClick={() =>
                setForm({
                  ...form,
                  items: [...form.items, { description: "", qty: 1, unit_price: 0 }],
                })
              }
            >
              + Add line
            </button>
          </div>

          <div className="grid grid-cols-3 gap-3">
            <Input label="Tax %" type="number" min={0} max={100} value={form.tax_rate}
              onChange={(e) => setForm({ ...form, tax_rate: Number(e.target.value) })} />
            <Select label="Currency" value={form.currency}
              onChange={(e) => setForm({ ...form, currency: e.target.value })}>
              {["USD", "PKR", "EUR", "GBP", "AED"].map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </Select>
            <Select label="Status" value={form.status}
              onChange={(e) => setForm({ ...form, status: e.target.value })}>
              <option value="draft">draft</option>
              <option value="sent">sent</option>
            </Select>
          </div>

          <div className="rounded-lg border border-jx-line bg-black/20 p-3 text-sm">
            <div className="flex justify-between text-jx-muted">
              <span>Subtotal</span><span>{fmtMoney(subtotal, form.currency)}</span>
            </div>
            <div className="mt-1 flex justify-between font-semibold text-white">
              <span>Total (incl. tax)</span><span>{fmtMoney(total, form.currency)}</span>
            </div>
          </div>

          <div className="flex justify-end">
            <Button type="submit">Create invoice</Button>
          </div>
        </form>
      }
    />
  );
}

/* ------------------------------------------------------------ quotations */
function QuotationsTab({ canManage }: { canManage: boolean }) {
  const done = useCreateDone();
  const [form, setForm] = useState({
    customer_name: "",
    issue_date: new Date().toISOString().slice(0, 10),
    valid_until: "",
    tax_rate: 0,
    currency: "USD",
    items: [{ description: "", qty: 1, unit_price: 0 }],
  });

  const columns: Column<Quotation>[] = [
    { key: "number", header: "Number", render: (r) => (
      <span className="font-mono text-xs text-cyan-300">{r.number}</span>
    )},
    { key: "customer", header: "Customer", render: (r) => (
      <span className="text-sm text-white">{r.customer_name ?? "—"}</span>
    )},
    { key: "valid", header: "Valid until", render: (r) => (
      <span className="text-sm text-jx-muted">{fmtDate(r.valid_until)}</span>
    )},
    { key: "total", header: "Total", render: (r) => (
      <span className="font-semibold text-white">{fmtMoney(r.total, r.currency)}</span>
    )},
    { key: "status", header: "Status", render: (r) => <Badge status={r.status} />},
  ];

  return (
    <DataTable<Quotation>
      title="Quotations"
      subtitle="Send price quotes before they become invoices"
      endpoint="/finance/quotations"
      columns={columns}
      searchField="number"
      statusField="status"
      statuses={["draft", "sent", "accepted", "rejected", "expired"]}
      canCreate={canManage}
      createLabel="+ New quotation"
      emptyTitle="No quotations yet"
      emptyHint="Prepare a quote — convert it to an invoice after acceptance."
      createForm={
        <form
          className="space-y-4"
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              await api("/finance/quotations", {
                method: "POST",
                json: {
                  ...form,
                  valid_until: form.valid_until || null,
                  tax_rate: Number(form.tax_rate),
                },
              });
              done();
            } catch (ex) {
              alert(ex instanceof ApiError ? ex.message : "Create failed");
            }
          }}
        >
          <Input label="Customer name" required value={form.customer_name}
            onChange={(e) => setForm({ ...form, customer_name: e.target.value })} />
          <div className="grid grid-cols-2 gap-3">
            <Input label="Issue date" type="date" required value={form.issue_date}
              onChange={(e) => setForm({ ...form, issue_date: e.target.value })} />
            <Input label="Valid until" type="date" value={form.valid_until}
              onChange={(e) => setForm({ ...form, valid_until: e.target.value })} />
          </div>
          <Textarea label="Line items (one per line: description | qty | price)" rows={3}
            placeholder={"Consulting | 2 | 500\nLicense | 1 | 100"}
            onChange={(e) => {
              const items = e.target.value
                .split("\n")
                .map((line) => line.split("|"))
                .filter((p) => p[0]?.trim())
                .map((p) => ({
                  description: p[0].trim(),
                  qty: Number(p[1]?.trim() || 1),
                  unit_price: Number(p[2]?.trim() || 0),
                }));
              setForm({ ...form, items: items.length ? items : form.items });
            }} />
          <div className="grid grid-cols-2 gap-3">
            <Input label="Tax %" type="number" min={0} max={100} value={form.tax_rate}
              onChange={(e) => setForm({ ...form, tax_rate: Number(e.target.value) })} />
            <Select label="Currency" value={form.currency}
              onChange={(e) => setForm({ ...form, currency: e.target.value })}>
              {["USD", "PKR", "EUR", "GBP", "AED"].map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </Select>
          </div>
          <div className="flex justify-end">
            <Button type="submit">Create quotation</Button>
          </div>
        </form>
      }
    />
  );
}

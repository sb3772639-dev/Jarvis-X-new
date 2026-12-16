"use client";

/** CRM & Sales — leads, customers, deal pipeline. */
import { useEffect, useState } from "react";
import { DataTable, useCreateDone, type Column } from "@/components/DataTable";
import { Badge, Button, Input, Select, StatCard } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtMoney } from "@/lib/format";

type Tab = "leads" | "customers" | "deals";

type Lead = {
  id: string;
  name: string;
  company: string | null;
  email: string | null;
  source: string | null;
  status: string;
};
type Customer = {
  id: string;
  name: string;
  company: string | null;
  email: string | null;
  phone: string | null;
};
type Deal = {
  id: string;
  title: string;
  value: number;
  currency: string;
  stage: string;
  probability: number;
};

export default function CrmPage() {
  const { can } = useAuth();
  const [tab, setTab] = useState<Tab>("leads");

  return (
    <div>
      <div className="mb-4 flex gap-2">
        {(["leads", "customers", "deals"] as Tab[]).map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`jx-btn !py-1.5 !text-sm ${tab === t ? "jx-btn-primary" : "jx-btn-ghost"}`}
          >
            {t}
          </button>
        ))}
      </div>

      {tab === "leads" && <LeadsTab canManage={can("crm.lead.manage")} />}
      {tab === "customers" && <CustomersTab canManage={can("crm.customer.manage")} />}
      {tab === "deals" && <DealsTab canManage={can("crm.deal.manage")} />}
    </div>
  );
}

/* ------------------------------------------------------------------ leads */
function LeadsTab({ canManage }: { canManage: boolean }) {
  const done = useCreateDone();
  const [form, setForm] = useState({ name: "", company: "", email: "", source: "manual" });
  const [err, setErr] = useState("");

  const columns: Column<Lead>[] = [
    { key: "name", header: "Lead", render: (r) => (
      <div>
        <div className="font-medium text-white">{r.name}</div>
        {r.company ? <div className="text-xs text-jx-muted">{r.company}</div> : null}
      </div>
    )},
    { key: "email", header: "Email", render: (r) => (
      <span className="text-sm text-jx-muted">{r.email ?? "—"}</span>
    )},
    { key: "source", header: "Source", render: (r) => (
      <span className="text-sm text-jx-muted">{r.source ?? "—"}</span>
    )},
    { key: "status", header: "Status", render: (r) => <Badge status={r.status} /> },
  ];

  return (
    <DataTable<Lead>
      title="Leads"
      subtitle="Track prospects from first contact to conversion"
      endpoint="/crm/leads"
      columns={columns}
      searchField="name"
      statusField="status"
      statuses={["new", "contacted", "qualified", "converted", "lost"]}
      canCreate={canManage}
      createLabel="+ New lead"
      emptyTitle="No leads yet"
      emptyHint="Add prospects manually, or ask Jarvis to research companies for you."
      rowActions={(r) =>
        canManage && r.status !== "converted" ? (
          <button
            className="text-xs text-zinc-400 hover:text-zinc-300"
            onClick={async () => {
              try {
                await api(`/crm/leads/${r.id}/convert`, { method: "POST" });
                done();
              } catch (e) {
                setErr(e instanceof ApiError ? e.message : "Convert failed");
              }
            }}
          >
            Convert →
          </button>
        ) : null
      }
      createForm={
        <form
          className="space-y-4"
          onSubmit={async (e) => {
            e.preventDefault();
            setErr("");
            try {
              await api("/crm/leads", { method: "POST", json: form });
              done();
            } catch (ex) {
              setErr(ex instanceof ApiError ? ex.message : "Create failed");
            }
          }}
        >
          {err && <div className="text-sm text-zinc-300">{err}</div>}
          <Input label="Name" required value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <Input label="Company" value={form.company}
            onChange={(e) => setForm({ ...form, company: e.target.value })} />
          <Input label="Email" type="email" value={form.email}
            onChange={(e) => setForm({ ...form, email: e.target.value })} />
          <Select label="Source" value={form.source}
            onChange={(e) => setForm({ ...form, source: e.target.value })}>
            {["manual", "website", "referral", "campaign", "research"].map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </Select>
          <div className="flex justify-end">
            <Button type="submit">Create lead</Button>
          </div>
        </form>
      }
    />
  );
}

/* -------------------------------------------------------------- customers */
function CustomersTab({ canManage }: { canManage: boolean }) {
  const done = useCreateDone();
  const [form, setForm] = useState({ name: "", company: "", email: "", phone: "" });

  const columns: Column<Customer>[] = [
    { key: "name", header: "Customer", render: (r) => (
      <div>
        <div className="font-medium text-white">{r.name}</div>
        {r.company ? <div className="text-xs text-jx-muted">{r.company}</div> : null}
      </div>
    )},
    { key: "email", header: "Email", render: (r) => (
      <span className="text-sm text-jx-muted">{r.email ?? "—"}</span>
    )},
    { key: "phone", header: "Phone", render: (r) => (
      <span className="text-sm text-jx-muted">{r.phone ?? "—"}</span>
    )},
  ];

  return (
    <DataTable<Customer>
      title="Customers"
      subtitle="Won accounts and their contact details"
      endpoint="/crm/customers"
      columns={columns}
      searchField="name"
      canCreate={canManage}
      createLabel="+ New customer"
      emptyTitle="No customers yet"
      emptyHint="Convert a lead to create your first customer."
      createForm={
        <form
          className="space-y-4"
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              await api("/crm/customers", { method: "POST", json: form });
              done();
            } catch (ex) {
              /* shown via reload error state */
            }
          }}
        >
          <Input label="Name" required value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <Input label="Company" value={form.company}
            onChange={(e) => setForm({ ...form, company: e.target.value })} />
          <Input label="Email" type="email" value={form.email}
            onChange={(e) => setForm({ ...form, email: e.target.value })} />
          <Input label="Phone" value={form.phone}
            onChange={(e) => setForm({ ...form, phone: e.target.value })} />
          <div className="flex justify-end">
            <Button type="submit">Create customer</Button>
          </div>
        </form>
      }
    />
  );
}

/* ------------------------------------------------------------------ deals */
function DealsTab({ canManage }: { canManage: boolean }) {
  const done = useCreateDone();
  const [form, setForm] = useState({ title: "", value: 0, stage: "lead" });
  const [pipeline, setPipeline] = useState<Record<string, { count: number; value: number }>>({});

  // The list endpoint also returns the aggregate pipeline — keep stats in sync.
  useEffect(() => {
    let alive = true;
    const fetchPipeline = () => {
      api<{ pipeline: Record<string, { count: number; value: number }> }>("/crm/deals")
        .then((d) => {
          if (alive && d.pipeline) setPipeline(d.pipeline);
        })
        .catch(() => undefined);
    };
    void fetchPipeline();
    const t = setInterval(fetchPipeline, 15_000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [done]);

  const columns: Column<Deal>[] = [
    { key: "title", header: "Deal", render: (r) => (
      <span className="font-medium text-white">{r.title}</span>
    )},
    { key: "value", header: "Value", render: (r) => (
      <span className="font-semibold text-white">{fmtMoney(r.value, r.currency)}</span>
    )},
    { key: "stage", header: "Stage", render: (r) => <Badge status={r.stage} />},
    { key: "probability", header: "Prob.", render: (r) => (
      <span className="text-sm text-jx-muted">{r.probability}%</span>
    )},
  ];

  const stages = Object.keys(pipeline);

  return (
    <DataTable<Deal>
      title="Deal Pipeline"
      subtitle="Value by stage — updated live from your records"
      endpoint="/crm/deals"
      columns={columns}
      searchField="title"
      statusField="stage"
      statuses={["lead", "qualified", "proposal", "negotiation", "won", "lost"]}
      canCreate={canManage}
      createLabel="+ New deal"
      emptyTitle="No deals yet"
      emptyHint="Create a deal to start tracking your pipeline."
      headerExtra={
        stages.length > 0 ? (
          <div className="flex flex-wrap gap-2">
            {stages.map((s) => (
              <StatCard
                key={s}
                label={s}
                value={fmtMoney(pipeline[s].value)}
                hint={`${pipeline[s].count} deal${pipeline[s].count === 1 ? "" : "s"}`}
              />
            ))}
          </div>
        ) : null
      }
      createForm={
        <form
          className="space-y-4"
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              await api("/crm/deals", { method: "POST", json: form });
              done();
            } catch {
              /* handled by reload */
            }
          }}
        >
          <Input label="Title" required value={form.title}
            onChange={(e) => setForm({ ...form, title: e.target.value })} />
          <Input label="Value (USD)" type="number" min={0} required value={form.value}
            onChange={(e) => setForm({ ...form, value: Number(e.target.value) })} />
          <Select label="Stage" value={form.stage}
            onChange={(e) => setForm({ ...form, stage: e.target.value })}>
            {["lead", "qualified", "proposal", "negotiation", "won", "lost"].map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </Select>
          <div className="flex justify-end">
            <Button type="submit">Create deal</Button>
          </div>
        </form>
      }
    />
  );
}

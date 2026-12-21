"use client";

/** Command Center — live company overview powered by real backend data.
 *  Hero = holographic JarvisCore (spec §24) — state REAL system se:
 *  health / e-stop / approvals / WS events. Koi fake gauge nahi. */
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { Badge, Card, EmptyState, SectionTitle, Spinner, StatCard } from "@/components/ui";
import JarvisCore, { type CoreState } from "@/components/JarvisCore";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDateTime, fmtMoney } from "@/lib/format";
import { useLiveStatus } from "@/lib/useLiveStatus";

type Overview = {
  tasks: { total: number; by_status: Record<string, number> };
  crm: { leads: number; customers: number; open_deals: number; pipeline_value: number };
  hr: { employees: number; on_leave: number };
  finance: { outstanding: number; collected: number; currency: string };
  inventory: { products: number; low_stock: number };
  documents: { count: number };
  approvals: { pending: number };
  emergency_stop: boolean;
  plan: string;
  recent_audit: Array<{ action: string; created_at: string; entity: string }>;
};

export default function CommandCenter() {
  const { me, can } = useAuth();
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState("");
  const [health, setHealth] = useState<{ status: string; ai: { provider: string; ollama: boolean } } | null>(null);
  const [activityFlash, setActivityFlash] = useState(false);

  // Real live events (WS) — naya event aaya = core "EXECUTING" (5s flash)
  useLiveStatus(
    useMemo(
      () => (e: { type: string }) => {
        if (e.type === "notification" || e.type === "task_update") {
          setActivityFlash(true);
          window.setTimeout(() => setActivityFlash(false), 5000);
        }
      },
      [],
    ),
  );

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const [ov, hl] = await Promise.all([
          api<Overview>("/orgs/overview"),
          api<{ status: string; ai: { provider: string; ollama: boolean } }>("/health"),
        ]);
        if (alive) {
          setData(ov);
          setHealth(hl);
        }
      } catch (err) {
        if (alive) setError(err instanceof Error ? err.message : "Failed to load");
      }
    };
    void load();
    const t = setInterval(() => void load(), 30_000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);

  if (error) return <EmptyState title="Could not load overview" hint={error} />;
  if (!data) return <Spinner label="Loading command center" />;

  // Core state — sirf asli system state se (koi guessed state nahi)
  const coreState: CoreState = !health
    ? "offline"
    : health.status !== "ok"
      ? "error"
      : data.emergency_stop
        ? "error"
        : data.approvals.pending > 0
          ? "approval"
          : activityFlash
            ? "executing"
            : "idle";

  const taskTotal = data.tasks.total;
  const doneCount = data.tasks.by_status?.done ?? 0;
  const completion = taskTotal ? Math.round((doneCount / taskTotal) * 100) : 0;
  const openTasks = taskTotal - doneCount;
  const hour = new Date().getHours();
  const salutation =
    hour < 12
      ? "Subah Bakhair, Sir! Jarvis aapke liye haazir hai."
      : hour < 17
        ? "Good afternoon, Sir! Jarvis haazir hai."
        : "Shaam Bakhair, Sir! Jarvis haazir hai.";

  return (
    <div>
      <SectionTitle
        title={`Welcome, ${me?.user.full_name.split(" ")[0] ?? "there"}`}
        subtitle={`${me?.organization.name} · ${health?.status === "ok" ? "All systems operational" : "Systems degraded"} · AI: ${health?.ai.provider}${health?.ai.ollama ? " (Ollama live)" : ""}`}
        action={
          <Link href="/dashboard/chat" className="jx-btn jx-btn-primary">
            💬 Ask Jarvis
          </Link>
        }
      />

      {data.emergency_stop && (
        <div
          role="alert"
          className="mb-5 rounded-xl border border-zinc-500/50 bg-zinc-500/10 px-4 py-3 text-sm font-semibold text-zinc-200"
        >
          🛑 Emergency stop is ACTIVE — all agent runs are halted.{" "}
          <Link href="/dashboard/security" className="underline">
            Review in Security Center
          </Link>
        </div>
      )}

      {/* Holographic core hero — state asli system se (§24) */}
      <Card className="mb-5 overflow-hidden border border-zinc-400/30 bg-gradient-to-r from-zinc-500/10 via-transparent to-zinc-500/10">
        <div className="flex flex-wrap items-center gap-6">
          <JarvisCore state={coreState} size={172} />
          <div className="min-w-0 flex-1">
            <div className="text-[11px] font-bold uppercase tracking-[0.2em] text-zinc-300">
              🤖 Jarvis Briefing
            </div>
            <p className="mt-1 text-base font-semibold text-white">{salutation}</p>
            <p className="mt-1 text-sm text-jx-muted">
              Aaj aapke paas <b className="text-white">{openTasks} open tasks</b>,{" "}
              <b className="text-white">{data.crm.leads} leads</b> aur{" "}
              <b className="text-white">{data.approvals.pending} pending approvals</b> hain.
              {openTasks === 0 && data.approvals.pending === 0
                ? " Sab kuch under control hai — koi naya kaam bataiye."
                : " Bolen, main kis se shuru karoon?"}
            </p>
            {/* Live system chips — real endpoint data */}
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <span
                className={`jx-badge border ${health?.status === "ok" ? "border-zinc-500/60 text-zinc-300" : "border-red-400/60 text-red-300"}`}
              >
                <span className={`jx-dot ${health?.status === "ok" ? "jx-dot-live" : ""}`} />
                {health?.status === "ok" ? "Systems operational" : "Systems degraded"}
              </span>
              <span className="jx-badge border border-zinc-500/60 text-zinc-300">
                AI: {health?.ai.provider}
                {health?.ai.ollama ? " + Ollama" : ""}
              </span>
              <span className="jx-badge border border-zinc-500/60 text-zinc-300">
                Approvals: {data.approvals.pending}
              </span>
              {data.emergency_stop && (
                <span className="jx-badge border border-red-400/70 text-red-300">
                  🛑 E-STOP ACTIVE
                </span>
              )}
            </div>
          </div>
          <Link href="/dashboard/chat" className="jx-btn jx-btn-primary shrink-0">
            🎙️ Bolo Jarvis
          </Link>
        </div>
      </Card>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard
          label="Open tasks"
          value={taskTotal - doneCount}
          hint={`${completion}% completion rate`}
          accent
        />
        <StatCard
          label="Sales pipeline"
          value={fmtMoney(data.crm.pipeline_value)}
          hint={`${data.crm.open_deals} open deals · ${data.crm.leads} leads`}
        />
        <StatCard
          label="Outstanding"
          value={fmtMoney(data.finance.outstanding)}
          hint={`${fmtMoney(data.finance.collected)} collected`}
        />
        <StatCard
          label="Team"
          value={data.hr.employees}
          hint={`${data.hr.on_leave} on leave · ${data.inventory.products} products`}
        />
      </div>

      <div className="mt-5 grid grid-cols-1 gap-5 lg:grid-cols-3">
        {/* Task status breakdown */}
        <Card>
          <h2 className="mb-3 text-sm font-bold uppercase tracking-wider text-jx-muted">
            Task status
          </h2>
          {taskTotal === 0 ? (
            <p className="text-sm text-jx-muted">
              No tasks yet.{" "}
              {can("task.create") && (
                <Link href="/dashboard/tasks" className="text-zinc-400 hover:underline">
                  Create the first one
                </Link>
              )}
            </p>
          ) : (
            <ul className="space-y-2.5">
              {Object.entries(data.tasks.by_status).map(([status, count]) => (
                <li key={status} className="flex items-center gap-3">
                  <span className="w-24 capitalize text-sm text-jx-muted">{status}</span>
                  <span className="h-2.5 flex-1 overflow-hidden rounded-full bg-jx-line">
                    <span
                      className="block h-full rounded-full bg-gradient-to-r from-zinc-400 to-zinc-500"
                      style={{ width: `${Math.round((count / taskTotal) * 100)}%` }}
                    />
                  </span>
                  <span className="w-8 text-right text-sm font-semibold text-white">{count}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>

        {/* Approvals + quick actions */}
        <Card>
          <h2 className="mb-3 text-sm font-bold uppercase tracking-wider text-jx-muted">
            Needs your attention
          </h2>
          <div className="space-y-3">
            <Link
              href="/dashboard/approvals"
              className="flex items-center justify-between rounded-lg border border-jx-line px-3 py-2.5 hover:border-zinc-400/50"
            >
              <span className="text-sm text-jx-muted">Pending approvals</span>
              <Badge status={data.approvals.pending ? "pending" : "active"} label={`${data.approvals.pending}`} />
            </Link>
            <Link
              href="/dashboard/documents"
              className="flex items-center justify-between rounded-lg border border-jx-line px-3 py-2.5 hover:border-zinc-400/50"
            >
              <span className="text-sm text-jx-muted">Documents stored</span>
              <span className="text-sm font-semibold text-white">{data.documents.count}</span>
            </Link>
            <Link
              href="/dashboard/inventory"
              className="flex items-center justify-between rounded-lg border border-jx-line px-3 py-2.5 hover:border-zinc-400/50"
            >
              <span className="text-sm text-jx-muted">Low-stock products</span>
              <Badge status={data.inventory.low_stock ? "pending" : "active"} label={`${data.inventory.low_stock}`} />
            </Link>
            <div className="flex items-center justify-between rounded-lg border border-jx-line px-3 py-2.5">
              <span className="text-sm text-jx-muted">Current plan</span>
              <Badge status="active" label={data.plan} />
            </div>
          </div>
        </Card>

        {/* Recent activity */}
        <Card>
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-bold uppercase tracking-wider text-jx-muted">
              Recent activity
            </h2>
            {can("security.view") && (
              <Link href="/dashboard/security" className="text-xs text-zinc-400 hover:underline">
                Audit log →
              </Link>
            )}
          </div>
          {data.recent_audit.length === 0 ? (
            <p className="text-sm text-jx-muted">No activity recorded yet.</p>
          ) : (
            <ul className="space-y-2">
              {data.recent_audit.slice(0, 8).map((a, i) => (
                <li key={i} className="flex items-baseline justify-between gap-2 text-sm">
                  <span className="truncate text-jx-text">{a.action}</span>
                  <span className="shrink-0 text-[11px] text-jx-muted">
                    {fmtDateTime(a.created_at)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}

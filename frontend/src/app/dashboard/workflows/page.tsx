"use client";

/** Workflows — declarative automation: trigger → steps → toggle. */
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
import { fmtDateTime } from "@/lib/format";

type Workflow = {
  id: string;
  name: string;
  description: string | null;
  trigger_type: string;
  trigger_config: Record<string, unknown>;
  definition: Record<string, unknown>;
  is_active: boolean;
  run_count: number;
  last_run_at: string | null;
  last_status: string | null;
  created_at: string | null;
};

type JobQueueJob = {
  id: string;
  kind: string;
  status: string;
  attempts: number;
  max_attempts: number;
  run_at: string | null;
  last_error: string | null;
  created_at: string | null;
};

type JobQueue = {
  counts: Record<string, number>;
  jobs: JobQueueJob[];
};

export default function WorkflowsPage() {
  const { can } = useAuth();
  const canManage = can("workflow.manage");
  const [items, setItems] = useState<Workflow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [form, setForm] = useState({
    name: "",
    description: "",
    mode: "simple", // simple (plain language) | advanced (JSON)
    task: "", // plain-language goal, e.g. "show company overview"
    agent: "", // "" = let the orchestrator pick
    activate: true, // auto-run right away when schedule is chosen
    trigger_type: "manual",
    schedule_mode: "daily", // daily | interval
    daily_at: "09:00",
    interval_minutes: "60",
    event_name: "crm.lead.created",
    steps: "[]",
  });
  const [showForm, setShowForm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [runningId, setRunningId] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  const [queue, setQueue] = useState<JobQueue | null>(null);

  const load = useCallback(async () => {
    try {
      const [data, q] = await Promise.all([
        api<Workflow[]>("/work/workflows"),
        api<JobQueue>("/work/job-queue").catch(() => null),
      ]);
      setItems(Array.isArray(data) ? data : []);
      setQueue(q);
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

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");

    // --- simple mode: plain language -> a single agent step, no JSON ---
    let definition: Record<string, unknown>;
    let name = form.name.trim();
    if (form.mode === "simple") {
      const goal = form.task.trim();
      if (!goal) {
        setError("Pehle likhen Jarvis ko kya karna hai (misal: company overview dikhao).");
        setBusy(false);
        return;
      }
      const step: Record<string, unknown> = { goal };
      if (form.agent) step.agent = form.agent;
      definition = { steps: [step] };
      if (!name) name = goal.length > 60 ? `${goal.slice(0, 57)}…` : goal;
    } else {
      try {
        definition = JSON.parse(form.steps || "{}") as Record<string, unknown>;
      } catch {
        setError("Steps must be valid JSON (e.g. {\"steps\":[…]}).");
        setBusy(false);
        return;
      }
      if (!name) {
        setError("Naam likhen.");
        setBusy(false);
        return;
      }
    }

    let trigger_config: Record<string, unknown> = {};
    if (form.trigger_type === "schedule") {
      if (form.schedule_mode === "daily") {
        if (!/^\d{2}:\d{2}$/.test(form.daily_at)) {
          setError("Daily time must be HH:MM (e.g. 09:00).");
          setBusy(false);
          return;
        }
        trigger_config = { daily_at: form.daily_at };
      } else {
        const mins = Number(form.interval_minutes);
        if (!Number.isFinite(mins) || mins < 5) {
          setError("Interval must be at least 5 minutes.");
          setBusy(false);
          return;
        }
        trigger_config = { interval_minutes: mins };
      }
    } else if (form.trigger_type === "event") {
      trigger_config = { event: form.event_name };
    }

    // Only auto-activate when the user asked for a schedule AND ticked the
    // box — manual workflows stay paused by default.
    const activate =
      ["schedule", "event"].includes(form.trigger_type) && form.activate;

    try {
      await api<{ id: string; is_active: boolean }>("/work/workflows", {
        method: "POST",
        json: {
          name,
          description: form.description || null,
          trigger_type: form.trigger_type,
          trigger_config,
          definition,
          is_active: activate,
        },
      });
      setForm({
        name: "", description: "", mode: "simple", task: "", agent: "",
        activate: true, trigger_type: "manual", event_name: "crm.lead.created",
        schedule_mode: "daily", daily_at: "09:00", interval_minutes: "60",
        steps: "[]",
      });
      setShowForm(false);
      await load();
      if (activate) {
        setNotice(`"${name}" ab khud chalega — har ${
          form.schedule_mode === "daily"
            ? `din ${form.daily_at}`
            : `${form.interval_minutes} minute`
        } par.`);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Create failed");
    } finally {
      setBusy(false);
    }
  }

  async function runNow(w: Workflow) {
    setRunningId(w.id);
    setError("");
    try {
      const res = await api<{ status: string; run_count: number; last_run_at: string | null }>(
        `/work/workflows/${w.id}/run`,
        { method: "POST" },
      );
      setItems((ws) =>
        ws.map((x) =>
          x.id === w.id
            ? { ...x, run_count: res.run_count, last_run_at: res.last_run_at, last_status: res.status }
            : x,
        ),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Run failed");
    } finally {
      setRunningId(null);
    }
  }

  async function toggle(w: Workflow) {
    try {
      const res = await api<{ is_active: boolean }>(
        `/work/workflows/${w.id}/toggle`,
        { method: "POST" },
      );
      setItems((ws) =>
        ws.map((x) => (x.id === w.id ? { ...x, is_active: res.is_active } : x)),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Toggle failed");
    }
  }

  async function remove(id: string) {
    if (!confirm("Delete this workflow?")) return;
    try {
      await api(`/work/workflows/${id}`, { method: "DELETE" });
      setItems((ws) => ws.filter((w) => w.id !== id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Delete failed");
    }
  }

  if (loading) return <Spinner label="Loading workflows" />;

  return (
    <div>
      <SectionTitle
        title="Workflows"
        subtitle="Tell Jarvis what to do in plain language, pick when it should run — it does the rest."
        action={
          canManage ? (
            <Button onClick={() => setShowForm((v) => !v)}>
              {showForm ? "Close" : "+ New workflow"}
            </Button>
          ) : undefined
        }
      />

      {error && (
        <div role="alert" className="mb-4 rounded-lg border border-zinc-500/40 bg-zinc-500/10 px-3 py-2 text-sm text-zinc-200">
          {error}
        </div>
      )}

      {notice && (
        <div
          role="status"
          className="mb-4 flex items-start justify-between gap-3 rounded-lg border border-zinc-500/40 bg-zinc-500/10 px-3 py-2 text-sm text-zinc-100"
        >
          <span>{notice}</span>
          <button
            type="button"
            className="text-zinc-200/70 hover:text-white"
            onClick={() => setNotice("")}
            aria-label="Dismiss"
          >
            ✕
          </button>
        </div>
      )}

      {showForm && canManage && (
        <Card className="mb-5">
          <form onSubmit={create} className="space-y-3">
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                variant={form.mode === "simple" ? "primary" : "ghost"}
                onClick={() => setForm({ ...form, mode: "simple" })}
              >
                Simple — apni zubaan mein
              </Button>
              <Button
                type="button"
                variant={form.mode === "advanced" ? "primary" : "ghost"}
                onClick={() => setForm({ ...form, mode: "advanced" })}
              >
                Advanced (JSON)
              </Button>
            </div>

            {form.mode === "simple" && (
              <>
                <Textarea
                  label="Jarvis ko kya karna hai?"
                  rows={3}
                  required
                  value={form.task}
                  onChange={(e) => setForm({ ...form, task: e.target.value })}
                  placeholder="misal: company overview dikhao, ya overdue invoices ki summary do"
                />
                <Select
                  label="Kaun sa agent kare (optional)"
                  value={form.agent}
                  onChange={(e) => setForm({ ...form, agent: e.target.value })}
                >
                  <option value="">Khud chun lein (recommended)</option>
                  <option value="finance">Finance</option>
                  <option value="crm">CRM / Sales</option>
                  <option value="hr">HR</option>
                  <option value="documents">Documents</option>
                  <option value="computer">Computer (laptop control)</option>
                  <option value="security">Security</option>
                </Select>
              </>
            )}

            <Input
              label={form.mode === "simple" ? "Name (optional)" : "Name"}
              required={form.mode === "advanced"}
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder="Daily invoice reminder"
            />
            <Input
              label="Description"
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
            />
            <Select
              label="Trigger"
              value={form.trigger_type}
              onChange={(e) => setForm({ ...form, trigger_type: e.target.value })}
            >
              <option value="manual">manual — run on demand</option>
              <option value="schedule">schedule — auto-run daily / interval</option>
              <option value="event">event — on data change</option>
            </Select>

            {form.trigger_type === "schedule" && (
              <>
                <Select
                  label="Schedule type"
                  value={form.schedule_mode}
                  onChange={(e) => setForm({ ...form, schedule_mode: e.target.value })}
                >
                  <option value="daily">Daily at a fixed time</option>
                  <option value="interval">Every N minutes</option>
                </Select>
                {form.schedule_mode === "daily" ? (
                  <Input
                    label="Run at (server time, HH:MM)"
                    type="time"
                    value={form.daily_at}
                    onChange={(e) => setForm({ ...form, daily_at: e.target.value })}
                  />
                ) : (
                  <Input
                    label="Run every N minutes (min 5)"
                    type="number"
                    min={5}
                    value={form.interval_minutes}
                    onChange={(e) => setForm({ ...form, interval_minutes: e.target.value })}
                  />
                )}
                <label className="flex items-center gap-2 text-sm text-jx-muted">
                  <input
                    type="checkbox"
                    checked={form.activate}
                    onChange={(e) => setForm({ ...form, activate: e.target.checked })}
                    className="h-4 w-4"
                  />
                  Abhi se apne aap chalna shuru kar dein
                </label>
                <p className="text-xs text-jx-muted">
                  Scheduler har minute check karta hai. Emergency stop active ho to koi
                  scheduled run nahi chalega.
                </p>
              </>
            )}

            {form.trigger_type === "event" && (
              <>
                <Select
                  label="Run when this event happens"
                  value={form.event_name}
                  onChange={(e) => setForm({ ...form, event_name: e.target.value })}
                >
                  <option value="crm.lead.created">A new CRM lead is created</option>
                  <option value="crm.lead.updated">A CRM lead is updated</option>
                  <option value="work.task.created">A new task is created</option>
                  <option value="work.task.status_changed">A task status changes</option>
                </Select>
                <label className="flex items-center gap-2 text-sm text-jx-muted">
                  <input
                    type="checkbox"
                    checked={form.activate}
                    onChange={(e) => setForm({ ...form, activate: e.target.checked })}
                    className="h-4 w-4"
                  />
                  Is event par automatic run enable karein
                </label>
                <p className="text-xs text-jx-muted">
                  Har matching change par workflow chalega. Sensitive actions phir bhi approval maangengi.
                </p>
              </>
            )}

            {form.mode === "advanced" && (
              <Textarea
                label="Definition (JSON)"
                rows={5}
                value={form.steps}
                onChange={(e) => setForm({ ...form, steps: e.target.value })}
                placeholder='{"steps":[{"agent":"finance","goal":"summarize overdue invoices"}]}'
              />
            )}
            <div className="flex justify-end">
              <Button type="submit" disabled={busy}>
                {busy ? "Creating…" : "Create workflow"}
              </Button>
            </div>
          </form>
        </Card>
      )}

      {items.length === 0 ? (
        <EmptyState
          title="No workflows yet"
          hint="Automate repeatable work: define a trigger and let an agent execute the steps."
        />
      ) : (
        <div className="space-y-3">
          {items.map((w) => (
            <Card key={w.id}>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-white">{w.name}</span>
                    <Badge status="active" label={w.trigger_type} />
                    <Badge status={w.is_active ? "active" : "disabled"} />
                  </div>
                  {w.description && (
                    <p className="mt-1 text-sm text-jx-muted">{w.description}</p>
                  )}
                  <div className="mt-1.5 text-xs text-jx-muted">
                    {w.run_count} run{w.run_count === 1 ? "" : "s"} · last:{" "}
                    {fmtDateTime(w.last_run_at)}
                    {w.last_status ? ` (${w.last_status})` : ""}
                    {w.trigger_type === "schedule" && (
                      <>
                        {" · "}
                        {typeof w.trigger_config?.daily_at === "string"
                          ? `daily at ${w.trigger_config.daily_at}`
                          : typeof w.trigger_config?.interval_minutes === "number"
                            ? `every ${w.trigger_config.interval_minutes} min`
                            : "schedule (not configured)"}
                      </>
                    )}
                    {w.trigger_type === "event" && (
                      <> · on {String(w.trigger_config?.event ?? "event (not configured)")}</>
                    )}
                  </div>
                </div>
                <div className="flex gap-2">
                  {canManage && (
                    <>
                      <Button
                        variant="ghost"
                        onClick={() => void runNow(w)}
                        disabled={runningId === w.id}
                      >
                        {runningId === w.id ? "Running…" : "Run now"}
                      </Button>
                      <Button variant="ghost" onClick={() => void toggle(w)}>
                        {w.is_active ? "Pause" : "Activate"}
                      </Button>
                      <Button variant="danger" onClick={() => void remove(w.id)}>
                        Delete
                      </Button>
                    </>
                  )}
                </div>
              </div>

              {Object.keys(w.definition ?? {}).length > 0 && (
                <pre className="mt-3 max-h-40 overflow-auto rounded-lg bg-black/30 p-2.5 text-[11px] text-jx-muted">
                  {JSON.stringify(w.definition, null, 2)}
                </pre>
              )}
            </Card>
          ))}
        </div>
      )}

      {queue && (
        <Card className="mt-6">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <span className="text-sm font-semibold uppercase tracking-wider text-jx-muted">
              Durable job queue
            </span>
            <span className="text-xs text-jx-muted">
              restart-safe · failed jobs retry with backoff, then stay visible as dead (never dropped)
            </span>
          </div>
          <div className="flex flex-wrap gap-4 text-xs text-jx-muted">
            <span>pending: <strong className="text-white">{queue.counts.pending ?? 0}</strong></span>
            <span>running: <strong className="text-white">{queue.counts.running ?? 0}</strong></span>
            <span>done: <strong className="text-white">{queue.counts.done ?? 0}</strong></span>
            <span>dead: <strong className="text-white">{queue.counts.dead ?? 0}</strong></span>
          </div>
          {queue.jobs.filter((j) => j.status === "dead").slice(0, 5).map((j) => (
            <div key={j.id} className="mt-2 rounded border border-red-500/30 bg-red-500/5 p-2 text-xs">
              <strong className="text-red-300">{j.kind}</strong>{" "}
              <span className="text-jx-muted">
                attempts {j.attempts}/{j.max_attempts} · {j.last_error ?? "no error recorded"}
              </span>
            </div>
          ))}
        </Card>
      )}
    </div>
  );
}

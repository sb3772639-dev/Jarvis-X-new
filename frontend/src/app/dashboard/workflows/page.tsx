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

export default function WorkflowsPage() {
  const { can } = useAuth();
  const canManage = can("workflow.manage");
  const [items, setItems] = useState<Workflow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [form, setForm] = useState({
    name: "",
    description: "",
    trigger_type: "manual",
    steps: "[]",
  });
  const [showForm, setShowForm] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await api<Workflow[]>("/work/workflows");
      setItems(Array.isArray(data) ? data : []);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    let definition: Record<string, unknown>;
    try {
      definition = JSON.parse(form.steps || "{}") as Record<string, unknown>;
    } catch {
      setError("Steps must be valid JSON (e.g. {\"steps\":[…]}).");
      setBusy(false);
      return;
    }
    try {
      await api("/work/workflows", {
        method: "POST",
        json: {
          name: form.name,
          description: form.description || null,
          trigger_type: form.trigger_type,
          trigger_config: {},
          definition,
        },
      });
      setForm({ name: "", description: "", trigger_type: "manual", steps: "[]" });
      setShowForm(false);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Create failed");
    } finally {
      setBusy(false);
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
        subtitle="Trigger → steps → result. Schedules and events run through the agent orchestrator."
        action={
          canManage ? (
            <Button onClick={() => setShowForm((v) => !v)}>
              {showForm ? "Close" : "+ New workflow"}
            </Button>
          ) : undefined
        }
      />

      {error && (
        <div role="alert" className="mb-4 rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-200">
          {error}
        </div>
      )}

      {showForm && canManage && (
        <Card className="mb-5">
          <form onSubmit={create} className="space-y-3">
            <Input
              label="Name"
              required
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
              <option value="schedule">schedule — cron style</option>
              <option value="event">event — on data change</option>
            </Select>
            <Textarea
              label="Definition (JSON)"
              rows={5}
              value={form.steps}
              onChange={(e) => setForm({ ...form, steps: e.target.value })}
              placeholder='{"steps":[{"agent":"finance","goal":"summarize overdue invoices"}]}'
            />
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
                  </div>
                </div>
                <div className="flex gap-2">
                  {canManage && (
                    <>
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
    </div>
  );
}

"use client";

/** Agents & Runs — start runs, view specialist catalog, history, kill switch. */
import { useCallback, useEffect, useState } from "react";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  SectionTitle,
  StatCard,
} from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDateTime } from "@/lib/format";

type Specialist = {
  name: string;
  display_name: string;
  description: string;
  tools: string[];
  triggers: string[];
};

type Run = {
  id: string;
  agent: string;
  goal: string;
  status: string;
  result: string;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  steps_count: number;
};

type RunDetail = {
  id: string;
  agent: string;
  goal: string;
  status: string;
  plan: unknown;
  steps: Array<{
    step: number;
    tool: string;
    status: string;
    output?: string;
    error?: string;
  }>;
  result: string;
  error: string | null;
};

export default function AgentsPage() {
  const { can } = useAuth();
  const canRun = can("ai.chat");
  const [specialists, setSpecialists] = useState<Specialist[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [goal, setGoal] = useState("");
  const [agent, setAgent] = useState("jarvis");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [stop, setStop] = useState<{ active: boolean; reason: string | null }>({
    active: false,
    reason: null,
  });

  const load = useCallback(async () => {
    try {
      const [s, r, st] = await Promise.all([
        api<Specialist[]>("/ai/agents"),
        api<Run[]>("/agents/runs"),
        api<{ active: boolean; reason: string | null }>("/agents/emergency-stop"),
      ]);
      setSpecialists(Array.isArray(s) ? s : []);
      setRuns(Array.isArray(r) ? r : []);
      setStop({ active: st.active, reason: st.reason });
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    }
  }, []);

  useEffect(() => {
    setTimeout(() => void load(), 0);
  }, [load]);

  async function startRun(e: React.FormEvent) {
    e.preventDefault();
    if (!goal.trim()) return;
    setBusy(true);
    setError("");
    try {
      const res = await api<{ run_id: string; status: string; steps: RunDetail["steps"] }>(
        "/agents/run",
        { method: "POST", json: { goal, agent } },
      );
      setGoal("");
      setDetail({
        id: res.run_id,
        agent,
        goal,
        status: res.status,
        plan: null,
        steps: res.steps ?? [],
        result: "",
        error: null,
      });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Run failed");
    } finally {
      setBusy(false);
    }
  }

  async function toggleStop(next: boolean) {
    const reason = next
      ? prompt("Emergency stop reason (recorded in audit log):") ?? "manual"
      : "resumed";
    try {
      await api("/agents/emergency-stop", {
        method: "POST",
        json: { active: next, reason },
      });
      setStop({ active: next, reason });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Update failed");
    }
  }

  async function viewRun(id: string) {
    try {
      const d = await api<RunDetail>(`/agents/runs/${id}`);
      setDetail(d);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load run");
    }
  }

  const pendingApprovals = runs.filter((r) => r.status === "blocked_approval").length;

  return (
    <div>
      <SectionTitle
        title="Agents & Runs"
        subtitle="10 specialist agents + Jarvis orchestrator — every action logged"
        action={
          can("security.manage") ? (
            <Button
              variant={stop.active ? "primary" : "danger"}
              onClick={() => void toggleStop(!stop.active)}
            >
              {stop.active ? "▶ Resume agents" : "🛑 Emergency stop"}
            </Button>
          ) : undefined
        }
      />

      {stop.active && (
        <div role="alert" className="mb-4 rounded-xl border border-zinc-500/50 bg-zinc-500/10 px-4 py-3 text-sm font-semibold text-zinc-200">
          🛑 Emergency stop ACTIVE — {stop.reason ?? "no reason given"}. All agent
          runs are halted until you resume.
        </div>
      )}

      {error && (
        <div role="alert" className="mb-4 rounded-lg border border-zinc-500/40 bg-zinc-500/10 px-3 py-2 text-sm text-zinc-200">
          {error}
        </div>
      )}

      <div className="mb-5 grid grid-cols-1 gap-4 sm:grid-cols-3">
        <StatCard label="Total runs" value={runs.length} accent />
        <StatCard
          label="Completed"
          value={runs.filter((r) => r.status === "completed").length}
        />
        <StatCard
          label="Awaiting approval"
          value={pendingApprovals}
          hint="Review in Approvals Center"
        />
      </div>

      {/* Run launcher */}
      <Card className="mb-5">
        <h2 className="mb-3 text-sm font-bold uppercase tracking-wider text-jx-muted">
          Start a run
        </h2>
        {!canRun ? (
          <p className="text-sm text-jx-muted">
            Your role does not include the <code>ai.chat</code> permission.
          </p>
        ) : (
          <form onSubmit={startRun} className="space-y-3">
            <textarea
              className="jx-input resize-y"
              rows={2}
              required
              value={goal}
              onChange={(e) => setGoal(e.target.value)}
              placeholder="e.g. Create a task to call the supplier tomorrow…"
              aria-label="Goal"
            />
            <div className="flex flex-wrap items-center gap-3">
              <select
                className="jx-input !w-auto"
                value={agent}
                onChange={(e) => setAgent(e.target.value)}
                aria-label="Agent"
              >
                <option value="jarvis">jarvis (orchestrator)</option>
                {specialists.map((s) => (
                  <option key={s.name} value={s.name}>
                    {s.name}
                  </option>
                ))}
              </select>
              <Button type="submit" disabled={busy || stop.active}>
                {busy ? "Running…" : "▶ Run agent"}
              </Button>
              {stop.active && (
                <span className="text-xs text-zinc-300">
                  Blocked by emergency stop
                </span>
              )}
            </div>
          </form>
        )}
      </Card>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        {/* History */}
        <div>
          <h2 className="mb-3 text-sm font-bold uppercase tracking-wider text-jx-muted">
            Run history
          </h2>
          {runs.length === 0 ? (
            <EmptyState
              title="No runs yet"
              hint="Ask Jarvis to do something — every step is recorded here."
            />
          ) : (
            <div className="space-y-2">
              {runs.slice(0, 12).map((r) => (
                <button
                  key={r.id}
                  onClick={() => void viewRun(r.id)}
                  className="jx-card block w-full p-3.5 text-left transition hover:border-zinc-400/50"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="truncate text-sm font-medium text-white">
                      {r.goal}
                    </span>
                    <Badge status={r.status} />
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-jx-muted">
                    <span className="font-semibold text-zinc-400">{r.agent}</span>
                    <span>· {r.steps_count} steps</span>
                    <span>· {fmtDateTime(r.started_at)}</span>
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Detail / catalog */}
        <div>
          <h2 className="mb-3 text-sm font-bold uppercase tracking-wider text-jx-muted">
            {detail ? `Run detail — ${detail.agent}` : "Specialist catalog"}
          </h2>

          {detail ? (
            <Card>
              <div className="mb-2 flex items-center justify-between">
                <span className="text-sm font-semibold text-white">
                  {detail.goal}
                </span>
                <Badge status={detail.status} />
              </div>
              {detail.error && (
                <div className="mb-2 text-sm text-zinc-300">{detail.error}</div>
              )}
              <ol className="space-y-2">
                {(detail.steps ?? []).map((s) => (
                  <li
                    key={s.step}
                    className="rounded-lg border border-jx-line bg-black/20 p-2.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs text-zinc-400">
                        {s.step}. {s.tool}
                      </span>
                      <Badge status={s.status === "ok" ? "completed" : s.status} />
                    </div>
                    {(s.output || s.error) && (
                      <pre className="mt-1.5 max-h-28 overflow-auto whitespace-pre-wrap text-[11px] text-jx-muted">
                        {s.error ?? s.output}
                      </pre>
                    )}
                  </li>
                ))}
              </ol>
              {detail.result && (
                <div className="mt-3 rounded-lg border border-jx-line bg-black/20 p-3 text-sm text-jx-text">
                  {detail.result}
                </div>
              )}
              <Button
                variant="ghost"
                className="mt-3"
                onClick={() => setDetail(null)}
              >
                ← Back to catalog
              </Button>
            </Card>
          ) : (
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {specialists.map((s) => (
                <Card key={s.name} className="!p-3.5">
                  <div className="font-semibold text-white">{s.display_name}</div>
                  <p className="mt-1 text-xs text-jx-muted">{s.description}</p>
                  <div className="mt-2 flex flex-wrap gap-1">
                    {s.tools.slice(0, 4).map((t) => (
                      <span
                        key={t}
                        className="rounded bg-zinc-500/10 px-1.5 py-0.5 text-[10px] text-zinc-300"
                      >
                        {t}
                      </span>
                    ))}
                    {s.tools.length > 4 && (
                      <span className="text-[10px] text-jx-muted">
                        +{s.tools.length - 4}
                      </span>
                    )}
                  </div>
                </Card>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

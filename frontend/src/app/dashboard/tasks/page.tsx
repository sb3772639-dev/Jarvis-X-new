"use client";

/** Tasks & Projects — list, create, update status, filter. */
import { useCallback, useEffect, useState } from "react";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  Input,
  Modal,
  SectionTitle,
  Select,
  Spinner,
} from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate } from "@/lib/format";

type Task = {
  id: string;
  title: string;
  description: string | null;
  status: string;
  priority: string;
  due_date: string | null;
  created_at: string;
  completed_at: string | null;
  project_id: string | null;
};

type Project = {
  id: string;
  name: string;
  status: string;
  priority: string;
  description: string | null;
};

type Specialist = {
  name: string;
  display_name: string;
  description: string;
};

type GraphRun = {
  id: string;
  goal: string;
  status: string; // running | completed | failed | cancelled
  progress: number;
  nodes_count: number;
  created_at: string | null;
  finished_at: string | null;
};

type GraphNode = {
  id: string;
  title?: string;
  agent: string;
  goal: string;
  depends_on: string[];
  input: Record<string, unknown>;
  timeout_s: number;
  retries: number;
  risk: string;
};

type NodeResult = {
  status: string; // ok | failed | blocked | stopped | skipped | cancelled | timeout
  output: string;
  error: string | null;
  attempts: number;
  duration_ms: number;
  verification: string;
};

type GraphMsg = {
  frm: string;
  to: string;
  type: string;
  payload: Record<string, unknown>;
  at: string;
};

type GraphDetail = GraphRun & {
  nodes: GraphNode[];
  results: Record<string, NodeResult>;
  messages: GraphMsg[];
};

type DraftNode = {
  key: string;
  id: string;
  agent: string;
  goal: string;
  deps: string;
  input: string; // JSON text — server par bhi validate hota hai
};

function blankNode(): DraftNode {
  return {
    key: crypto.randomUUID(),
    id: "",
    agent: "research",
    goal: "",
    deps: "",
    input: "",
  };
}

const STATUSES = ["todo", "in_progress", "review", "blocked", "done", "cancelled"];
const PRIORITIES = ["low", "medium", "high", "urgent"];
const PROJECT_STATUSES = [
  "planning",
  "active",
  "on_hold",
  "completed",
  "archived",
];

export default function TasksPage() {
  const { can } = useAuth();
  const [tasks, setTasks] = useState<Task[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [priority, setPriority] = useState("medium");
  const [projectId, setProjectId] = useState("");
  const [busy, setBusy] = useState(false);

  // --- projects CRUD (create / edit / delete) ---
  const [showProjForm, setShowProjForm] = useState(false);
  const [projName, setProjName] = useState("");
  const [projPriority, setProjPriority] = useState("medium");
  const [projBusy, setProjBusy] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");
  const [editStatus, setEditStatus] = useState("planning");

  const load = useCallback(async () => {
    try {
      const qs = statusFilter ? `?status=${statusFilter}` : "";
      const [t, p] = await Promise.all([
        api<{ items: Task[] }>(`/work/tasks${qs}`),
        api<Project[]>("/work/projects"),
      ]);
      setTasks(t.items);
      setProjects(Array.isArray(p) ? p : []);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    setTimeout(() => void load(), 0);
  }, [load]);

  async function createTask(e: React.FormEvent) {
    e.preventDefault();
    if (!title.trim()) return;
    setBusy(true);
    try {
      await api("/work/tasks", {
        method: "POST",
        json: {
          title: title.trim(),
          priority,
          project_id: projectId || null,
        },
      });
      setOpen(false);
      setTitle("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Create failed");
    } finally {
      setBusy(false);
    }
  }

  async function setStatus(id: string, status: string) {
    try {
      await api(`/work/tasks/${id}`, { method: "PATCH", json: { status } });
      setTasks((ts) => ts.map((t) => (t.id === id ? { ...t, status } : t)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Update failed");
    }
  }

  async function removeTask(id: string) {
    if (!confirm("Delete this task?")) return;
    try {
      await api(`/work/tasks/${id}`, { method: "DELETE" });
      setTasks((ts) => ts.filter((t) => t.id !== id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Delete failed");
    }
  }

  async function createProject(e: React.FormEvent) {
    e.preventDefault();
    if (!projName.trim()) return;
    setProjBusy(true);
    try {
      await api("/work/projects", {
        method: "POST",
        json: { name: projName.trim(), priority: projPriority },
      });
      setProjName("");
      setProjPriority("medium");
      setShowProjForm(false);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Project create failed");
    } finally {
      setProjBusy(false);
    }
  }

  async function saveProject() {
    if (!editingId || !editName.trim()) return;
    try {
      await api(`/work/projects/${editingId}`, {
        method: "PATCH",
        json: { name: editName.trim(), status: editStatus },
      });
      setEditingId(null);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Project update failed");
    }
  }

  async function removeProject(id: string) {
    if (!confirm("Delete this project? Tasks are kept, just unassigned.")) return;
    try {
      await api(`/work/projects/${id}`, { method: "DELETE" });
      setProjects((ps) => ps.filter((p) => p.id !== id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Project delete failed");
    }
  }

  if (loading) return <Spinner label="Loading tasks" />;

  return (
    <div>
      <SectionTitle
        title="Tasks & Projects"
        subtitle={`${tasks.length} task${tasks.length === 1 ? "" : "s"} shown`}
        action={
          can("task.create") ? (
            <Button onClick={() => setOpen(true)}>+ New task</Button>
          ) : undefined
        }
      />

      <div className="mb-4 flex flex-wrap gap-2">
        <select
          className="jx-input !w-auto"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          aria-label="Filter by status"
        >
          <option value="">All statuses</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {s.replace("_", " ")}
            </option>
          ))}
        </select>
      </div>

      {error && (
        <div role="alert" className="mb-4 rounded-lg border border-zinc-500/40 bg-zinc-500/10 px-3 py-2 text-sm text-zinc-200">
          {error}
        </div>
      )}

      {tasks.length === 0 ? (
        <EmptyState
          title="No tasks yet"
          hint="Create your first task, or ask Jarvis in AI Chat: “Create a task to…”"
          action={
            can("task.create") ? (
              <Button onClick={() => setOpen(true)}>+ New task</Button>
            ) : undefined
          }
        />
      ) : (
        <Card className="!p-0 overflow-x-auto">
          <table className="jx-table">
            <thead>
              <tr>
                <th>Task</th>
                <th>Status</th>
                <th>Priority</th>
                <th>Due</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {tasks.map((t) => (
                <tr key={t.id}>
                  <td>
                    <div className="font-medium text-white">{t.title}</div>
                    {t.description ? (
                      <div className="mt-0.5 line-clamp-1 text-xs text-jx-muted">
                        {t.description}
                      </div>
                    ) : null}
                  </td>
                  <td>
                    <select
                      className="jx-input !w-auto !py-1 !text-xs"
                      value={t.status}
                      onChange={(e) => void setStatus(t.id, e.target.value)}
                      disabled={!can("task.edit")}
                      aria-label={`Status for ${t.title}`}
                    >
                      {STATUSES.map((s) => (
                        <option key={s} value={s}>
                          {s.replace("_", " ")}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td>
                    <Badge
                      status={
                        t.priority === "urgent" || t.priority === "high"
                          ? "pending"
                          : "active"
                      }
                      label={t.priority}
                    />
                  </td>
                  <td className="text-sm text-jx-muted">{fmtDate(t.due_date)}</td>
                  <td className="text-right">
                    {can("task.delete") && (
                      <button
                        onClick={() => void removeTask(t.id)}
                        className="text-xs text-zinc-400 hover:text-zinc-300"
                        aria-label={`Delete ${t.title}`}
                      >
                        Delete
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      <Modal open={open} title="New task" onClose={() => setOpen(false)}>
        <form onSubmit={createTask} className="space-y-4">
          <Input
            label="Title"
            required
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Prepare Q1 report"
          />
          <Select
            label="Priority"
            value={priority}
            onChange={(e) => setPriority(e.target.value)}
          >
            {PRIORITIES.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </Select>
          {projects.length > 0 && (
            <Select
              label="Project"
              value={projectId}
              onChange={(e) => setProjectId(e.target.value)}
            >
              <option value="">No project</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </Select>
          )}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy}>
              {busy ? "Creating…" : "Create task"}
            </Button>
          </div>
        </form>
      </Modal>

      {/* ---------------- Projects: create / edit / delete ---------------- */}
      <div className="mt-8">
        <SectionTitle
          title="Projects"
          subtitle={`${projects.length} project${projects.length === 1 ? "" : "s"} — tasks ko projects mein group karein`}
          action={
            can("project.manage") ? (
              <Button onClick={() => setShowProjForm((v) => !v)}>
                {showProjForm ? "Close" : "+ New project"}
              </Button>
            ) : undefined
          }
        />

        {showProjForm && can("project.manage") && (
          <Card className="mb-4">
            <form onSubmit={createProject} className="flex flex-wrap items-end gap-3">
              <Input
                label="Name"
                required
                className="min-w-56"
                value={projName}
                onChange={(e) => setProjName(e.target.value)}
                placeholder="Website relaunch"
              />
              <Select
                label="Priority"
                className="w-36"
                value={projPriority}
                onChange={(e) => setProjPriority(e.target.value)}
              >
                {PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </Select>
              <Button type="submit" disabled={projBusy}>
                {projBusy ? "Creating…" : "Create project"}
              </Button>
            </form>
          </Card>
        )}

        {projects.length === 0 ? (
          <EmptyState
            title="No projects yet"
            hint="Projects related tasks ek jagah group karte hain — upar se pehla project banayein."
          />
        ) : (
          <Card className="!p-0 overflow-x-auto">
            <table className="jx-table">
              <thead>
                <tr>
                  <th>Project</th>
                  <th>Status</th>
                  <th>Priority</th>
                  <th>Tasks</th>
                  <th aria-label="Actions" />
                </tr>
              </thead>
              <tbody>
                {projects.map((p) =>
                  editingId === p.id ? (
                    <tr key={p.id}>
                      <td>
                        <Input
                          aria-label={`Name for ${p.name}`}
                          value={editName}
                          onChange={(e) => setEditName(e.target.value)}
                        />
                      </td>
                      <td>
                        <select
                          className="jx-input !w-auto !py-1 !text-xs"
                          aria-label={`Status for ${p.name}`}
                          value={editStatus}
                          onChange={(e) => setEditStatus(e.target.value)}
                        >
                          {PROJECT_STATUSES.map((s) => (
                            <option key={s} value={s}>
                              {s.replace("_", " ")}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td className="text-sm text-jx-muted">{p.priority}</td>
                      <td className="text-sm text-jx-muted">
                        {tasks.filter((t) => t.project_id === p.id).length}
                      </td>
                      <td className="whitespace-nowrap text-right">
                        <button
                          onClick={() => void saveProject()}
                          className="mr-3 text-xs text-zinc-200 hover:text-white"
                        >
                          Save
                        </button>
                        <button
                          onClick={() => setEditingId(null)}
                          className="text-xs text-zinc-400 hover:text-zinc-300"
                        >
                          Cancel
                        </button>
                      </td>
                    </tr>
                  ) : (
                    <tr key={p.id}>
                      <td>
                        <div className="font-medium text-white">{p.name}</div>
                        {p.description ? (
                          <div className="mt-0.5 line-clamp-1 text-xs text-jx-muted">
                            {p.description}
                          </div>
                        ) : null}
                      </td>
                      <td>
                        <Badge
                          status={
                            p.status === "active"
                              ? "active"
                              : p.status === "archived" || p.status === "completed"
                                ? "disabled"
                                : "pending"
                          }
                          label={p.status.replace("_", " ")}
                        />
                      </td>
                      <td>
                        <Badge
                          status={
                            p.priority === "urgent" || p.priority === "high"
                              ? "pending"
                              : "active"
                          }
                          label={p.priority}
                        />
                      </td>
                      <td className="text-sm text-jx-muted">
                        {tasks.filter((t) => t.project_id === p.id).length}
                      </td>
                      <td className="whitespace-nowrap text-right">
                        {can("project.manage") && (
                          <>
                            <button
                              onClick={() => {
                                setEditingId(p.id);
                                setEditName(p.name);
                                setEditStatus(p.status);
                              }}
                              className="mr-3 text-xs text-zinc-400 hover:text-zinc-200"
                              aria-label={`Edit ${p.name}`}
                            >
                              Edit
                            </button>
                            <button
                              onClick={() => void removeProject(p.id)}
                              className="text-xs text-zinc-400 hover:text-red-300"
                              aria-label={`Delete ${p.name}`}
                            >
                              Delete
                            </button>
                          </>
                        )}
                      </td>
                    </tr>
                  ),
                )}
              </tbody>
            </table>
          </Card>
        )}
      </div>

      <GraphsPanel canAi={can("ai.chat")} />
    </div>
  );
}

/** Agent Task Graphs — dependency-aware multi-agent runs (spec §10).
 * Live progress polling sirf tab jab koi run chal raha ho. */
function GraphsPanel({ canAi }: { canAi: boolean }) {
  const [graphs, setGraphs] = useState<GraphRun[]>([]);
  const [agents, setAgents] = useState<Specialist[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [detail, setDetail] = useState<GraphDetail | null>(null);
  const [busyId, setBusyId] = useState("");
  const [openNew, setOpenNew] = useState(false);
  const [goal, setGoal] = useState("");
  const [nodes, setNodes] = useState<DraftNode[]>([blankNode()]);
  const [formErr, setFormErr] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const load = useCallback(async () => {
    try {
      const g = await api<GraphRun[]>("/agents/graphs");
      setGraphs(Array.isArray(g) ? g : []);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load graphs");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    // setTimeout: effect body me direct load() = react-hooks/set-state-in-effect
    const t = setTimeout(() => void load(), 0);
    return () => clearTimeout(t);
  }, [load]);

  const anyRunning = graphs.some((g) => g.status === "running");
  useEffect(() => {
    if (!anyRunning) return;
    const t = setInterval(() => void load(), 4000);
    return () => clearInterval(t);
  }, [anyRunning, load]);

  useEffect(() => {
    void api<Specialist[]>("/ai/agents")
      .then((list) => setAgents(Array.isArray(list) ? list : []))
      .catch(() => setAgents([]));
  }, []);

  const detailId = detail?.id ?? "";
  const detailRunning = detail?.status === "running";
  useEffect(() => {
    if (!detailId || !detailRunning) return;
    const t = setInterval(() => {
      void api<GraphDetail>(`/agents/graphs/${detailId}`)
        .then(setDetail)
        .catch(() => undefined); // poll fail = agla tick try karega
    }, 2500);
    return () => clearInterval(t);
  }, [detailId, detailRunning]);

  const openDetail = useCallback(async (id: string) => {
    try {
      setDetail(await api<GraphDetail>(`/agents/graphs/${id}`));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load run");
    }
  }, []);

  async function cancelRun(id: string) {
    setBusyId(id);
    try {
      await api(`/agents/graphs/${id}/cancel`, { method: "POST" });
      await load();
      if (detailId === id) await openDetail(id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Cancel failed");
    } finally {
      setBusyId("");
    }
  }

  async function createGraph(e: React.FormEvent) {
    e.preventDefault();
    setFormErr("");
    const parsed: Record<string, unknown>[] = [];
    for (const n of nodes) {
      let input: Record<string, unknown> = {};
      if (n.input.trim()) {
        try {
          const v: unknown = JSON.parse(n.input);
          if (v === null || typeof v !== "object" || Array.isArray(v)) {
            throw new Error("not an object");
          }
          input = v as Record<string, unknown>;
        } catch {
          setFormErr(`Node "${n.id || "?"}": input must be a JSON object.`);
          return;
        }
      }
      parsed.push({
        id: n.id.trim(),
        agent: n.agent,
        goal: n.goal.trim(),
        depends_on: n.deps.split(",").map((s) => s.trim()).filter(Boolean),
        input,
      });
    }
    setSubmitting(true);
    try {
      const res = await api<{ run_id: string }>("/agents/graphs", {
        method: "POST",
        json: { goal: goal.trim(), nodes: parsed },
      });
      setOpenNew(false);
      setGoal("");
      setNodes([blankNode()]);
      await load();
      await openDetail(res.run_id);
    } catch (err) {
      setFormErr(err instanceof Error ? err.message : "Start failed");
    } finally {
      setSubmitting(false);
    }
  }

  const statusTone = (s: string) =>
    s === "completed" ? "active" : s === "running" ? "pending" : "error";

  return (
    <div className="mt-8">
      <SectionTitle
        title="Agent Task Graphs"
        subtitle="Multi-agent runs with dependencies — independent nodes run in parallel"
        action={
          canAi ? (
            <Button onClick={() => setOpenNew(true)}>+ New graph</Button>
          ) : undefined
        }
      />

      {error && (
        <div role="alert" className="mb-4 rounded-lg border border-zinc-500/40 bg-zinc-500/10 px-3 py-2 text-sm text-zinc-200">
          {error}
        </div>
      )}

      {loading ? (
        <Spinner label="Loading graphs" />
      ) : graphs.length === 0 ? (
        <EmptyState
          title="No graph runs yet"
          hint="Chain agents with dependencies — e.g. research → finance + marketing → report."
          action={
            canAi ? (
              <Button onClick={() => setOpenNew(true)}>+ New graph</Button>
            ) : undefined
          }
        />
      ) : (
        <Card className="!p-0 overflow-x-auto">
          <table className="jx-table">
            <thead>
              <tr>
                <th>Goal</th>
                <th>Status</th>
                <th>Progress</th>
                <th>Nodes</th>
                <th>Started</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {graphs.map((g) => (
                <tr key={g.id}>
                  <td>
                    <div className="font-medium text-white">{g.goal}</div>
                  </td>
                  <td>
                    <Badge status={statusTone(g.status)} label={g.status} />
                  </td>
                  <td>
                    <div className="flex items-center gap-2">
                      <div className="h-1.5 w-24 overflow-hidden rounded-full bg-zinc-700">
                        <div
                          className="h-full rounded-full bg-emerald-400 transition-all"
                          style={{ width: `${g.progress}%` }}
                        />
                      </div>
                      <span className="text-xs text-jx-muted">{g.progress}%</span>
                    </div>
                  </td>
                  <td className="text-sm text-jx-muted">{g.nodes_count}</td>
                  <td className="text-sm text-jx-muted">{fmtDate(g.created_at)}</td>
                  <td className="whitespace-nowrap text-right">
                    <button
                      onClick={() => void openDetail(g.id)}
                      className="mr-3 text-xs text-zinc-400 hover:text-zinc-200"
                    >
                      View
                    </button>
                    {g.status === "running" && canAi && (
                      <button
                        onClick={() => void cancelRun(g.id)}
                        disabled={busyId === g.id}
                        className="text-xs text-red-400 hover:text-red-300 disabled:opacity-50"
                      >
                        {busyId === g.id ? "Cancelling…" : "Cancel"}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      {/* -------- run detail -------- */}
      <Modal
        open={!!detail}
        title={detail ? `Graph run — ${detail.status}` : "Graph run"}
        onClose={() => setDetail(null)}
      >
        {detail && (
          <div className="space-y-4">
            <div>
              <div className="mb-1 flex items-center justify-between text-sm">
                <span className="text-jx-muted">{detail.goal}</span>
                <span className="text-jx-muted">{detail.progress}%</span>
              </div>
              <div className="h-2 w-full overflow-hidden rounded-full bg-zinc-700">
                <div
                  className="h-full rounded-full bg-emerald-400 transition-all"
                  style={{ width: `${detail.progress}%` }}
                />
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="jx-table">
                <thead>
                  <tr>
                    <th>Node</th>
                    <th>Agent</th>
                    <th>Status</th>
                    <th>Tries</th>
                    <th>Time</th>
                    <th>Output / Error</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.nodes.map((n) => {
                    const r = detail.results[n.id];
                    return (
                      <tr key={n.id}>
                        <td>
                          <div className="font-medium text-white">{n.id}</div>
                          {n.depends_on.length > 0 && (
                            <div className="text-xs text-jx-muted">
                              after: {n.depends_on.join(", ")}
                            </div>
                          )}
                        </td>
                        <td className="text-sm text-jx-muted">{n.agent}</td>
                        <td>
                          <Badge
                            status={
                              !r
                                ? "pending"
                                : r.status === "ok"
                                  ? "active"
                                  : "error"
                            }
                            label={r?.status ?? "queued"}
                          />
                        </td>
                        <td className="text-sm text-jx-muted">
                          {r ? `${r.attempts}` : "—"}
                        </td>
                        <td className="text-sm text-jx-muted">
                          {r ? `${r.duration_ms}ms` : "—"}
                        </td>
                        <td className="max-w-[18rem]">
                          <div className="line-clamp-3 text-xs text-jx-muted">
                            {r?.error
                              ? r.error
                              : r?.output || "—"}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {detail.messages.length > 0 && (
              <div>
                <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-jx-muted">
                  Messages
                </div>
                <ul className="max-h-40 space-y-1 overflow-y-auto text-xs text-jx-muted">
                  {detail.messages.map((m, i) => (
                    <li key={i} className="rounded bg-zinc-800/60 px-2 py-1">
                      <span className="text-zinc-500">{m.at}</span>{" "}
                      <span className="text-zinc-300">{m.frm}</span> →{" "}
                      <span className="text-zinc-300">{m.to}</span>:
                      {" "}{m.type}
                      {typeof m.payload?.error === "string" && m.payload.error
                        ? ` — ${m.payload.error}`
                        : ""}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div className="flex justify-end gap-2">
              {detail.status === "running" && canAi && (
                <Button
                  variant="danger"
                  disabled={busyId === detail.id}
                  onClick={() => void cancelRun(detail.id)}
                >
                  {busyId === detail.id ? "Cancelling…" : "Cancel run"}
                </Button>
              )}
              <Button variant="ghost" onClick={() => setDetail(null)}>
                Close
              </Button>
            </div>
          </div>
        )}
      </Modal>

      {/* -------- new graph -------- */}
      <Modal
        open={openNew}
        title="New task graph"
        onClose={() => setOpenNew(false)}
      >
        <form onSubmit={createGraph} className="space-y-4">
          <Input
            label="Overall goal"
            required
            value={goal}
            onChange={(e) => setGoal(e.target.value)}
            placeholder="Research a market and draft a launch plan"
          />

          <div className="space-y-3">
            {nodes.map((n, idx) => (
              <fieldset
                key={n.key}
                className="rounded-lg border border-zinc-700/60 p-3"
              >
                <legend className="px-1 text-xs font-semibold text-jx-muted">
                  Node {idx + 1}
                </legend>
                <div className="grid grid-cols-2 gap-2">
                  <Input
                    label="Node id"
                    required
                    value={n.id}
                    onChange={(e) =>
                      setNodes((ns) =>
                        ns.map((x, i) =>
                          i === idx ? { ...x, id: e.target.value } : x,
                        ),
                      )
                    }
                    placeholder="research1"
                  />
                  <Select
                    label="Agent"
                    value={n.agent}
                    onChange={(e) =>
                      setNodes((ns) =>
                        ns.map((x, i) =>
                          i === idx ? { ...x, agent: e.target.value } : x,
                        ),
                      )
                    }
                  >
                    {agents.map((a) => (
                      <option key={a.name} value={a.name}>
                        {a.display_name}
                      </option>
                    ))}
                    {agents.length === 0 && (
                      <option value="research">research</option>
                    )}
                  </Select>
                </div>
                <Input
                  label="Goal"
                  required
                  value={n.goal}
                  onChange={(e) =>
                    setNodes((ns) =>
                      ns.map((x, i) =>
                        i === idx ? { ...x, goal: e.target.value } : x,
                      ),
                    )
                  }
                  placeholder="What this node should do"
                />
                <Input
                  label="Depends on (comma-separated node ids)"
                  value={n.deps}
                  onChange={(e) =>
                    setNodes((ns) =>
                      ns.map((x, i) =>
                        i === idx ? { ...x, deps: e.target.value } : x,
                      ),
                    )
                  }
                  placeholder="research1"
                />
                <Input
                  label='Input (JSON object, optional) — e.g. {"topic": "AI"}'
                  value={n.input}
                  onChange={(e) =>
                    setNodes((ns) =>
                      ns.map((x, i) =>
                        i === idx ? { ...x, input: e.target.value } : x,
                      ),
                    )
                  }
                  placeholder='{"topic": "AI market"}'
                />
                {nodes.length > 1 && (
                  <button
                    type="button"
                    className="text-xs text-red-400 hover:text-red-300"
                    onClick={() =>
                      setNodes((ns) => ns.filter((_, i) => i !== idx))
                    }
                  >
                    Remove node
                  </button>
                )}
              </fieldset>
            ))}
          </div>

          <Button
            type="button"
            variant="ghost"
            onClick={() => setNodes((ns) => [...ns, blankNode()])}
          >
            + Add node
          </Button>

          {formErr && (
            <div role="alert" className="rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-200">
              {formErr}
            </div>
          )}

          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => setOpenNew(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={submitting}>
              {submitting ? "Starting…" : "Start graph"}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}

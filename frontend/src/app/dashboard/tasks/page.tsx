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
};

const STATUSES = ["todo", "in_progress", "review", "blocked", "done", "cancelled"];
const PRIORITIES = ["low", "medium", "high", "urgent"];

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
    void load();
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
    </div>
  );
}

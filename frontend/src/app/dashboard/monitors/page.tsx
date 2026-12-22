"use client";

/** Uptime Monitors (spec §14) — proactive website checks + honest status.
 *
 * Backend har interval par probe karta hai; state change par notification
 * aata hai (DOWN / RECOVERED). Yahan: list, add, manual check, history.
 * Status tabhi dikhta hai jab asli check hua ho — koi pretend nahi.
 */
import { useCallback, useEffect, useState } from "react";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorNote,
  SectionTitle,
  Spinner,
} from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDateTime } from "@/lib/format";

type Monitor = {
  id: string;
  name: string;
  url: string;
  interval_minutes: number;
  enabled: boolean;
  last_checked_at: string | null;
  last_status: string | null; // up | down | error | null (never checked)
  last_http_status: number | null;
  last_latency_ms: number | null;
  last_error: string | null;
  created_at: string | null;
};

type Check = {
  checked_at: string | null;
  status: string;
  http_status: number | null;
  latency_ms: number | null;
  error: string | null;
};

function statusBadge(m: Monitor) {
  if (m.last_status === "up") return <Badge status="ok" label="UP" />;
  if (m.last_status === "down") return <Badge status="error" label="DOWN" />;
  if (m.last_status === "error") return <Badge status="not_configured" label="ERROR" />;
  return <Badge status="info" label="not checked" />;
}

export default function MonitorsPage() {
  const { can } = useAuth();
  const canManage = can("workflow.manage");

  const [rows, setRows] = useState<Monitor[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [name, setName] = useState("");
  const [url, setUrl] = useState("https://");
  const [interval, setIntervalMin] = useState(5);
  const [saving, setSaving] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [history, setHistory] = useState<{ id: string; checks: Check[] } | null>(null);

  const load = useCallback(async () => {
    try {
      setRows(await api<Monitor[]>("/monitors"));
      setError("");
    } catch (e) {
      setError(e instanceof ApiError ? e.detail : "Load failed");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setTimeout(() => void load(), 0);
  }, [load]);

  async function addMonitor(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim() || !url.trim()) return;
    setSaving(true);
    setError("");
    try {
      await api<Monitor>("/monitors", {
        method: "POST",
        json: { name: name.trim(), url: url.trim(), interval_minutes: interval },
      });
      setName("");
      setUrl("https://");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Create failed");
    } finally {
      setSaving(false);
    }
  }

  async function checkNow(m: Monitor) {
    setBusyId(m.id);
    setError("");
    try {
      await api(`/monitors/${m.id}/check`, { method: "POST" });
      await load();
      if (history?.id === m.id) await showHistory(m);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Check failed");
    } finally {
      setBusyId(null);
    }
  }

  async function remove(m: Monitor) {
    if (!confirm(`"${m.name}" monitor delete karein?`)) return;
    setBusyId(m.id);
    try {
      await api(`/monitors/${m.id}`, { method: "DELETE" });
      if (history?.id === m.id) setHistory(null);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Delete failed");
    } finally {
      setBusyId(null);
    }
  }

  async function showHistory(m: Monitor) {
    try {
      const checks = await api<Check[]>(`/monitors/${m.id}/checks?limit=10`);
      setHistory({ id: m.id, checks });
    } catch {
      setHistory(null);
    }
  }

  if (loading) return <Spinner label="Monitors load ho rahe hain" />;

  return (
    <div className="space-y-6">
      <SectionTitle
        title="📡 Uptime Monitors"
        subtitle="Har interval par asli HTTP probe — state change par notification (DOWN/RECOVERED). Daily summary bhi proactive aata hai."
      />

      {error ? <ErrorNote message={error} /> : null}

      {canManage ? (
        <Card>
          <h3 className="mb-3 font-bold">Naya monitor</h3>
          <form onSubmit={addMonitor} className="flex flex-wrap gap-2">
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Name (e.g. Company site)"
              className="min-w-40 flex-1 rounded-lg border border-white/10 bg-black/40 px-3 py-2 text-sm text-white outline-none focus:border-zinc-500/60"
              aria-label="Monitor name"
            />
            <input
              type="url"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="https://example.com"
              className="min-w-56 flex-[2] rounded-lg border border-white/10 bg-black/40 px-3 py-2 text-sm text-white outline-none focus:border-zinc-500/60"
              aria-label="URL"
            />
            <select
              value={interval}
              onChange={(e) => setIntervalMin(Number(e.target.value))}
              className="rounded-lg border border-white/10 bg-black/40 px-3 py-2 text-sm text-white outline-none"
              aria-label="Interval"
            >
              <option value={1}>har 1 min</option>
              <option value={5}>har 5 min</option>
              <option value={15}>har 15 min</option>
              <option value={60}>har 60 min</option>
            </select>
            <Button variant="primary" disabled={saving} type="submit">
              {saving ? "Adding…" : "+ Add"}
            </Button>
          </form>
          <p className="mt-2 text-xs text-jx-muted">
            Sirf http/https URLs — file:// waghera reject ho jate hain.
          </p>
        </Card>
      ) : (
        <p className="rounded-lg border border-white/10 bg-black/30 p-3 text-xs text-jx-muted">
          Monitor add/delete ke liye workflow.manage permission chahiye —
          aap abhi dekh sakte hain.
        </p>
      )}

      {rows.length === 0 ? (
        <EmptyState
          title="Koi monitor nahi"
          hint="Apni website ka URL add karein — JARVIS har kuch minute par check karega aur DOWN hone par turant batayega."
        />
      ) : (
        <div className="space-y-3">
          {rows.map((m) => (
            <Card key={m.id}>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-white">{m.name}</span>
                    {statusBadge(m)}
                  </div>
                  <div className="truncate text-xs text-jx-muted">{m.url}</div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    variant="ghost"
                    disabled={busyId === m.id || !canManage}
                    onClick={() => void checkNow(m)}
                  >
                    {busyId === m.id ? "Checking…" : "↻ Check now"}
                  </Button>
                  <Button
                    variant="ghost"
                    onClick={() =>
                      history?.id === m.id ? setHistory(null) : void showHistory(m)
                    }
                  >
                    History
                  </Button>
                  {canManage ? (
                    <Button
                      variant="ghost"
                      disabled={busyId === m.id}
                      onClick={() => void remove(m)}
                    >
                      ✕
                    </Button>
                  ) : null}
                </div>
              </div>

              <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-jx-muted">
                <span>
                  Last check:{" "}
                  {m.last_checked_at ? fmtDateTime(m.last_checked_at) : "abhi tak nahi"}
                </span>
                {m.last_http_status !== null ? <span>HTTP {m.last_http_status}</span> : null}
                {m.last_latency_ms !== null ? <span>{m.last_latency_ms}ms</span> : null}
                <span>har {m.interval_minutes} min</span>
              </div>
              {m.last_error ? (
                <div className="mt-2 rounded-lg border border-zinc-500/30 bg-zinc-500/5 p-2 text-xs text-zinc-300">
                  {m.last_error}
                </div>
              ) : null}

              {history?.id === m.id ? (
                <div className="mt-3 border-t border-jx-line/60 pt-2">
                  <div className="mb-1 text-xs font-semibold text-jx-muted">
                    Recent checks
                  </div>
                  {history.checks.length === 0 ? (
                    <div className="text-xs text-jx-muted">Abhi koi check nahi hua.</div>
                  ) : (
                    <ul className="space-y-1">
                      {history.checks.map((c, i) => (
                        <li
                          key={i}
                          className="flex flex-wrap items-center gap-2 text-xs text-jx-muted"
                        >
                          <span>{c.checked_at ? fmtDateTime(c.checked_at) : "—"}</span>
                          <Badge
                            status={c.status === "up" ? "ok" : "error"}
                            label={c.status}
                          />
                          {c.http_status !== null ? <span>HTTP {c.http_status}</span> : null}
                          {c.latency_ms !== null ? <span>{c.latency_ms}ms</span> : null}
                          {c.error ? <span className="text-zinc-300">{c.error}</span> : null}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              ) : null}
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

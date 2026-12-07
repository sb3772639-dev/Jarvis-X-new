"use client";

/** Integrations — provider catalog, honest connection status, webhooks, MCP. */
import { useCallback, useEffect, useState } from "react";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  Input,
  SectionTitle,
  Spinner,
} from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDateTime } from "@/lib/format";

type Integration = {
  provider: string;
  name: string;
  category: string;
  auth: string;
  scopes: string[];
  env: string[];
  official: boolean;
  status: string;
  connected_at: string | null;
  credentials_present: boolean;
  error: string | null;
};

type Webhook = {
  id: string;
  name: string;
  url: string;
  events: string[];
  is_active: boolean;
  last_status: string | null;
  created_at: string | null;
};

type Mcp = {
  id: string;
  name: string;
  transport: string;
  endpoint: string | null;
  command: string | null;
  allowed_tools: string[];
  is_active: boolean;
};

export default function IntegrationsPage() {
  const { can } = useAuth();
  const canManage = can("integration.manage");
  const [items, setItems] = useState<Integration[]>([]);
  const [webhooks, setWebhooks] = useState<Webhook[]>([]);
  const [mcps, setMcps] = useState<Mcp[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [whForm, setWhForm] = useState({ name: "", url: "", events: "task.created" });
  const [whSecret, setWhSecret] = useState("");

  const load = useCallback(async () => {
    try {
      const [i, w, m] = await Promise.all([
        api<{ integrations: Integration[] }>("/integrations"),
        api<Webhook[]>("/integrations/webhooks").catch(() => [] as Webhook[]),
        api<Mcp[]>("/integrations/mcp").catch(() => [] as Mcp[]),
      ]);
      setItems(i.integrations ?? []);
      setWebhooks(Array.isArray(w) ? w : []);
      setMcps(Array.isArray(m) ? m : []);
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

  async function connect(provider: string) {
    setNote("");
    setError("");
    try {
      const res = await api<{ status: string; authorization_url?: string; message?: string; note?: string }>(
        `/integrations/${provider}/connect`,
        { method: "POST", json: { provider, credentials: {}, scopes: [] } },
      );
      if (res.status === "not_configured") {
        setNote(`⚠️ ${res.message ?? "Not configured yet."}`);
      } else if (res.authorization_url) {
        setNote(
          `Opening official OAuth consent for ${provider}… ` +
            `(complete consent in the popup/new tab)`,
        );
        window.open(res.authorization_url, "_blank", "noopener,noreferrer");
      } else {
        setNote(`Status: ${res.status}. ${res.note ?? ""}`);
      }
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Connect failed");
    }
  }

  async function disconnect(provider: string) {
    try {
      await api(`/integrations/${provider}/disconnect`, { method: "POST" });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Disconnect failed");
    }
  }

  async function createWebhook(e: React.FormEvent) {
    e.preventDefault();
    try {
      const res = await api<{ secret: string }>("/integrations/webhooks", {
        method: "POST",
        json: {
          name: whForm.name,
          url: whForm.url,
          events: whForm.events.split(",").map((s) => s.trim()).filter(Boolean),
        },
      });
      setWhSecret(res.secret);
      setWhForm({ name: "", url: "", events: "task.created" });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Create failed");
    }
  }

  async function removeWebhook(id: string) {
    if (!confirm("Delete this webhook?")) return;
    try {
      await api(`/integrations/webhooks/${id}`, { method: "DELETE" });
      setWebhooks((w) => w.filter((x) => x.id !== id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Delete failed");
    }
  }

  if (loading) return <Spinner label="Loading integrations" />;

  const categories = Array.from(new Set(items.map((i) => i.category)));

  return (
    <div>
      <SectionTitle
        title="Integrations"
        subtitle="Official OAuth & API connections — status is honest, never simulated"
      />

      {error && (
        <div role="alert" className="mb-4 rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-200">
          {error}
        </div>
      )}
      {note && (
        <div className="mb-4 rounded-lg border border-cyan-400/40 bg-cyan-400/8 px-3 py-2 text-sm text-cyan-200">
          {note}
        </div>
      )}

      {categories.map((cat) => (
        <div key={cat} className="mb-6">
          <h2 className="mb-3 text-xs font-bold uppercase tracking-widest text-jx-muted">
            {cat}
          </h2>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
            {items
              .filter((i) => i.category === cat)
              .map((i) => (
                <Card key={i.provider} className="!p-4">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="font-semibold text-white">{i.name}</div>
                      <div className="text-xs text-jx-muted">
                        {i.auth === "oauth2" ? "OAuth 2.0" : i.auth} ·{" "}
                        {i.official ? "official API" : "custom"}
                      </div>
                    </div>
                    <Badge status={i.status} />
                  </div>

                  {i.error && (
                    <div className="mt-2 text-xs text-red-300">{i.error}</div>
                  )}

                  {i.status === "connected" ? (
                    <div className="mt-3 flex items-center justify-between">
                      <span className="text-xs text-jx-muted">
                        {fmtDateTime(i.connected_at)}
                      </span>
                      {canManage && (
                        <button
                          onClick={() => void disconnect(i.provider)}
                          className="text-xs text-red-400 hover:text-red-300"
                        >
                          Disconnect
                        </button>
                      )}
                    </div>
                  ) : canManage ? (
                    <Button
                      variant="ghost"
                      className="mt-3 w-full !py-1.5 !text-xs"
                      onClick={() => void connect(i.provider)}
                    >
                      {i.auth === "oauth2" ? "Connect (OAuth)" : "Configure"}
                    </Button>
                  ) : (
                    <div className="mt-3 text-xs text-jx-muted">
                      Requires integration.manage
                    </div>
                  )}

                  {i.env.length > 0 && i.status !== "connected" && (
                    <div className="mt-2 text-[11px] text-jx-muted">
                      Needs env: {i.env.join(", ")}
                    </div>
                  )}
                </Card>
              ))}
          </div>
        </div>
      ))}

      {/* Webhooks */}
      <div className="mt-8 grid grid-cols-1 gap-5 lg:grid-cols-2">
        <div>
          <h2 className="mb-3 text-sm font-bold uppercase tracking-wider text-jx-muted">
            Outgoing webhooks
          </h2>
          {webhooks.length === 0 ? (
            <EmptyState
              title="No webhooks"
              hint="Push events to your own systems with signed payloads."
            />
          ) : (
            <div className="space-y-2">
              {webhooks.map((w) => (
                <Card key={w.id} className="!p-3.5">
                  <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <div className="truncate font-medium text-white">{w.name}</div>
                      <div className="truncate text-xs text-jx-muted">{w.url}</div>
                      <div className="mt-1 text-[11px] text-jx-muted">
                        Events: {w.events.join(", ")}
                      </div>
                    </div>
                    {canManage && (
                      <button
                        onClick={() => void removeWebhook(w.id)}
                        className="text-xs text-red-400 hover:text-red-300"
                      >
                        Delete
                      </button>
                    )}
                  </div>
                </Card>
              ))}
            </div>
          )}
        </div>

        <div>
          <h2 className="mb-3 text-sm font-bold uppercase tracking-wider text-jx-muted">
            Register a webhook
          </h2>
          <Card>
            <form onSubmit={createWebhook} className="space-y-3">
              <Input
                label="Name"
                required
                value={whForm.name}
                onChange={(e) => setWhForm({ ...whForm, name: e.target.value })}
                placeholder="My CRM sync"
              />
              <Input
                label="HTTPS URL"
                type="url"
                required
                value={whForm.url}
                onChange={(e) => setWhForm({ ...whForm, url: e.target.value })}
                placeholder="https://example.com/hooks/jarvis"
              />
              <Input
                label="Events (comma separated)"
                value={whForm.events}
                onChange={(e) => setWhForm({ ...whForm, events: e.target.value })}
                hint="e.g. task.created, invoice.paid"
              />
              <Button type="submit" disabled={!canManage}>
                Create webhook
              </Button>
            </form>

            {whSecret && (
              <div className="mt-3 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200">
                <strong>Signing secret (shown once):</strong>
                <code className="mt-1 block break-all">{whSecret}</code>
                <button
                  className="mt-1 text-cyan-400 hover:underline"
                  onClick={() => void navigator.clipboard.writeText(whSecret)}
                >
                  Copy to clipboard
                </button>
              </div>
            )}
          </Card>
        </div>
      </div>

      {/* MCP tools */}
      <div className="mt-8">
        <h2 className="mb-3 text-sm font-bold uppercase tracking-wider text-jx-muted">
          MCP tool servers
        </h2>
        {mcps.length === 0 ? (
          <EmptyState
            title="No MCP servers registered"
            hint="Register an MCP server to expose extra tools to Jarvis agents."
          />
        ) : (
          <div className="space-y-2">
            {mcps.map((m) => (
              <Card key={m.id} className="!p-3.5 flex items-center justify-between gap-3">
                <div>
                  <div className="font-medium text-white">{m.name}</div>
                  <div className="text-xs text-jx-muted">
                    {m.transport} · {m.endpoint ?? m.command}
                  </div>
                </div>
                <Badge status={m.is_active ? "active" : "disabled"} />
              </Card>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

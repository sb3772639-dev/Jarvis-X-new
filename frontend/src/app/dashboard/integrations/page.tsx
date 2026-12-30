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
  Select,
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
  command: string[] | null;
  allowed_tools: string[];
  is_active: boolean;
  connection_status: string;
  last_error: string | null;
  checked_at: string | null;
  has_token: boolean;
  discovered_tools: { name: string; description: string; inputSchema: Record<string, unknown> }[];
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
  const [mcpForm, setMcpForm] = useState({
    name: "",
    transport: "http",
    endpoint: "",
    command: "",
    bearer_token: "",
  });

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
    setTimeout(() => void load(), 0);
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

  async function registerMcp(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const payload: Record<string, unknown> = {
        name: mcpForm.name,
        transport: mcpForm.transport,
        bearer_token: mcpForm.bearer_token || null,
      };
      if (mcpForm.transport === "stdio") {
        // The form holds raw JSON argv (e.g. ["npx","-y","server"]).
        let argv: unknown;
        try {
          argv = JSON.parse(mcpForm.command);
        } catch {
          throw new Error("Command must be valid JSON argv, e.g. [\"npx\", \"-y\", \"server\"].");
        }
        payload.command = argv;
      } else {
        payload.endpoint = mcpForm.endpoint;
      }
      await api("/integrations/mcp", { method: "POST", json: payload });
      setMcpForm({ name: "", transport: "http", endpoint: "", command: "", bearer_token: "" });
      setNote("MCP server registered inactive. Probe it and allow tools before activation.");
      await load();
    } catch (err) {
      setError(err instanceof ApiError || err instanceof Error ? err.message : "MCP registration failed");
    }
  }

  async function probeMcp(id: string) {
    try {
      const result = await api<{ status: string; error?: string }>(`/integrations/mcp/${id}/probe`, { method: "POST" });
      setNote(result.status === "connected" ? "MCP server probed. Review its tools before allowing them." : result.error ?? "Probe failed.");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "MCP probe failed");
    }
  }

  async function allowMcpTool(server: Mcp, toolName: string, enabled: boolean) {
    const tool_names = enabled
      ? [...new Set([...server.allowed_tools, toolName])]
      : server.allowed_tools.filter((name) => name !== toolName);
    try {
      await api(`/integrations/mcp/${server.id}/allowed-tools`, { method: "PUT", json: { tool_names } });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update allowed tools");
    }
  }

  async function toggleMcp(server: Mcp) {
    try {
      await api(`/integrations/mcp/${server.id}/toggle`, { method: "POST" });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not change MCP status");
    }
  }

  async function deleteMcp(server: Mcp) {
    if (!confirm(`Delete MCP server “${server.name}”?`)) return;
    try {
      await api(`/integrations/mcp/${server.id}`, { method: "DELETE" });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not delete MCP server");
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
        <div role="alert" className="mb-4 rounded-lg border border-zinc-500/40 bg-zinc-500/10 px-3 py-2 text-sm text-zinc-200">
          {error}
        </div>
      )}
      {note && (
        <div className="mb-4 rounded-lg border border-zinc-400/40 bg-zinc-400/8 px-3 py-2 text-sm text-zinc-200">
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
                    <div className="mt-2 text-xs text-zinc-300">{i.error}</div>
                  )}

                  {i.status === "connected" ? (
                    <div className="mt-3 flex items-center justify-between">
                      <span className="text-xs text-jx-muted">
                        {fmtDateTime(i.connected_at)}
                      </span>
                      {canManage && (
                        <button
                          onClick={() => void disconnect(i.provider)}
                          className="text-xs text-zinc-400 hover:text-zinc-300"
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
                        className="text-xs text-zinc-400 hover:text-zinc-300"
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
              <div className="mt-3 rounded-lg border border-zinc-500/40 bg-zinc-500/10 p-3 text-xs text-zinc-200">
                <strong>Signing secret (shown once):</strong>
                <code className="mt-1 block break-all">{whSecret}</code>
                <button
                  className="mt-1 text-zinc-400 hover:underline"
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
        {canManage && (
          <Card className="mb-4">
            <form onSubmit={registerMcp} className="grid gap-3 md:grid-cols-2">
              <Input label="Server name" required value={mcpForm.name} onChange={(e) => setMcpForm({ ...mcpForm, name: e.target.value })} placeholder="My tools" />
              <Select label="Transport" value={mcpForm.transport} onChange={(e) => setMcpForm({ ...mcpForm, transport: e.target.value })}>
                <option value="http">Remote — Streamable HTTP (HTTPS)</option>
                <option value="stdio">Local — stdio subprocess</option>
              </Select>
              {mcpForm.transport === "http" ? (
                <Input label="Streamable HTTP endpoint (HTTPS)" type="url" required value={mcpForm.endpoint} onChange={(e) => setMcpForm({ ...mcpForm, endpoint: e.target.value })} placeholder="https://tools.example.com/mcp" />
              ) : (
                <Input label="Command (JSON argv, spawned directly — no shell)" required value={mcpForm.command} onChange={(e) => setMcpForm({ ...mcpForm, command: e.target.value })} placeholder='["npx", "-y", "my-mcp-server"]' />
              )}
              <Input label="Bearer token (optional, HTTP only)" type="password" value={mcpForm.bearer_token} onChange={(e) => setMcpForm({ ...mcpForm, bearer_token: e.target.value })} placeholder="Stored encrypted" />
              <div className="flex items-end"><Button type="submit">Register inactive server</Button></div>
              <p className="text-xs text-jx-muted md:col-span-2">
                {mcpForm.transport === "http"
                  ? "Only HTTPS servers are accepted."
                  : "stdio runs a local process from this machine's PATH — validate the command first."}{" "}
                Probe first, choose specific tools, then activate. Each tool call still needs approval.
              </p>
            </form>
          </Card>
        )}
        {mcps.length === 0 ? (
          <EmptyState
            title="No MCP servers registered"
            hint="Register an MCP server to expose extra tools to Jarvis agents."
          />
        ) : (
          <div className="space-y-2">
            {mcps.map((m) => (
              <Card key={m.id} className="!p-3.5">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="min-w-0"><div className="font-medium text-white">{m.name}</div><div className="break-all text-xs text-jx-muted">{m.transport === "stdio" ? `stdio: ${(m.command ?? []).join(" ")}` : m.endpoint}</div><div className="mt-1 text-xs text-jx-muted">Connection: {m.connection_status}{m.checked_at ? ` · checked ${fmtDateTime(m.checked_at)}` : ""}{m.has_token ? " · token stored" : ""}</div></div>
                  <div className="flex items-center gap-3"><Badge status={m.is_active ? "active" : "disabled"} />{canManage && <><button onClick={() => void probeMcp(m.id)} className="text-xs text-zinc-300">Probe</button><button onClick={() => void toggleMcp(m)} className="text-xs text-zinc-300">{m.is_active ? "Pause" : "Activate"}</button><button onClick={() => void deleteMcp(m)} className="text-xs text-zinc-400">Delete</button></>}</div>
                </div>
                {m.last_error && <p className="mt-2 text-xs text-zinc-300">{m.last_error}</p>}
                {m.discovered_tools.length > 0 && <div className="mt-3 border-t border-white/10 pt-3"><div className="mb-2 text-xs font-semibold text-jx-muted">Choose tools Jarvis may request (approval required per call)</div><div className="grid gap-2 sm:grid-cols-2">{m.discovered_tools.map((tool) => <label key={tool.name} className="flex gap-2 rounded border border-white/10 p-2 text-xs"><input type="checkbox" disabled={!canManage || m.connection_status !== "connected"} checked={m.allowed_tools.includes(tool.name)} onChange={(e) => void allowMcpTool(m, tool.name, e.target.checked)} /><span><strong className="text-white">{tool.name}</strong><span className="block text-jx-muted">{tool.description || "No description"}</span></span></label>)}</div></div>}
              </Card>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

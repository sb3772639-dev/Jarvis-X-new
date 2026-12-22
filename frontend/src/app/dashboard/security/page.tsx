"use client";

/** Security Center — posture, audit logs, MFA, sessions. */
import { useCallback, useEffect, useState } from "react";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  SectionTitle,
  Spinner,
  StatCard,
} from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDateTime } from "@/lib/format";

type Posture = {
  mfa: { enabled: number; total_members: number };
  active_sessions: number;
  audit_events_week: number;
  failed_logins_week: number;
  pending_approvals: number;
  emergency_stop_active: boolean;
  your_role: string;
  recommendations: string[];
};

type AuditItem = {
  id: string;
  action: string;
  actor: string;
  entity: string;
  entity_id: string | null;
  detail: Record<string, unknown> | null;
  ip: string | null;
  created_at: string | null;
};

export default function SecurityPage() {
  const { me } = useAuth();
  const [posture, setPosture] = useState<Posture | null>(null);
  const [logs, setLogs] = useState<AuditItem[]>([]);
  const [actions, setActions] = useState<string[]>([]);
  const [action, setAction] = useState("");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [mfaSetup, setMfaSetup] = useState<{ secret: string; uri: string } | null>(null);
  const [mfaCode, setMfaCode] = useState("");
  const [mfaMsg, setMfaMsg] = useState("");

  const load = useCallback(async () => {
    try {
      const [p, a, act] = await Promise.all([
        api<Posture>("/security/posture"),
        api<{ items: AuditItem[]; total: number }>(
          `/security/audit-logs?limit=200${action ? `&action=${encodeURIComponent(action)}` : ""}${search ? `&actor=${encodeURIComponent(search)}` : ""}`,
        ),
        api<string[]>("/security/audit-actions").catch(() => [] as string[]),
      ]);
      setPosture(p);
      setLogs(a.items ?? []);
      setActions(Array.isArray(act) ? act : []);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [action, search]);

  useEffect(() => {
    setTimeout(() => void load(), 0);
  }, [load]);

  async function startMfa() {
    try {
      const res = await api<{ secret: string; provisioning_uri?: string }>(
        "/auth/mfa/setup",
        { method: "POST" },
      );
      setMfaSetup({ secret: res.secret, uri: res.provisioning_uri ?? "" });
      setMfaMsg("");
    } catch (err) {
      setMfaMsg(err instanceof ApiError ? err.message : "MFA setup failed");
    }
  }

  async function enableMfa(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api("/auth/mfa/enable", { method: "POST", json: { code: mfaCode } });
      setMfaMsg("✅ MFA enabled successfully.");
      setMfaSetup(null);
      setMfaCode("");
      await load();
    } catch (err) {
      setMfaMsg(err instanceof ApiError ? err.message : "Invalid code");
    }
  }

  async function disableMfa() {
    const code = prompt("Enter a current TOTP code to disable MFA:");
    if (!code) return;
    try {
      await api("/auth/mfa/disable", { method: "POST", json: { code } });
      setMfaMsg("MFA disabled.");
      await load();
    } catch (err) {
      setMfaMsg(err instanceof ApiError ? err.message : "Disable failed");
    }
  }

  if (loading) return <Spinner label="Loading security center" />;

  const mfaDone = Boolean(
    posture && posture.mfa.total_members > 0 &&
    posture.mfa.enabled >= posture.mfa.total_members,
  );

  return (
    <div>
      <SectionTitle
        title="Security Center"
        subtitle="Real posture computed from your organization's data"
      />

      {error && (
        <div role="alert" className="mb-4 rounded-lg border border-zinc-500/40 bg-zinc-500/10 px-3 py-2 text-sm text-zinc-200">
          {error}
        </div>
      )}

      {posture && (
        <>
          <div className="mb-5 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatCard
              label="MFA coverage"
              value={`${posture.mfa.enabled}/${posture.mfa.total_members}`}
              hint={mfaDone ? "All members protected" : "Enable MFA below"}
              accent={mfaDone}
            />
            <StatCard
              label="Active sessions"
              value={posture.active_sessions}
            />
            <StatCard
              label="Audit events (7d)"
              value={posture.audit_events_week}
            />
            <StatCard
              label="Failed logins (7d)"
              value={posture.failed_logins_week}
              hint={
                posture.failed_logins_week >= 5
                  ? "Review for brute-force attempts"
                  : "Normal"
              }
            />
          </div>

          {posture.recommendations.length > 0 && (
            <Card className="mb-5 border-zinc-500/30">
              <h2 className="mb-2 text-sm font-bold uppercase tracking-wider text-zinc-300">
                Recommendations
              </h2>
              <ul className="space-y-1.5 text-sm text-jx-text">
                {posture.recommendations.map((r, i) => (
                  <li key={i} className="flex gap-2">
                    <span className="text-zinc-400">▸</span>
                    {r}
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </>
      )}

      <div className="mb-5 grid grid-cols-1 gap-5 lg:grid-cols-2">
        {/* MFA */}
        <Card>
          <h2 className="mb-3 text-sm font-bold uppercase tracking-wider text-jx-muted">
            Two-factor authentication
          </h2>
          {me?.user.mfa_enabled ? (
            <div className="space-y-3">
              <Badge status="active" label="MFA enabled" />
              <p className="text-sm text-jx-muted">
                Your account requires a rotating 6-digit code at sign-in.
              </p>
              <Button variant="danger" onClick={() => void disableMfa()}>
                Disable MFA
              </Button>
            </div>
          ) : mfaSetup ? (
            <form onSubmit={enableMfa} className="space-y-3">
              <p className="text-sm text-jx-muted">
                Add this secret to your authenticator app (Google Authenticator,
                Authy, 1Password…):
              </p>
              <code className="block break-all rounded-lg bg-black/40 p-3 font-mono text-sm text-zinc-300">
                {mfaSetup.secret}
              </code>
              {mfaSetup.uri && (
                <a
                  href={mfaSetup.uri}
                  target="_blank"
                  rel="noreferrer"
                  className="text-xs text-zinc-400 hover:underline"
                >
                  Or open the provisioning URI directly →
                </a>
              )}
              <input
                className="jx-input"
                inputMode="numeric"
                maxLength={8}
                placeholder="123456"
                value={mfaCode}
                onChange={(e) => setMfaCode(e.target.value)}
                aria-label="TOTP code"
              />
              <div className="flex gap-2">
                <Button type="submit">Verify & enable</Button>
                <Button type="button" variant="ghost" onClick={() => setMfaSetup(null)}>
                  Cancel
                </Button>
              </div>
            </form>
          ) : (
            <div className="space-y-3">
              <p className="text-sm text-jx-muted">
                Protect your account with a time-based one-time password.
              </p>
              <Button onClick={() => void startMfa()}>Set up MFA</Button>
            </div>
          )}
          {mfaMsg && <p className="mt-2 text-sm text-zinc-300">{mfaMsg}</p>}
        </Card>

        {/* Emergency stop status */}
        <Card>
          <h2 className="mb-3 text-sm font-bold uppercase tracking-wider text-jx-muted">
            Emergency stop
          </h2>
          <div className="space-y-3">
            {posture?.emergency_stop_active ? (
              <Badge status="rejected" label="ACTIVE — agents halted" />
            ) : (
              <Badge status="active" label="Off — agents running" />
            )}
            <p className="text-sm text-jx-muted">
              The kill switch immediately halts all autonomous agent execution
              organization-wide. Toggle it from{" "}
              <a href="/dashboard/agents" className="text-zinc-400 hover:underline">
                Agents & Runs
              </a>
              .
            </p>
          </div>
        </Card>
      </div>

      {/* Audit log */}
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-bold uppercase tracking-wider text-jx-muted">
          Audit log
        </h2>
        <div className="flex flex-1 flex-wrap gap-2">
          <select
            className="jx-input !w-auto !py-1.5 !text-xs"
            value={action}
            onChange={(e) => setAction(e.target.value)}
            aria-label="Filter by action"
          >
            <option value="">All actions</option>
            {actions.map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </select>
          <input
            className="jx-input !w-44 !py-1.5 !text-xs"
            placeholder="Filter by actor…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            aria-label="Filter by actor"
          />
          <Button variant="ghost" onClick={() => void load()}>
            ↻ Refresh
          </Button>
        </div>
      </div>

      {logs.length === 0 ? (
        <EmptyState title="No audit entries" hint="Actions will be recorded here." />
      ) : (
        <Card className="!p-0 overflow-x-auto">
          <table className="jx-table">
            <thead>
              <tr>
                <th>When</th>
                <th>Action</th>
                <th>Actor</th>
                <th>Entity</th>
                <th>IP</th>
                <th>Detail</th>
              </tr>
            </thead>
            <tbody>
              {logs.map((l) => (
                <tr key={l.id}>
                  <td className="whitespace-nowrap text-xs text-jx-muted">
                    {fmtDateTime(l.created_at)}
                  </td>
                  <td>
                    <span className="font-mono text-xs text-zinc-300">
                      {l.action}
                    </span>
                  </td>
                  <td className="text-sm text-jx-text">
                    {l.actor?.slice(0, 8) ?? "—"}
                  </td>
                  <td className="text-xs text-jx-muted">
                    {l.entity}
                    {l.entity_id ? ` · ${l.entity_id.slice(0, 8)}` : ""}
                  </td>
                  <td className="text-xs text-jx-muted">{l.ip ?? "—"}</td>
                  <td className="max-w-64">
                    <pre className="truncate text-[11px] text-jx-muted">
                      {l.detail ? JSON.stringify(l.detail) : "—"}
                    </pre>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}

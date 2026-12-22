"use client";

/** Team & Roles — members, invitations, role changes, sessions. */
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
import { fmtDateTime } from "@/lib/format";

type Member = {
  membership_id: string;
  user_id: string;
  email: string;
  full_name: string;
  role: string;
  status: string;
  title: string | null;
  mfa_enabled: boolean;
  last_login_at: string | null;
};

type Session = {
  id: string;
  ip: string | null;
  user_agent: string | null;
  created_at: string | null;
  expires_at: string | null;
  revoked_at: string | null;
};

const ROLES = ["viewer", "employee", "manager", "admin"] as const;

const ROLE_DESC: Record<string, string> = {
  viewer: "Read-only access to most modules",
  employee: "Day-to-day work: tasks, own records, AI chat",
  manager: "Approvals, team oversight, CRM/HR management",
  admin: "Full administration incl. billing & security",
  owner: "Everything + ownership transfer & deletion",
};

export default function TeamPage() {
  const { me, can, refreshMe } = useAuth();
  const [members, setMembers] = useState<Member[]>([]);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [inviteOpen, setInviteOpen] = useState(false);
  const [invite, setInvite] = useState({ email: "", role: "employee" });
  const [inviteResult, setInviteResult] = useState<{
    invite_url: string;
    delivery: string;
  } | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [m, s] = await Promise.all([
        api<Member[]>("/orgs/members"),
        api<Session[]>("/orgs/sessions").catch(() => [] as Session[]),
      ]);
      setMembers(Array.isArray(m) ? m : []);
      setSessions(Array.isArray(s) ? s : []);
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

  async function sendInvite(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const res = await api<{ invite_url: string; delivery: string }>(
        "/orgs/members/invite",
        { method: "POST", json: invite },
      );
      setInviteResult(res);
      setInviteOpen(false);
      setInvite({ email: "", role: "employee" });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Invite failed");
    } finally {
      setBusy(false);
    }
  }

  async function changeRole(m: Member, role: string) {
    try {
      await api(`/orgs/members/${m.membership_id}/role`, {
        method: "POST",
        json: { role },
      });
      setMembers((ms) =>
        ms.map((x) => (x.membership_id === m.membership_id ? { ...x, role } : x)),
      );
      if (m.user_id === me?.user.id) await refreshMe();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Role change failed");
    }
  }

  async function removeMember(m: Member) {
    if (!confirm(`Remove ${m.full_name} from this organization?`)) return;
    try {
      await api(`/orgs/members/${m.membership_id}`, { method: "DELETE" });
      setMembers((ms) => ms.filter((x) => x.membership_id !== m.membership_id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Remove failed");
    }
  }

  async function revokeSession(id: string) {
    try {
      await api(`/orgs/sessions/${id}`, { method: "DELETE" });
      setSessions((ss) => ss.filter((s) => s.id !== id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Revoke failed");
    }
  }

  if (loading) return <Spinner label="Loading team" />;

  return (
    <div>
      <SectionTitle
        title="Team & Roles"
        subtitle={`${members.length} member${members.length === 1 ? "" : "s"} · RBAC with rank-limited invitations`}
        action={
          can("member.invite") ? (
            <Button onClick={() => setInviteOpen(true)}>+ Invite member</Button>
          ) : undefined
        }
      />

      {error && (
        <div role="alert" className="mb-4 rounded-lg border border-zinc-500/40 bg-zinc-500/10 px-3 py-2 text-sm text-zinc-200">
          {error}
        </div>
      )}

      {inviteResult && (
        <div className="mb-4 rounded-xl border border-zinc-400/40 bg-zinc-400/8 p-4 text-sm">
          <div className="font-semibold text-zinc-300">
            Invitation created ({inviteResult.delivery === "email_queued"
              ? "email queued"
              : "copy the link manually"})
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <code className="break-all rounded bg-black/30 px-2 py-1 text-xs">
              {inviteResult.invite_url}
            </code>
            <Button
              variant="ghost"
              onClick={() => void navigator.clipboard.writeText(inviteResult.invite_url)}
            >
              Copy
            </Button>
            <Button variant="ghost" onClick={() => setInviteResult(null)}>
              Dismiss
            </Button>
          </div>
          <p className="mt-2 text-xs text-jx-muted">
            Without SMTP configured, no email is sent — share this link yourself.
          </p>
        </div>
      )}

      <Card className="mb-5 !p-0 overflow-x-auto">
        <table className="jx-table">
          <thead>
            <tr>
              <th>Member</th>
              <th>Role</th>
              <th>MFA</th>
              <th>Last login</th>
              <th aria-label="Actions" />
            </tr>
          </thead>
          <tbody>
            {members.map((m) => (
              <tr key={m.membership_id}>
                <td>
                  <div className="font-medium text-white">{m.full_name}</div>
                  <div className="text-xs text-jx-muted">{m.email}</div>
                </td>
                <td>
                  {can("member.edit") && m.role !== "owner" ? (
                    <select
                      className="jx-input !w-auto !py-1 !text-xs"
                      value={m.role}
                      onChange={(e) => void changeRole(m, e.target.value)}
                      aria-label={`Role for ${m.full_name}`}
                    >
                      {[...ROLES, "owner"].map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <Badge status="active" label={m.role} />
                  )}
                  <div className="mt-0.5 max-w-48 truncate text-[11px] text-jx-muted">
                    {ROLE_DESC[m.role]}
                  </div>
                </td>
                <td>
                  {m.mfa_enabled ? (
                    <Badge status="active" label="on" />
                  ) : (
                    <Badge status="pending" label="off" />
                  )}
                </td>
                <td className="text-sm text-jx-muted">
                  {fmtDateTime(m.last_login_at)}
                </td>
                <td className="text-right">
                  {can("member.remove") &&
                    m.role !== "owner" &&
                    m.user_id !== me?.user.id && (
                      <button
                        onClick={() => void removeMember(m)}
                        className="text-xs text-zinc-400 hover:text-zinc-300"
                      >
                        Remove
                      </button>
                    )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      {/* Active sessions */}
      <h2 className="mb-3 text-sm font-bold uppercase tracking-wider text-jx-muted">
        Your active sessions
      </h2>
      {sessions.length === 0 ? (
        <EmptyState title="No session data" hint="Sessions will be listed here." />
      ) : (
        <div className="space-y-2">
          {sessions.map((s) => (
            <div
              key={s.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-jx-line px-3 py-2.5 text-sm"
            >
              <div className="min-w-0">
                <div className="truncate text-jx-text">
                  {s.ip ?? "unknown IP"} ·{" "}
                  <span className="text-jx-muted">
                    {(s.user_agent ?? "unknown client").slice(0, 60)}
                  </span>
                </div>
                <div className="text-xs text-jx-muted">
                  Started {fmtDateTime(s.created_at)}
                </div>
              </div>
              {s.revoked_at ? (
                <Badge status="expired" label="revoked" />
              ) : (
                <button
                  onClick={() => void revokeSession(s.id)}
                  className="text-xs text-zinc-400 hover:text-zinc-300"
                >
                  Revoke
                </button>
              )}
            </div>
          ))}
        </div>
      )}

      <Modal
        open={inviteOpen}
        title="Invite a team member"
        onClose={() => setInviteOpen(false)}
      >
        <form onSubmit={sendInvite} className="space-y-4">
          <Input
            label="Email"
            type="email"
            required
            value={invite.email}
            onChange={(e) => setInvite({ ...invite, email: e.target.value })}
            placeholder="teammate@company.com"
          />
          <Select
            label="Role"
            value={invite.role}
            onChange={(e) => setInvite({ ...invite, role: e.target.value })}
          >
            {ROLES.map((r) => (
              <option key={r} value={r}>
                {r} — {ROLE_DESC[r]}
              </option>
            ))}
          </Select>
          <p className="text-xs text-jx-muted">
            You cannot invite anyone at or above your own role.
          </p>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => setInviteOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy}>
              {busy ? "Creating…" : "Create invitation"}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}

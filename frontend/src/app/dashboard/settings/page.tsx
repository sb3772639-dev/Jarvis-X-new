"use client";

/** Settings — organization profile, desktop agent pairing, about. */
import { useEffect, useState } from "react";
import {
  Badge,
  Button,
  Card,
  Input,
  SectionTitle,
  Select,
  SuccessNote,
  ErrorNote,
} from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";

type Org = {
  id: string;
  name: string;
  slug: string;
  industry: string | null;
  country: string | null;
  locale: string;
  is_active: boolean;
  created_at: string | null;
  active_members: number;
  departments: number;
  your_role: string;
};

export default function SettingsPage() {
  const { me, can } = useAuth();
  const [org, setOrg] = useState<Org | null>(null);
  const [form, setForm] = useState({ name: "", industry: "", country: "", locale: "en" });
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [desktopToken, setDesktopToken] = useState<{
    token: string;
    expires_in_days: number;
  } | null>(null);
  const [tokenErr, setTokenErr] = useState("");

  useEffect(() => {
    api<Org>("/orgs/current")
      .then((o) => {
        setOrg(o);
        setForm({
          name: o.name,
          industry: o.industry ?? "",
          country: o.country ?? "",
          locale: o.locale,
        });
      })
      .catch((e) => setErr(e instanceof Error ? e.message : "Failed to load"));
  }, []);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg("");
    setErr("");
    try {
      await api("/orgs/current", {
        method: "PATCH",
        json: {
          name: form.name,
          industry: form.industry || null,
          country: form.country || null,
          locale: form.locale,
        },
      });
      setMsg("✅ Organization profile saved.");
    } catch (ex) {
      setErr(ex instanceof ApiError ? ex.message : "Save failed");
    } finally {
      setBusy(false);
    }
  }

  async function issueDesktopToken() {
    setTokenErr("");
    try {
      const res = await api<{ token: string; expires_in_days: number }>(
        "/agents/desktop-token",
        { method: "POST" },
      );
      setDesktopToken(res);
    } catch (ex) {
      setTokenErr(
        ex instanceof ApiError
          ? ex.message
          : "Failed to issue token",
      );
    }
  }

  return (
    <div>
      <SectionTitle
        title="Settings"
        subtitle="Organization profile, desktop agent pairing and platform info"
      />

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        {/* Org profile */}
        <Card>
          <h2 className="mb-4 text-sm font-bold uppercase tracking-wider text-jx-muted">
            Organization profile
          </h2>
          <form onSubmit={save} className="space-y-4">
            <SuccessNote message={msg} />
            <ErrorNote message={err} />
            <Input
              label="Organization name"
              required
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
            <Input
              label="Industry"
              value={form.industry}
              onChange={(e) => setForm({ ...form, industry: e.target.value })}
              placeholder="e.g. Manufacturing, Retail, Software"
            />
            <div className="grid grid-cols-2 gap-3">
              <Input
                label="Country (ISO-2)"
                maxLength={2}
                value={form.country}
                onChange={(e) =>
                  setForm({ ...form, country: e.target.value.toUpperCase() })
                }
                placeholder="PK"
              />
              <Select
                label="Default locale"
                value={form.locale}
                onChange={(e) => setForm({ ...form, locale: e.target.value })}
              >
                <option value="en">English</option>
                <option value="roman_ur">Roman Urdu</option>
                <option value="ur">اردو (Urdu)</option>
              </Select>
            </div>
            <div className="flex justify-end">
              <Button type="submit" disabled={busy}>
                {busy ? "Saving…" : "Save changes"}
              </Button>
            </div>
          </form>

          {org && (
            <div className="mt-4 grid grid-cols-2 gap-3 border-t border-jx-line pt-4 text-sm">
              <div>
                <div className="text-xs uppercase tracking-wide text-jx-muted">Slug</div>
                <div className="font-mono text-white">{org.slug}</div>
              </div>
              <div>
                <div className="text-xs uppercase tracking-wide text-jx-muted">Members</div>
                <div className="text-white">{org.active_members}</div>
              </div>
              <div>
                <div className="text-xs uppercase tracking-wide text-jx-muted">
                  Your role
                </div>
                <Badge status="active" label={org.your_role} />
              </div>
              <div>
                <div className="text-xs uppercase tracking-wide text-jx-muted">Since</div>
                <div className="text-white">
                  {org.created_at ? new Date(org.created_at).toLocaleDateString() : "—"}
                </div>
              </div>
            </div>
          )}
        </Card>

        <div className="space-y-5">
          {/* Desktop agent */}
          <Card>
            <h2 className="mb-2 text-sm font-bold uppercase tracking-wider text-jx-muted">
              Windows desktop agent
            </h2>
            <p className="text-sm text-jx-muted">
              Pair the local desktop agent (<code>desktop/agent.py</code>) to let
              Jarvis run <strong>approved</strong> computer-control actions on
              this machine. Every action still needs a human approval, and the
              emergency stop halts dispatch instantly.
            </p>

            {tokenErr && <div className="mt-3"><ErrorNote message={tokenErr} /></div>}

            {!desktopToken ? (
              <Button
                className="mt-3"
                onClick={() => void issueDesktopToken()}
                disabled={!can("computer.use")}
              >
                Issue pairing token
              </Button>
            ) : (
              <div className="mt-3 rounded-lg border border-cyan-400/40 bg-cyan-400/8 p-3 text-xs">
                <div className="font-semibold text-cyan-300">
                  Pairing token (valid {desktopToken.expires_in_days} days) —
                  shown once
                </div>
                <code className="mt-1.5 block break-all text-jx-text">
                  {desktopToken.token}
                </code>
                <div className="mt-2 flex gap-2">
                  <Button
                    variant="ghost"
                    onClick={() =>
                      void navigator.clipboard.writeText(desktopToken.token)
                    }
                  >
                    Copy
                  </Button>
                  <Button variant="ghost" onClick={() => setDesktopToken(null)}>
                    Dismiss
                  </Button>
                </div>
                <p className="mt-2 text-[11px] text-jx-muted">
                  Run on your PC:{" "}
                  <code>
                    python desktop\agent.py --pair --server http://localhost:8000
                  </code>{" "}
                  and paste this token when asked.
                </p>
              </div>
            )}

            {!can("computer.use") && (
              <p className="mt-2 text-xs text-jx-muted">
                Requires the <code>computer.use</code> permission (admin/owner).
              </p>
            )}
          </Card>

          {/* About */}
          <Card>
            <h2 className="mb-2 text-sm font-bold uppercase tracking-wider text-jx-muted">
              About this workspace
            </h2>
            <dl className="space-y-2 text-sm">
              <div className="flex justify-between">
                <dt className="text-jx-muted">Signed in as</dt>
                <dd className="text-white">{me?.user.email}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-jx-muted">Organization</dt>
                <dd className="text-white">{me?.organization.name}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-jx-muted">Role</dt>
                <dd className="text-white">{me?.role}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-jx-muted">MFA</dt>
                <dd>
                  <Badge
                    status={me?.user.mfa_enabled ? "active" : "pending"}
                    label={me?.user.mfa_enabled ? "enabled" : "disabled"}
                  />
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-jx-muted">Interface language</dt>
                <dd className="text-white">{me?.organization.locale}</dd>
              </div>
            </dl>
            <p className="mt-4 text-xs text-jx-muted">
              JARVIS X Enterprise v0.1.0 · multi-tenant AI operating platform ·
              your data never leaves your organization&apos;s isolation boundary.
            </p>
          </Card>
        </div>
      </div>
    </div>
  );
}

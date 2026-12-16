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

  // Operating mode (spec Part 28): research / assisted / authorized
  type ModeInfo = { label: string; summary: string; detail: string };
  const [modeData, setModeData] = useState<{
    mode: string;
    modes: string[];
    info: Record<string, ModeInfo>;
  } | null>(null);
  const [modeForm, setModeForm] = useState({ mode: "assisted", password: "" });
  const [modeMsg, setModeMsg] = useState("");
  const [modeErr, setModeErr] = useState("");
  const [modeBusy, setModeBusy] = useState(false);

  useEffect(() => {
    api<{ mode: string; modes: string[]; info: Record<string, ModeInfo> }>(
      "/orgs/mode",
    )
      .then((m) => {
        setModeData(m);
        setModeForm({ mode: m.mode, password: "" });
      })
      .catch(() => setModeErr("Operating mode load nahi hua."));
  }, []);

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

  async function changeMode(e: React.FormEvent) {
    e.preventDefault();
    setModeBusy(true);
    setModeMsg("");
    setModeErr("");
    try {
      const res = await api<{ mode: string; changed: boolean }>("/orgs/mode", {
        method: "POST",
        json: { mode: modeForm.mode, password: modeForm.password },
      });
      setModeData((d) => (d ? { ...d, mode: res.mode } : d));
      setModeForm({ mode: res.mode, password: "" });
      setModeMsg(
        res.changed
          ? `✅ Mode changed → ${res.mode}.`
          : "Wahi mode pehle se set hai.",
      );
    } catch (ex) {
      setModeErr(ex instanceof ApiError ? ex.message : "Mode change failed");
    } finally {
      setModeBusy(false);
    }
  }

  return (
    <div>
      <SectionTitle
        title="Settings"
        subtitle="Organization profile, operating mode (research / assisted / authorized), desktop agent pairing and platform info"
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
          {/* Operating mode (spec Part 28) */}
          <Card>
            <h2 className="mb-2 text-sm font-bold uppercase tracking-wider text-jx-muted">
              Operating mode — JARVIS ke 3 modes
            </h2>

            <div className="space-y-2">
              {(modeData?.modes ?? []).map((m) => {
                const info = modeData?.info?.[m];
                const active = modeData?.mode === m;
                return (
                  <div
                    key={m}
                    className={`rounded-lg border p-2.5 ${
                      active
                        ? "border-zinc-400/50 bg-zinc-400/5"
                        : "border-white/10"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-semibold text-white">
                        {info?.label || m}
                      </span>
                      {active ? (
                        <Badge status="active" label="current" />
                      ) : null}
                    </div>
                    <p className="mt-0.5 text-xs text-jx-muted">
                      {info?.summary}
                    </p>
                    <p className="mt-1 text-[11px] text-jx-muted/80">
                      {info?.detail}
                    </p>
                  </div>
                );
              })}
              {!modeData && (
                <p className="text-xs text-jx-muted">Mode load ho raha hai…</p>
              )}
            </div>

            <form
              onSubmit={changeMode}
              className="mt-4 space-y-3 border-t border-jx-line pt-4"
            >
              <SuccessNote message={modeMsg} />
              <ErrorNote message={modeErr} />
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <Select
                  label="Naya mode"
                  value={modeForm.mode}
                  onChange={(e) =>
                    setModeForm({ ...modeForm, mode: e.target.value })
                  }
                  disabled={modeBusy || !can("org.edit")}
                >
                  {(modeData?.modes ?? []).map((m) => (
                    <option key={m} value={m}>
                      {modeData?.info?.[m]?.label || m}
                    </option>
                  ))}
                </Select>
                <Input
                  type="password"
                  label="Account password *"
                  value={modeForm.password}
                  onChange={(e) =>
                    setModeForm({ ...modeForm, password: e.target.value })
                  }
                  placeholder="Mode change ke liye zaroori"
                  autoComplete="current-password"
                />
              </div>
              <div className="flex justify-end">
                <Button
                  type="submit"
                  disabled={
                    modeBusy ||
                    !can("org.edit") ||
                    !modeForm.password ||
                    !modeForm.mode
                  }
                >
                  {modeBusy ? "Changing…" : "Mode change karo"}
                </Button>
              </div>
            </form>
            {!can("org.edit") && (
              <p className="mt-2 text-xs text-jx-muted">
                Mode change requires <code>org.edit</code> (admin/owner).
              </p>
            )}
            <p className="mt-3 text-xs text-jx-muted">
              Mode sirf JARVIS (agent) par lagta hai — aap khud Approvals,
              Social aur Trading pages se hamesha full control me ho. E-stop
              (Ctrl+Alt+Shift+E) aur live-trading authorize-live gate hamesha
              alag rehte hain; paper trading default hai.
            </p>
          </Card>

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
              <div className="mt-3 rounded-lg border border-zinc-400/40 bg-zinc-400/8 p-3 text-xs">
                <div className="font-semibold text-zinc-300">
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

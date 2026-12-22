"use client";

/** Computer Control — real capability catalog + approval queue + e-stop
 * state (spec Part 14/22). Every action runs only after a server
 * approval AND the desktop agent's local policy allow. */
import { useCallback, useEffect, useState } from "react";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorNote,
  SectionTitle,
  Spinner,
  SuccessNote,
} from "@/components/ui";
import { ApiError, api } from "@/lib/api";

type CapableAction = { action: string; description: string };

type Catalog = {
  actions: CapableAction[];
  requires_approval: boolean;
  local_policy_can_deny: boolean;
  note: string;
};

type Approval = {
  id: string;
  action: string;
  target: string;
  status: string;
  risk_level: string;
  requested_by_label: string | null;
  decided_by: string | null;
  reason: string | null;
  created_at: string | null;
  payload: Record<string, unknown>;
};

type StopState = { active: boolean; reason: string | null; activated_at: string | null };

function errText(e: unknown): string {
  if (e instanceof ApiError) return e.detail || `Failed (${e.status})`;
  return e instanceof Error ? e.message : "Something went wrong";
}

export default function ComputerPage() {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [stop, setStop] = useState<StopState | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [cat, apps, estop] = await Promise.all([
        api<Catalog>("/agents/desktop-actions"),
        api<Approval[]>("/agents/approvals?status=all&limit=50"),
        api<StopState>("/agents/emergency-stop").catch(() => null),
      ]);
      setCatalog(cat);
      setApprovals(apps.filter((a) => a.action === "computer_control"));
      setStop(estop);
      setError("");
    } catch (e) {
      setError(errText(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setTimeout(() => void load(), 0);
  }, [load]);

  async function activateStop() {
    if (
      !window.confirm(
        "Emergency Stop activate karein? Naye automation tasks, trading " +
          "orders aur background workflows ruk jayenge. Resume sirf " +
          "dashboard se authenticated hoga.",
      )
    )
      return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api("/agents/emergency-stop", {
        method: "POST",
        json: { active: true, reason: "Computer Control page se" },
      });
      setNotice("Emergency Stop ACTIVE — sab naye kaam block hain.");
      await load();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <Spinner label="Computer control status load ho raha hai" />;

  const pending = approvals.filter((a) => a.status === "pending");

  return (
    <div className="space-y-6">
      <SectionTitle
        title="🖥 Computer Control"
        subtitle="JARVIS laptop ke andar asli actions karta hai — lekin HAR action server approval + desktop agent ki local policy se guzarta hai. Yahan capability list aur approval queue hai."
      />

      {error ? <ErrorNote message={error} /> : null}
      {notice ? <SuccessNote message={notice} /> : null}

      {stop?.active ? (
        <div className="rounded-lg border border-zinc-500/40 bg-zinc-500/10 p-4 text-sm text-zinc-200">
          <b>⛔ EMERGENCY STOP ACTIVE</b> — {stop.reason || "koi reason nahi"}{" "}
          {stop.activated_at
            ? `(since ${new Date(stop.activated_at).toLocaleString()})`
            : ""}
          . Naye computer-control jobs dispatch nahi honge. Resume sirf
          Security Center se hota hai.
        </div>
      ) : null}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card>
          <h3 className="mb-2 font-bold">Approval queue</h3>
          <p className="text-3xl font-bold text-zinc-300">
            {pending.length}
          </p>
          <p className="text-xs text-jx-muted">
            pending computer-control approvals (Approvals page se decide
            hon)
          </p>
        </Card>
        <Card>
          <h3 className="mb-2 font-bold">Recent computer-control jobs</h3>
          <p className="text-3xl font-bold text-zinc-300">
            {approvals.length}
          </p>
          <p className="text-xs text-jx-muted">
            last 50 approvals (sab statuses)
          </p>
        </Card>
        <Card>
          <h3 className="mb-2 font-bold">Emergency Stop</h3>
          <div className="mt-1">
            <Button
              variant="ghost"
              disabled={busy || stop?.active}
              onClick={() => void activateStop()}
            >
              {stop?.active ? "Already active" : "Activate e-stop"}
            </Button>
          </div>
          <p className="mt-2 text-xs text-jx-muted">
            Shortcut: <code>Ctrl+Alt+Shift+E</code> (voice tray se)
          </p>
        </Card>
      </div>

      <Card>
        <h3 className="mb-3 font-bold">
          Supported actions ({catalog?.actions.length ?? 0})
        </h3>
        {!catalog ? (
          <ErrorNote message="Capability catalog load nahi hua." />
        ) : (
          <>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {catalog.actions.map((a) => (
                <div
                  key={a.action}
                  className="rounded-lg border border-white/10 p-2.5"
                >
                  <div className="font-mono text-sm font-semibold text-zinc-300">
                    {a.action}
                  </div>
                  <div className="text-xs text-jx-muted">{a.description}</div>
                </div>
              ))}
            </div>
            <p className="mt-3 text-xs text-jx-muted">{catalog.note}</p>
            <p className="mt-1 text-xs text-jx-muted">
              Har action par: server approval {catalog.requires_approval ? "✅" : "❌"}{" "}
              + local policy deny kar sakta hai{" "}
              {catalog.local_policy_can_deny ? "✅" : "❌"}. Unknown action =
              fail closed.
            </p>
          </>
        )}
      </Card>

      <Card>
        <h3 className="mb-3 font-bold">Computer-control approvals</h3>
        {approvals.length === 0 ? (
          <EmptyState
            title="Koi computer-control job nahi"
            hint="Voice/text se 'open notepad' ya 'read C:\...' jaisi command do — approval banega, phir yahan dikhega."
          />
        ) : (
          <div className="space-y-2">
            {approvals.map((a) => {
              const payload = a.payload || {};
              return (
                <div
                  key={a.id}
                  className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-white/10 p-3"
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-sm font-semibold text-zinc-300">
                        {String(payload.action || a.target || "action")}
                      </span>
                      <Badge
                        status={
                          a.status === "approved"
                            ? "success"
                            : a.status === "pending"
                              ? "warning"
                              : a.status === "rejected"
                                ? "error"
                                : "info"
                        }
                        label={a.status}
                      />
                      {a.risk_level ? (
                        <Badge status="info" label={`risk: ${a.risk_level}`} />
                      ) : null}
                    </div>
                    <p className="mt-1 break-all text-sm text-jx-muted">
                      target: {String(payload.target || "—")}
                    </p>
                    <p className="text-[11px] text-jx-muted">
                      {a.created_at
                        ? new Date(a.created_at).toLocaleString()
                        : ""}
                      {a.decided_by ? ` · decided by ${a.decided_by}` : ""}
                      {a.reason ? ` · ${a.reason}` : ""}
                    </p>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Card>
    </div>
  );
}

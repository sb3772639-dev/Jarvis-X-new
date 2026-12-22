"use client";

/** Approvals Center — human-in-the-loop gate for sensitive agent actions. */
import { useCallback, useEffect, useState } from "react";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  SectionTitle,
  Spinner,
} from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDateTime } from "@/lib/format";

type Approval = {
  id: string;
  action: string;
  target: string | null;
  status: string;
  risk_level: string;
  requested_by_label: string | null;
  payload: Record<string, unknown> | string;
  reason: string | null;
  created_at: string;
  decided_at: string | null;
  can_decide?: boolean;
};

const FILTERS = ["pending", "approved", "rejected"] as const;

export default function ApprovalsPage() {
  const { can } = useAuth();
  const [items, setItems] = useState<Approval[]>([]);
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("pending");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");

  const load = useCallback(async () => {
    try {
      const data = await api<Approval[]>(`/agents/approvals?status=${filter}`);
      setItems(data);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [filter]);

  useEffect(() => {
    setTimeout(() => void load(), 0);
  }, [load]);

  async function decide(id: string, decision: "approved" | "rejected") {
    try {
      await api(`/agents/approvals/${id}/decide`, {
        method: "POST",
        json: { decision, reason: note || undefined },
      });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Decision failed");
    }
  }

  if (loading) return <Spinner label="Loading approvals" />;

  return (
    <div>
      <SectionTitle
        title="Approvals Center"
        subtitle="Every sensitive action (email, delete, payment, computer control) waits here for a human."
      />

      <div className="mb-4 flex gap-2">
        {FILTERS.map((f) => (
          <button
            key={f}
            onClick={() => setFilter(f)}
            className={`jx-btn !py-1.5 !text-sm ${
              filter === f ? "jx-btn-primary" : "jx-btn-ghost"
            }`}
          >
            {f}
          </button>
        ))}
      </div>

      {error && (
        <div role="alert" className="mb-4 rounded-lg border border-zinc-500/40 bg-zinc-500/10 px-3 py-2 text-sm text-zinc-200">
          {error}
        </div>
      )}

      {items.length === 0 ? (
        <EmptyState
          title={`No ${filter} approvals`}
          hint="When an agent requests a sensitive action, it will appear here before anything happens."
        />
      ) : (
        <div className="space-y-3">
          {items.map((a) => {
            let payload: Record<string, unknown> = {};
            if (typeof a.payload === "string") {
              try {
                payload = JSON.parse(a.payload) as Record<string, unknown>;
              } catch {
                payload = { raw: a.payload };
              }
            } else {
              payload = a.payload ?? {};
            }
            return (
              <Card key={a.id}>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-white">
                        {a.action.replace(/_/g, " ")}
                      </span>
                      <Badge
                        status={
                          a.risk_level === "high" || a.risk_level === "critical"
                            ? "rejected"
                            : "pending"
                        }
                        label={`${a.risk_level} risk`}
                      />
                      <Badge status={a.status} />
                    </div>
                    {a.target ? (
                      <div className="mt-1 truncate text-sm text-jx-muted">
                        Target: <span className="text-jx-text">{a.target}</span>
                      </div>
                    ) : null}
                    <div className="mt-1 text-xs text-jx-muted">
                      Requested by {a.requested_by_label ?? "agent"} ·{" "}
                      {fmtDateTime(a.created_at)}
                    </div>
                    {Object.keys(payload).length > 0 && (
                      <pre className="mt-2 max-h-32 overflow-auto rounded-lg bg-black/30 p-2 text-[11px] text-jx-muted">
                        {JSON.stringify(payload, null, 2)}
                      </pre>
                    )}
                    {a.reason ? (
                      <div className="mt-2 text-sm text-zinc-200">
                        Reason: {a.reason}
                      </div>
                    ) : null}
                  </div>

                  {a.status === "pending" && can("approval.decide") && (
                    <div className="flex gap-2">
                      <Button
                        variant="ghost"
                        onClick={() => void decide(a.id, "rejected")}
                      >
                        Reject
                      </Button>
                      <Button onClick={() => void decide(a.id, "approved")}>
                        Approve
                      </Button>
                    </div>
                  )}
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {filter === "pending" && items.length > 0 && can("approval.decide") && (
        <div className="mt-4">
          <label className="block">
            <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-jx-muted">
              Optional note for all decisions
            </span>
            <input
              className="jx-input"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="e.g. reviewed and verified"
            />
          </label>
        </div>
      )}
    </div>
  );
}

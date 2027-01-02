"use client";

/** WhatsApp — dedicated messaging page: honest provider status, pending
 *  approval-gated sends, recent send audit trail, setup guidance.
 *  Yahan koi send nahi hota — send hamesha AI Chat / approvals se hota hai
 *  (human approval non-negotiable). */
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Badge,
  Card,
  EmptyState,
  ErrorNote,
  SectionTitle,
  Spinner,
} from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDateTime } from "@/lib/format";

type WaStatus = {
  configured?: boolean;
  status?: string;
  hint?: string;
  provider?: string;
};

type OutreachStatus = {
  whatsapp?: WaStatus;
};

type Approval = {
  id: string;
  action: string;
  target: string;
  status: string;
  risk_level: string;
  requested_by_label: string | null;
  created_at: string | null;
};

type AuditItem = {
  id: string;
  action: string;
  entity: string | null;
  detail: string | null;
  created_at: string | null;
};

function parseDetail(raw: string | null): Record<string, unknown> {
  if (!raw) return {};
  try {
    const d = JSON.parse(raw);
    return d && typeof d === "object" ? (d as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}

export default function WhatsAppPage() {
  const { can } = useAuth();
  const canSeeAudit = can("security.view");

  const [status, setStatus] = useState<WaStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [pending, setPending] = useState<Approval[]>([]);
  const [pendingNote, setPendingNote] = useState("");
  const [recent, setRecent] = useState<AuditItem[]>([]);
  const [recentNote, setRecentNote] = useState("");

  const load = useCallback(async () => {
    try {
      const s = await api<OutreachStatus>("/outreach/status");
      setStatus(s.whatsapp ?? null);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load status");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setTimeout(() => void load(), 0);
  }, [load]);

  // pending approval-gated WhatsApp sends (display only — decide on Approvals)
  useEffect(() => {
    let alive = true;
    setTimeout(() => {
      void api<Approval[]>("/agents/approvals?status=pending&limit=50")
        .then((list) => {
          if (!alive) return;
          setPending(
            (Array.isArray(list) ? list : []).filter(
              (a) => a.action === "whatsapp_send",
            ),
          );
        })
        .catch(() => {
          if (alive) setPendingNote("Approvals load nahi hue — Approvals page dekhein.");
        });
    }, 0);
    return () => {
      alive = false;
    };
  }, []);

  // recent WhatsApp sends from the audit trail (needs security.view)
  useEffect(() => {
    if (!canSeeAudit) return; // note rendered inline in JSX below
    let alive = true;
    setTimeout(() => {
      void api<{ items: AuditItem[] }>(
        "/security/audit-logs?action=whatsapp_send&limit=10",
      )
        .then((res) => {
          if (alive) setRecent(Array.isArray(res.items) ? res.items : []);
        })
        .catch((e: unknown) => {
          if (!alive) return;
          setRecentNote(
            e instanceof ApiError
              ? `Audit trail nahi mila (${e.status}) — Security Center page dekhein.`
              : "Audit trail load nahi hua.",
          );
        });
    }, 0);
    return () => {
      alive = false;
    };
  }, [canSeeAudit]);

  if (loading) return <Spinner label="WhatsApp status load ho raha hai" />;

  const configured = !!status?.configured;

  return (
    <div className="space-y-6">
      <SectionTitle
        title="📲 WhatsApp"
        subtitle="Official Meta WhatsApp Business Cloud API — status, approval-gated sends aur audit trail. Yahan se kuch nahi jaata: har send human approval ke baad."
      />

      {error ? <ErrorNote message={error} /> : null}

      {/* ---------------- provider status ---------------- */}
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <span className="font-semibold text-white">Cloud API</span>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-sm text-jx-muted">
              <Badge
                status={configured ? "active" : "disabled"}
                label={configured ? "Ready" : "Not configured"}
              />
              {status?.provider ? (
                <span className="text-zinc-400">{status.provider}</span>
              ) : null}
              {status?.status ? (
                <span className="text-jx-muted">status: {status.status}</span>
              ) : null}
            </div>
            {status?.hint ? (
              <p className="mt-2 max-w-2xl text-xs text-jx-muted">
                {status.hint}
              </p>
            ) : configured ? (
              <p className="mt-2 max-w-2xl text-xs text-jx-muted">
                Keys set hain — AI Chat mein bolo &quot;WhatsApp pe &lt;name&gt;
                ko … message bhejo&quot;, phir Approvals page se approve karein.
              </p>
            ) : null}
          </div>
          <div className="text-right text-xs text-jx-muted">
            <div>
              Setup:{" "}
              <code className="text-zinc-300">docs/WHATSAPP.md</code>
            </div>
            <div className="mt-1">
              <Link href="/dashboard/outreach" className="underline hover:text-zinc-300">
                Client Finder →
              </Link>
            </div>
          </div>
        </div>
      </Card>

      {/* ---------------- pending approval-gated sends ---------------- */}
      <Card>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-bold">
            Pending approval-gated sends ({pending.length})
          </h3>
          <Link href="/dashboard/approvals" className="text-xs underline text-jx-muted hover:text-zinc-300">
            Approvals page →
          </Link>
        </div>
        {pendingNote ? (
          <p className="text-sm text-jx-muted">{pendingNote}</p>
        ) : pending.length === 0 ? (
          <p className="text-sm text-jx-muted">
            Abhi koi WhatsApp send approval mein pending nahi.
          </p>
        ) : (
          <div className="space-y-2">
            {pending.map((a) => (
              <div
                key={a.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-white/10 p-3 text-sm"
              >
                <div className="min-w-0">
                  <span className="font-medium text-zinc-200">{a.target}</span>
                  <span className="ml-2 text-xs text-jx-muted">
                    by {a.requested_by_label ?? "unknown"} ·{" "}
                    {fmtDateTime(a.created_at)}
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <Badge status="pending" label={a.risk_level} />
                  <span className="text-xs text-jx-muted">{a.status}</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>

      {/* ---------------- recent sends (audit trail) ---------------- */}
      <Card>
        <h3 className="mb-3 font-bold">Recent WhatsApp activity ({recent.length})</h3>
        {!canSeeAudit ? (
          <p className="text-sm text-jx-muted">
            Recent sends dekhne ke liye Security Center permission chahiye.
          </p>
        ) : recentNote ? (
          <p className="text-sm text-jx-muted">{recentNote}</p>
        ) : recent.length === 0 ? (
          <EmptyState
            title="Abhi tak koi WhatsApp send nahi"
            hint="Har asli send audit-log mein dikhega — yahan sirf imandar record, koi simulated history nahi."
          />
        ) : (
          <div className="space-y-2">
            {recent.map((r) => {
              const d = parseDetail(r.detail);
              return (
                <div
                  key={r.id}
                  className="rounded-lg border border-white/10 p-3 text-sm"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-zinc-300">
                      {typeof d.target === "string" ? d.target : r.entity ?? "send"}
                    </span>
                    <span className="text-[11px] text-jx-muted">
                      {fmtDateTime(r.created_at)}
                    </span>
                  </div>
                  {typeof d.status === "string" ? (
                    <p className="mt-1 text-xs text-jx-muted">
                      status: {d.status}
                      {typeof d.error === "string" ? ` — ${d.error}` : ""}
                    </p>
                  ) : null}
                </div>
              );
            })}
          </div>
        )}
      </Card>

      {/* ---------------- how it works ---------------- */}
      <Card>
        <h3 className="mb-2 font-bold">Kaise chalta hai</h3>
        <ol className="space-y-1.5 text-sm text-jx-muted">
          <li>1. AI Chat / voice se message draft hota hai (naam CRM se, number kabhi invent nahi).</li>
          <li>2. Hamesha human approval — Approvals page se approve/reject.</li>
          <li>3. Approved send official Meta Cloud API se jaata hai, audit-log mein record hota hai.</li>
          <li>4. Keys missing ho to honest <code>not_configured</code> — fake &quot;sent&quot; kabhi nahi.</li>
        </ol>
        <p className="mt-3 text-xs text-jx-muted">
          Meta rule: plain text sirf user ke 24h reply window ke andar;
          marketing ke liye pre-approved template chahiye (abhi template flow
          nahi). Media/groups/incoming webhooks bhi nahi — sirf 1:1 outbound
          text.
        </p>
      </Card>
    </div>
  );
}

"use client";

/** Browser Automation — honest capability status + approved desktop jobs.
 * Web-driver automation (Playwright) is BLOCKED until installed; the
 * approved desktop-control path (open URL / type / screenshot) already
 * exists behind computer.use + human approval. */
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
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

type Approval = {
  id: string;
  action: string;
  target: string;
  payload: Record<string, unknown>;
  status: string;
  risk_level: string;
  created_at: string | null;
};

export default function BrowserPage() {
  const { can } = useAuth();
  const canDecide = can("approval.decide");
  const canComputer = can("computer.use");

  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    if (!canDecide) {
      setLoading(false);
      return;
    }
    try {
      const rows = await api<Approval[]>("/agents/approvals?status=all&limit=100");
      setApprovals(
        rows.filter((a) => a.action === "computer_control").slice(0, 20),
      );
      setError("");
    } catch (e) {
      setError(e instanceof ApiError ? e.detail : "Load failed");
    } finally {
      setLoading(false);
    }
  }, [canDecide]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="space-y-6">
      <SectionTitle
        title="🌐 Browser Automation"
        subtitle="Asli capability status — kuch kaam ready hai, kuch BLOCKED hai exact requirement ke saath. Koi fake button nahi."
      />

      {error ? <ErrorNote message={error} /> : null}

      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <div className="mb-2 flex items-center justify-between">
            <h3 className="font-bold">Approved desktop control</h3>
            <Badge status="ok" label="available" />
          </div>
          <p className="text-sm text-jx-muted">
            Jarvis approved actions chala sakta hai aapke PC par — open app,
            type text, screenshot, open URL — lekin HAMESHA pehle approval
            gate (Approvals Center) se guzar kar, aur computer.use
            permission ke saath. Emergency stop sab ruk deta hai.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Link href="/dashboard/approvals">
              <Button variant="ghost">⚖ Approvals Center</Button>
            </Link>
            <Link href="/dashboard/settings">
              <Button variant="ghost">⚙ Desktop pairing</Button>
            </Link>
          </div>
          {!canComputer ? (
            <p className="mt-3 rounded-lg border border-amber-500/30 bg-amber-500/5 p-2 text-xs text-amber-200">
              Aapke role me computer.use permission nahi hai — manager+ role
              chahiye desktop control ke liye.
            </p>
          ) : null}
        </Card>

        <Card>
          <div className="mb-2 flex items-center justify-between">
            <h3 className="font-bold">Web driver automation (Playwright)</h3>
            <Badge status="not_configured" label="BLOCKED" />
          </div>
          <p className="text-sm text-jx-muted">
            Direct website crawling/form-filling ke liye Playwright
            install hona zaroori hai — abhi nahi hai, isliye ye feature
            honestly BLOCKED hai (koi kaam dikhawa me nahi chalta).
          </p>
          <div className="mt-3 rounded-lg border border-white/10 bg-black/30 p-3 font-mono text-xs text-jx-muted">
            <div># backend/.venv me:</div>
            <div>pip install playwright</div>
            <div>playwright install chromium</div>
            <div># phir backend restart</div>
          </div>
          <p className="mt-2 text-xs text-jx-muted">
            Install kar denge to yahan live browser jobs dikhne lagenge —
            tab tak yahan koi pretend nahi karega.
          </p>
        </Card>
      </div>

      <Card>
        <div className="mb-3 flex items-center justify-between">
          <h3 className="font-bold">Recent desktop-control approvals</h3>
          <span className="text-xs text-jx-muted">
            sirf approved/pending computer_control actions
          </span>
        </div>
        {!canDecide ? (
          <EmptyState
            title="Approval history dekhne ki permission nahi"
            hint="approval.decide permission chahiye."
          />
        ) : loading ? (
          <Spinner label="Approvals load ho rahe hain" />
        ) : approvals.length === 0 ? (
          <EmptyState
            title="Koi desktop-control approval nahi"
            hint="Jab Jarvis se koi PC action karwao ge, wo approval yahan dikhega."
          />
        ) : (
          <div className="space-y-2">
            {approvals.map((a) => (
              <div
                key={a.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-white/10 p-3 text-sm"
              >
                <div>
                  <span className="font-mono text-cyan-300">
                    {String(a.payload.action ?? "action")}
                  </span>{" "}
                  <span className="text-jx-muted">
                    {a.target || String(a.payload.target ?? "")}
                  </span>
                  <div className="text-xs text-jx-muted">
                    {fmtDateTime(a.created_at)}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <Badge status={a.risk_level === "high" ? "pending" : "info"}
                    label={`risk: ${a.risk_level}`} />
                  <Badge status={a.status} />
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>

      <p className="text-xs text-jx-muted">
        Safety: browser/desktop actions bhi emergency stop + approval gates
        ke neeche hain — koi agent bina ijazat kuch chhoo nahi sakta.
      </p>
    </div>
  );
}

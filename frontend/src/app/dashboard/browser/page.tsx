"use client";

/** Browser Automation — live Playwright ops (read-only) + approved desktop
 * control. Status comes from the backend: jabra installed ho tabhi buttons
 * chalte hain, warna honest BLOCKED with exact install steps. */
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

type BrowserStatus = {
  provider: string;
  configured: boolean;
  status: string;
  mode: string;
  hint: string | null;
};

type BrowserResult = {
  status: string; // ok | invalid_url | not_configured | emergency_stop | failed
  url?: string;
  final_url?: string;
  title?: string;
  http_status?: number;
  text?: string;
  truncated?: boolean;
  png_base64?: string;
  bytes?: number;
  error?: string;
  hint?: string;
  message?: string;
};

type OpKind = "open" | "extract" | "screenshot";

export default function BrowserPage() {
  const { can } = useAuth();
  const canDecide = can("approval.decide");
  const canComputer = can("computer.use");

  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [bStatus, setBStatus] = useState<BrowserStatus | null>(null);
  const [url, setUrl] = useState("https://example.com");
  const [running, setRunning] = useState<OpKind | null>(null);
  const [result, setResult] = useState<BrowserResult | null>(null);
  const [opError, setOpError] = useState("");

  const load = useCallback(async () => {
    try {
      const st = await api<BrowserStatus>("/browser/status");
      setBStatus(st);
    } catch {
      setBStatus(null); // status fail = honest "unknown", koi pretend nahi
    }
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
    setTimeout(() => void load(), 0);
  }, [load]);

  async function runOp(kind: OpKind) {
    setRunning(kind);
    setOpError("");
    setResult(null);
    try {
      const res = await api<BrowserResult>(`/browser/${kind}`, {
        method: "POST",
        json: { url },
      });
      setResult(res);
    } catch (e) {
      setOpError(e instanceof ApiError ? e.detail : "Browser op fail hua");
    } finally {
      setRunning(null);
    }
  }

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
            <p className="mt-3 rounded-lg border border-zinc-500/30 bg-zinc-500/5 p-2 text-xs text-zinc-200">
              Aapke role me computer.use permission nahi hai — manager+ role
              chahiye desktop control ke liye.
            </p>
          ) : null}
        </Card>

        <Card>
          <div className="mb-2 flex items-center justify-between">
            <h3 className="font-bold">Web automation (Playwright)</h3>
            <Badge
              status={
                bStatus === null
                  ? "info"
                  : bStatus.configured
                    ? "ok"
                    : "not_configured"
              }
              label={
                bStatus === null
                  ? "checking…"
                  : bStatus.configured
                    ? "Ready"
                    : "BLOCKED"
              }
            />
          </div>

          {bStatus === null ? (
            <Spinner label="Capability check ho raha hai" />
          ) : !bStatus.configured ? (
            <>
              <p className="text-sm text-jx-muted">
                Read-only website research (open / extract / screenshot) ke
                liye Playwright install hona zaroori hai — abhi nahi hai,
                isliye ye feature honestly BLOCKED hai.
              </p>
              <div className="mt-3 rounded-lg border border-white/10 bg-black/30 p-3 font-mono text-xs text-jx-muted">
                {(bStatus.hint ?? "").split(" && ").map((line) => (
                  <div key={line}>{line}</div>
                ))}
              </div>
            </>
          ) : (
            <>
              <p className="text-sm text-jx-muted">
                {bStatus.mode} — headless Chromium, koi login/form-fill
                nahi. Emergency stop ON ho to op block ho jata hai.
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                <input
                  type="url"
                  value={url}
                  onChange={(e) => setUrl(e.target.value)}
                  placeholder="https://example.com"
                  className="min-w-0 flex-1 rounded-lg border border-white/10 bg-black/40 px-3 py-2 text-sm text-white outline-none focus:border-zinc-500/60"
                  aria-label="URL"
                />
              </div>
              <div className="mt-2 flex flex-wrap gap-2">
                <Button
                  variant="ghost"
                  disabled={running !== null || !canComputer}
                  onClick={() => void runOp("extract")}
                >
                  {running === "extract" ? "Extracting…" : "📄 Extract text"}
                </Button>
                <Button
                  variant="ghost"
                  disabled={running !== null || !canComputer}
                  onClick={() => void runOp("screenshot")}
                >
                  {running === "screenshot" ? "Shooting…" : "📷 Screenshot"}
                </Button>
                <Button
                  variant="ghost"
                  disabled={running !== null || !canComputer}
                  onClick={() => void runOp("open")}
                >
                  {running === "open" ? "Opening…" : "🔗 Open (title only)"}
                </Button>
              </div>
              {!canComputer ? (
                <p className="mt-3 rounded-lg border border-zinc-500/30 bg-zinc-500/5 p-2 text-xs text-zinc-200">
                  computer.use permission chahiye (manager+ role).
                </p>
              ) : null}
              {opError ? <ErrorNote message={opError} /> : null}
              {result ? (
                <div className="mt-3 rounded-lg border border-white/10 bg-black/30 p-3 text-sm">
                  {result.status === "ok" ? (
                    <>
                      <div className="mb-1 flex flex-wrap items-center gap-2">
                        <Badge status="ok" label="ok" />
                        <span className="text-xs text-jx-muted">
                          HTTP {result.http_status} · {result.final_url}
                        </span>
                      </div>
                      <div className="font-semibold text-white">
                        {result.title}
                      </div>
                      {result.text !== undefined ? (
                        <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap rounded bg-black/40 p-2 text-xs text-jx-muted">
                          {result.text.slice(0, 4000)}
                          {result.truncated ? "\n… (truncated)" : ""}
                        </pre>
                      ) : null}
                      {result.png_base64 ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img
                          src={`data:image/png;base64,${result.png_base64}`}
                          alt="Page screenshot"
                          className="mt-2 max-h-64 rounded border border-white/10"
                        />
                      ) : null}
                    </>
                  ) : (
                    <div className="flex items-start gap-2">
                      <Badge status="error" label={result.status} />
                      <span className="text-xs text-jx-muted">
                        {result.message ??
                          result.hint ??
                          result.error ??
                          "koi detail nahi"}
                      </span>
                    </div>
                  )}
                </div>
              ) : null}
            </>
          )}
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
                  <span className="font-mono text-zinc-300">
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

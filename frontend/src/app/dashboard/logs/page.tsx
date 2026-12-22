"use client";

/** Logs & Reports — real audit trail explorer (spec Part 22 page 19).
 * Reads /security/audit-logs (org-scoped, server-side filters). */
import { useCallback, useEffect, useState } from "react";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorNote,
  Input,
  SectionTitle,
  Select,
  Spinner,
} from "@/components/ui";
import { ApiError, api } from "@/lib/api";

type AuditItem = {
  id: string;
  action: string;
  actor: string;
  entity: string;
  entity_id: string | null;
  detail: string | null;
  ip: string | null;
  created_at: string | null;
};

type AuditPage = { total: number; items: AuditItem[] };

const PAGE_SIZE = 50;

function errText(e: unknown): string {
  if (e instanceof ApiError) return e.detail || `Failed (${e.status})`;
  return e instanceof Error ? e.message : "Something went wrong";
}

function prettyDetail(raw: string | null): string {
  if (!raw) return "";
  try {
    return JSON.stringify(JSON.parse(raw), null, 1);
  } catch {
    return raw;
  }
}

export default function LogsPage() {
  const [data, setData] = useState<AuditPage | null>(null);
  const [actions, setActions] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<string | null>(null);

  const [action, setAction] = useState("");
  const [actor, setActor] = useState("");
  const [entity, setEntity] = useState("");
  const [offset, setOffset] = useState(0);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const qs = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
      if (action) qs.set("action", action);
      if (actor) qs.set("actor", actor);
      if (entity) qs.set("entity", entity);
      const [page, acts] = await Promise.all([
        api<AuditPage>(`/security/audit-logs?${qs.toString()}`),
        api<string[]>("/security/audit-actions").catch(() => [] as string[]),
      ]);
      setData(page);
      setActions(acts);
      setError("");
    } catch (e) {
      setError(errText(e));
    } finally {
      setLoading(false);
    }
  }, [action, actor, entity, offset]);

  useEffect(() => {
    setTimeout(() => void load(), 0);
  }, [load]);

  const total = data?.total ?? 0;

  return (
    <div className="space-y-6">
      <SectionTitle
        title="📜 Logs & Reports"
        subtitle="Har asli action ka audit trail — kaun, kya, kab. Server-side filters, org-scoped. Kuch bhi bana hua nahi."
      />

      {error ? <ErrorNote message={error} /> : null}

      <Card>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Select
            label="Action"
            value={action}
            onChange={(e) => {
              setAction(e.target.value);
              setOffset(0);
            }}
          >
            <option value="">(sab)</option>
            {actions.map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </Select>
          <Input
            label="Actor (email/name fragment)"
            value={actor}
            onChange={(e) => {
              setActor(e.target.value);
              setOffset(0);
            }}
            placeholder="owner"
          />
          <Input
            label="Entity (e.g. job, agent_run, approval)"
            value={entity}
            onChange={(e) => {
              setEntity(e.target.value);
              setOffset(0);
            }}
            placeholder="agent_run"
          />
          <div className="flex items-end gap-2">
            <Button variant="ghost" onClick={() => void load()}>
              Refresh
            </Button>
          </div>
        </div>
        <p className="mt-2 text-xs text-jx-muted">
          {loading ? "load ho raha hai…" : `${total} records total`}
          {total > PAGE_SIZE
            ? ` · ${offset + 1}–${Math.min(offset + PAGE_SIZE, total)} dikhaye ja rahe hain`
            : ""}
        </p>
      </Card>

      <Card>
        <h3 className="mb-3 font-bold">Audit trail</h3>
        {loading ? (
          <Spinner label="Audit load ho raha hai" />
        ) : !data || data.items.length === 0 ? (
          <EmptyState
            title="Koi record nahi"
            hint="Filter badal dein — ya koi kaam karwayein (voice command, approval, publish) to yahan dikhega."
          />
        ) : (
          <div className="space-y-1.5">
            {data.items.map((i) => (
              <div
                key={i.id}
                className="rounded-lg border border-white/10 p-2.5"
              >
                <button
                  className="flex w-full flex-wrap items-center justify-between gap-2 text-left"
                  onClick={() => setOpen(open === i.id ? null : i.id)}
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge status="info" label={i.action} />
                    <span className="text-sm text-jx-muted">{i.actor}</span>
                    {i.entity ? (
                      <span className="font-mono text-xs text-jx-muted/80">
                        {i.entity}
                        {i.entity_id ? `·${i.entity_id.slice(0, 8)}` : ""}
                      </span>
                    ) : null}
                  </div>
                  <span className="text-[11px] text-jx-muted">
                    {i.created_at ? new Date(i.created_at).toLocaleString() : ""}
                    {i.ip ? ` · ${i.ip}` : ""} {open === i.id ? "▾" : "▸"}
                  </span>
                </button>
                {open === i.id ? (
                  <pre className="mt-2 overflow-x-auto whitespace-pre-wrap rounded bg-black/30 p-2 text-[11px] text-jx-muted">
                    {prettyDetail(i.detail) || "(koi detail nahi)"}
                  </pre>
                ) : null}
              </div>
            ))}
          </div>
        )}

        <div className="mt-3 flex items-center justify-between gap-2">
          <Button
            variant="ghost"
            disabled={loading || offset === 0}
            onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
          >
            ← Prev
          </Button>
          <Button
            variant="ghost"
            disabled={loading || offset + PAGE_SIZE >= total}
            onClick={() => setOffset(offset + PAGE_SIZE)}
          >
            Next →
          </Button>
        </div>
      </Card>
    </div>
  );
}

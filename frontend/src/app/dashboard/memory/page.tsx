"use client";

/** Memory Management — inspect, correct, delete what Jarvis remembers. */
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
  SuccessNote,
} from "@/components/ui";
import { ApiError, api } from "@/lib/api";

type MemoryItem = {
  id: string;
  kind: string;
  key: string;
  value: string;
  importance: number;
  updated_at: string | null;
};

type RecallResult = {
  query: string;
  mode: string; // "semantic" | "keyword"
  note: string | null;
  embedded: string; // e.g. "12/40"
  results: (MemoryItem & { score: number })[];
};

function errText(e: unknown): string {
  if (e instanceof ApiError) return e.detail || `Failed (${e.status})`;
  return e instanceof Error ? e.message : "Something went wrong";
}

export default function MemoryPage() {
  const [items, setItems] = useState<MemoryItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState("");

  const [key, setKey] = useState("");
  const [value, setValue] = useState("");
  const [kind, setKind] = useState("preference");

  const [recallQ, setRecallQ] = useState("");
  const [recallBusy, setRecallBusy] = useState(false);
  const [recallError, setRecallError] = useState("");
  const [recallRes, setRecallRes] = useState<RecallResult | null>(null);

  const load = useCallback(async () => {
    try {
      setItems(await api<MemoryItem[]>("/ai/memory"));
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

  async function save() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const res = await api<{ created?: boolean; updated?: boolean }>(
        "/ai/memory",
        { method: "POST", json: { key, value, kind } },
      );
      setNotice(
        res.created
          ? `"${key}" yaad rakh liya gaya.`
          : `"${key}" update ho gaya.`,
      );
      setKey("");
      setValue("");
      setRecallRes(null); // stored set changed — scores would be stale
      await load();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  async function remove(id: string, k: string) {
    if (!window.confirm(`"${k}" yaad se hata dein?`)) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api(`/ai/memory/${id}`, { method: "DELETE" });
      setNotice(`"${k}" delete ho gaya.`);
      setRecallRes(null); // results may reference the deleted entry
      await load();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  async function searchRecall(e: React.FormEvent) {
    e.preventDefault();
    const q = recallQ.trim();
    if (!q) return;
    setRecallBusy(true);
    setRecallError("");
    try {
      setRecallRes(
        await api<RecallResult>(
          `/ai/memory/recall?q=${encodeURIComponent(q)}&limit=5`,
        ),
      );
    } catch (err) {
      setRecallError(errText(err));
      setRecallRes(null);
    } finally {
      setRecallBusy(false);
    }
  }

  if (loading) return <Spinner label="Memory load ho rahi hai" />;

  const shown = items.filter(
    (m) =>
      m.key.toLowerCase().includes(filter.toLowerCase()) ||
      m.value.toLowerCase().includes(filter.toLowerCase()),
  );

  return (
    <div className="space-y-6">
      <SectionTitle
        title="🧠 Memory Management"
        subtitle="Jarvis kya yaad rakhta hai — yahan dekho, theek karo, hatao. Sirf aapki apni memory (per-user)."
      />

      {error ? <ErrorNote message={error} /> : null}
      {notice ? <SuccessNote message={notice} /> : null}

      <Card>
        <h3 className="mb-3 font-bold">Nayi yaad (upsert)</h3>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Input
            label="Key (kis naam se yaad rakhna)"
            value={key}
            onChange={(e) => setKey(e.target.value)}
            placeholder="client_report_day"
          />
          <Select
            label="Kind"
            value={kind}
            onChange={(e) => setKind(e.target.value)}
          >
            <option value="preference">preference</option>
            <option value="fact">fact</option>
            <option value="instruction">instruction</option>
          </Select>
          <div className="sm:col-span-2 lg:col-span-1">
            <Input
              label="Value"
              value={value}
              onChange={(e) => setValue(e.target.value)}
              placeholder="har somvar ko report"
            />
          </div>
          <div className="flex items-end">
            <Button
              disabled={busy || !key.trim() || !value.trim()}
              onClick={() => void save()}
            >
              Save (same key = update)
            </Button>
          </div>
        </div>
        <p className="mt-2 text-xs text-jx-muted">
          Ek hi key dobara save karne se purani value update ho jati hai —
          koi duplicate nahi banta.
        </p>
      </Card>

      <Card>
        <h3 className="mb-3 font-bold">Recall (semantic search)</h3>
        <form onSubmit={searchRecall} className="flex flex-wrap gap-2">
          <Input
            placeholder="Jarvis yaad kya rakhta hai… (e.g. report kab bhejna?)"
            value={recallQ}
            onChange={(e) => setRecallQ(e.target.value)}
            className="!w-80"
          />
          <div className="flex items-end">
            <Button type="submit" disabled={recallBusy || !recallQ.trim()}>
              {recallBusy ? "Searching…" : "Search memory"}
            </Button>
          </div>
        </form>
        {recallError ? (
          <div className="mt-2">
            <ErrorNote message={recallError} />
          </div>
        ) : null}
        {recallRes ? (
          <div className="mt-3 space-y-3">
            <div className="flex flex-wrap items-center gap-2 text-xs text-jx-muted">
              <Badge
                status={recallRes.mode === "semantic" ? "success" : "info"}
                label={recallRes.mode}
              />
              <span>embedded {recallRes.embedded}</span>
            </div>
            {recallRes.note ? (
              <p className="text-xs text-jx-muted">{recallRes.note}</p>
            ) : null}
            {recallRes.results.length === 0 ? (
              <EmptyState
                title="Koi match nahi"
                hint="Doosra sawaal ya keyword try karo."
              />
            ) : (
              <div className="space-y-2">
                {recallRes.results.map((m) => (
                  <div
                    key={m.id}
                    className="rounded-lg border border-white/10 p-3"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-sm font-semibold text-zinc-300">
                        {m.key}
                      </span>
                      <Badge status="info" label={m.kind} />
                      <span className="text-[11px] text-jx-muted">
                        score {m.score}
                      </span>
                    </div>
                    <p className="mt-1 break-words text-sm text-jx-muted">
                      {m.value}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </div>
        ) : null}
      </Card>

      <Card>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-bold">Stored memories ({items.length})</h3>
          <Input
            placeholder="Search key ya value…"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            className="!w-56"
          />
        </div>
        {shown.length === 0 ? (
          <EmptyState
            title={items.length === 0 ? "Memory khaali hai" : "Koi match nahi"}
            hint={
              items.length === 0
                ? "Upar se pehli yaad save karo — Jarvis use aage ke conversations me use karega."
                : "Doosra search term try karo."
            }
          />
        ) : (
          <div className="space-y-2">
            {shown.map((m) => (
              <div
                key={m.id}
                className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-white/10 p-3"
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-sm font-semibold text-zinc-300">
                      {m.key}
                    </span>
                    <Badge status="info" label={m.kind} />
                    <span className="text-[11px] text-jx-muted">
                      importance {m.importance}/10
                    </span>
                  </div>
                  <p className="mt-1 break-words text-sm text-jx-muted">
                    {m.value}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Button
                    variant="ghost"
                    disabled={busy}
                    onClick={() => void remove(m.id, m.key)}
                  >
                    Delete
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}

"use client";

/** Documents — secure upload, scan status, download, meeting summaries. */
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  SectionTitle,
  Spinner,
  Textarea,
  Input,
} from "@/components/ui";
import { api, apiForm, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtBytes, fmtDateTime } from "@/lib/format";

type Doc = {
  id: string;
  name: string;
  category: string;
  mime_type: string;
  size_bytes: number;
  scan_status: string;
  summary: string | null;
  has_text: boolean;
  created_at: string | null;
};

type Meeting = {
  id: string;
  title: string;
  meeting_date: string | null;
  participants: string[];
  summary: string | null;
  action_items: string[];
  created_at: string | null;
};

type Tab = "files" | "meetings";

export default function DocumentsPage() {
  const { can } = useAuth();
  const [tab, setTab] = useState<Tab>("files");

  return (
    <div>
      <div className="mb-4 flex gap-2">
        {(["files", "meetings"] as Tab[]).map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`jx-btn !py-1.5 !text-sm ${tab === t ? "jx-btn-primary" : "jx-btn-ghost"}`}
          >
            {t === "files" ? "Files" : "Meeting notes"}
          </button>
        ))}
      </div>
      {tab === "files" ? (
        <FilesTab canUpload={can("doc.manage")} canDelete={can("doc.delete")} />
      ) : (
        <MeetingsTab canCreate={can("doc.manage")} />
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ files */
function FilesTab({ canUpload, canDelete }: { canUpload: boolean; canDelete: boolean }) {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [category, setCategory] = useState("general");
  const [note, setNote] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try {
      const data = await api<Doc[]>("/documents");
      setDocs(Array.isArray(data) ? data : []);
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

  async function upload(e: React.FormEvent) {
    e.preventDefault();
    const file = fileRef.current?.files?.[0];
    if (!file) return;
    setBusy(true);
    setNote("");
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("category", category);
      const res = await apiForm<{ id: string; scan_status: string; name: string }>(
        "/documents",
        form,
      );
      setNote(
        res.scan_status === "clean"
          ? `✅ "${res.name}" uploaded and scanned clean.`
          : `⚠️ "${res.name}" uploaded with status: ${res.scan_status}.`,
      );
      if (fileRef.current) fileRef.current.value = "";
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Upload failed");
    } finally {
      setBusy(false);
    }
  }

  async function remove(id: string) {
    if (!confirm("Delete this document?")) return;
    try {
      await api(`/documents/${id}`, { method: "DELETE" });
      setDocs((d) => d.filter((x) => x.id !== id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Delete failed");
    }
  }

  if (loading) return <Spinner label="Loading documents" />;

  return (
    <div>
      <SectionTitle
        title="Documents"
        subtitle="Every upload is scanned for executables, macros and active content"
      />

      {canUpload && (
        <Card className="mb-5">
          <form onSubmit={upload} className="flex flex-wrap items-end gap-3">
            <div className="min-w-52 flex-1">
              <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-jx-muted">
                File
              </span>
              <input
                ref={fileRef}
                type="file"
                required
                className="block w-full text-sm text-jx-muted file:mr-3 file:rounded-lg file:border-0 file:bg-zinc-500/20 file:px-3 file:py-1.5 file:text-zinc-300"
                aria-label="Choose file"
              />
            </div>
            <label className="block">
              <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-jx-muted">
                Category
              </span>
              <select
                className="jx-input !w-40"
                value={category}
                onChange={(e) => setCategory(e.target.value)}
              >
                {["general", "contract", "invoice", "report", "policy", "resume"].map(
                  (c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ),
                )}
              </select>
            </label>
            <Button type="submit" disabled={busy}>
              {busy ? "Scanning…" : "Upload & scan"}
            </Button>
          </form>
          {note && <p className="mt-2 text-sm text-zinc-300">{note}</p>}
        </Card>
      )}

      {error && (
        <div role="alert" className="mb-4 rounded-lg border border-zinc-500/40 bg-zinc-500/10 px-3 py-2 text-sm text-zinc-200">
          {error}
        </div>
      )}

      {docs.length === 0 ? (
        <EmptyState
          title="No documents yet"
          hint="Upload contracts, reports or invoices — Jarvis extracts text and can summarize them."
        />
      ) : (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
          {docs.map((d) => (
            <Card key={d.id} className="!p-4">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="truncate font-medium text-white" title={d.name}>
                    {d.name}
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-1.5">
                    <Badge status={d.scan_status} />
                    <Badge status="active" label={d.category} />
                    <span className="text-xs text-jx-muted">
                      {fmtBytes(d.size_bytes)}
                    </span>
                  </div>
                </div>
              </div>

              {d.summary ? (
                <p className="mt-2 line-clamp-3 text-xs text-jx-muted">{d.summary}</p>
              ) : null}

              <div className="mt-3 flex items-center justify-between text-xs">
                <span className="text-jx-muted">{fmtDateTime(d.created_at)}</span>
                <span className="flex gap-2">
                  <a
                    href={`${process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1"}/documents/${d.id}/download`}
                    className="text-zinc-400 hover:text-zinc-300"
                    onClick={async (e) => {
                      // attach bearer token via fetch instead of raw link
                      e.preventDefault();
                      try {
                        const { tokens } = await import("@/lib/api");
                        const res = await fetch(
                          `${process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1"}/documents/${d.id}/download`,
                          { headers: { Authorization: `Bearer ${tokens.access ?? ""}` } },
                        );
                        const blob = await res.blob();
                        const url = URL.createObjectURL(blob);
                        const a = document.createElement("a");
                        a.href = url;
                        a.download = d.name;
                        a.click();
                        URL.revokeObjectURL(url);
                      } catch {
                        /* download failed silently — user can retry */
                      }
                    }}
                  >
                    Download
                  </a>
                  {canDelete && (
                    <button
                      onClick={() => void remove(d.id)}
                      className="text-zinc-400 hover:text-zinc-300"
                    >
                      Delete
                    </button>
                  )}
                </span>
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

/* --------------------------------------------------------------- meetings */
function MeetingsTab({ canCreate }: { canCreate: boolean }) {
  const [meetings, setMeetings] = useState<Meeting[]>([]);
  const [loading, setLoading] = useState(true);
  const [title, setTitle] = useState("");
  const [transcript, setTranscript] = useState("");
  const [participants, setParticipants] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Meeting | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const data = await api<Meeting[]>("/documents/meetings/list");
      setMeetings(Array.isArray(data) ? data : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setTimeout(() => void load(), 0);
  }, [load]);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const res = await api<{ id: string; summary: string | null; action_items: string[] }>(
        "/documents/meetings",
        {
          method: "POST",
          json: {
            title,
            transcript,
            participants: participants
              .split(",")
              .map((p) => p.trim())
              .filter(Boolean),
          },
        },
      );
      setResult({ id: res.id, title, meeting_date: null, participants: [],
        summary: res.summary, action_items: res.action_items, created_at: null });
      setTitle("");
      setTranscript("");
      setParticipants("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Creation failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <SectionTitle
        title="Meeting Notes"
        subtitle="Paste a transcript — Jarvis extracts a summary and action items locally (no external AI needed)"
      />

      {canCreate && (
        <Card className="mb-5">
          <form onSubmit={create} className="space-y-3">
            {error && <div className="text-sm text-zinc-300">{error}</div>}
            <Input
              label="Meeting title"
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Weekly sync"
            />
            <Input
              label="Participants (comma separated)"
              value={participants}
              onChange={(e) => setParticipants(e.target.value)}
              placeholder="Ali, Sara"
            />
            <Textarea
              label="Transcript"
              rows={5}
              required
              value={transcript}
              onChange={(e) => setTranscript(e.target.value)}
              placeholder="Paste the meeting transcript here…"
            />
            <div className="flex justify-end">
              <Button type="submit" disabled={busy}>
                {busy ? "Summarizing…" : "Generate summary"}
              </Button>
            </div>
          </form>

          {result && (
            <div className="mt-4 rounded-lg border border-zinc-400/30 bg-zinc-400/5 p-4">
              <div className="mb-2 text-sm font-bold text-zinc-300">
                Summary — {result.title}
              </div>
              <p className="text-sm text-jx-text">{result.summary ?? "No summary."}</p>
              {result.action_items.length > 0 && (
                <>
                  <div className="mt-3 text-xs font-bold uppercase tracking-wider text-jx-muted">
                    Action items
                  </div>
                  <ul className="mt-1 list-inside list-disc space-y-1 text-sm text-jx-text">
                    {result.action_items.map((a, i) => (
                      <li key={i}>{a}</li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          )}
        </Card>
      )}

      {loading ? (
        <Spinner label="Loading meetings" />
      ) : meetings.length === 0 ? (
        <EmptyState
          title="No meeting notes yet"
          hint="Create your first summary above."
        />
      ) : (
        <div className="space-y-3">
          {meetings.map((m) => (
            <Card key={m.id}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="font-semibold text-white">{m.title}</div>
                <span className="text-xs text-jx-muted">
                  {fmtDateTime(m.created_at)}
                </span>
              </div>
              {m.participants.length > 0 && (
                <div className="mt-1 text-xs text-jx-muted">
                  Participants: {m.participants.join(", ")}
                </div>
              )}
              {m.summary && (
                <p className="mt-2 text-sm text-jx-text">{m.summary}</p>
              )}
              {m.action_items?.length > 0 && (
                <ul className="mt-2 list-inside list-disc space-y-0.5 text-sm text-jx-muted">
                  {m.action_items.map((a, i) => (
                    <li key={i}>{a}</li>
                  ))}
                </ul>
              )}
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

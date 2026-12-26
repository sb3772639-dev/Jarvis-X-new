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
  folder_id: string | null;
  has_sheet: boolean;
  created_at: string | null;
};

type Folder = {
  id: string;
  name: string;
  parent_id: string | null;
};

type SheetPreview = {
  sheets: {
    name: string;
    rows: (string | number | boolean | null)[][];
  }[];
};

type FsEntry = {
  name: string;
  path: string;
  is_dir: boolean;
  size: number | null;
  mtime: string | null;
};

type FsState = {
  open: boolean;
  path: string | null;
  parent: string | null;
  entries: FsEntry[];
  loading: boolean;
  picked: FsEntry | null;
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
  const [folders, setFolders] = useState<Folder[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [category, setCategory] = useState("general");
  const [note, setNote] = useState("");
  const [current, setCurrent] = useState<string | null>(null); // null = root
  const [q, setQ] = useState(""); // content search (name + text + sheet cells)
  const [dq, setDq] = useState(""); // debounced
  const [dragging, setDragging] = useState(false);
  const [fsBrowser, setFsBrowser] = useState<FsState>({
    open: false, path: null, parent: null, entries: [], loading: false,
    picked: null,
  });
  const [preview, setPreview] = useState<{ name: string; data: SheetPreview } | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  // debounce typing → one request per 400ms, not per keystroke
  useEffect(() => {
    const t = setTimeout(() => setDq(q.trim()), 400);
    return () => clearTimeout(t);
  }, [q]);

  const load = useCallback(async () => {
    try {
      const params = new URLSearchParams();
      // content search looks across ALL folders; browsing is folder-scoped
      if (dq) params.set("q", dq);
      else params.set("folder_id", current ?? "root");
      const qs = `?${params.toString()}`;
      const [data, fs] = await Promise.all([
        api<Doc[]>(`/documents${qs}`),
        api<Folder[]>("/documents/folders"),
      ]);
      setDocs(Array.isArray(data) ? data : []);
      setFolders(Array.isArray(fs) ? fs : []);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [current, dq]);

  useEffect(() => {
    setTimeout(() => void load(), 0);
  }, [load]);

  const byId = new Map(folders.map((f) => [f.id, f]));

  function depthOf(f: Folder): number {
    let d = 0;
    let cur: Folder | undefined = f;
    while (cur?.parent_id) {
      d += 1;
      cur = byId.get(cur.parent_id);
      if (d > 10) break; // cycle guard (backend blocks cycles anyway)
    }
    return d;
  }

  function pathTo(id: string | null): Folder[] {
    const out: Folder[] = [];
    let cur = id ? byId.get(id) : undefined;
    while (cur) {
      out.unshift(cur);
      cur = cur.parent_id ? byId.get(cur.parent_id) : undefined;
    }
    return out;
  }

  async function createFolder() {
    const name = prompt("New folder name?");
    if (!name) return;
    try {
      await api("/documents/folders", {
        method: "POST",
        json: { name, parent_id: current },
      });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Folder create failed");
    }
  }

  async function renameFolder(f: Folder) {
    const name = prompt("Rename folder", f.name);
    if (!name || name === f.name) return;
    try {
      await api(`/documents/folders/${f.id}`, { method: "PATCH", json: { name } });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Rename failed");
    }
  }

  async function deleteFolder(f: Folder) {
    if (!confirm(`Delete folder "${f.name}"?\n\nFiles move to root — no file is ever deleted.`)) {
      return;
    }
    try {
      await api(`/documents/folders/${f.id}`, { method: "DELETE" });
      if (current === f.id) setCurrent(null);
      await load();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        if (confirm(`${err.detail}`)) {
          try {
            await api(`/documents/folders/${f.id}?force=1`, { method: "DELETE" });
            if (current === f.id) setCurrent(null);
            await load();
          } catch (e2) {
            setError(e2 instanceof Error ? e2.message : "Delete failed");
          }
          return;
        }
        return;
      }
      setError(err instanceof Error ? err.message : "Delete failed");
    }
  }

  async function moveDoc(id: string, folderId: string) {
    try {
      await api(`/documents/${id}`, {
        method: "PATCH",
        json: { folder_id: folderId || null },
      });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Move failed");
    }
  }

  async function openPreview(d: Doc) {
    try {
      const data = await api<SheetPreview>(`/documents/${d.id}/preview`);
      setPreview({ name: d.name, data });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Preview failed");
    }
  }

  async function doUpload(file: File) {
    setBusy(true);
    setNote("");
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("category", category);
      if (current) form.append("folder_id", current);
      const res = await apiForm<{
        id: string;
        scan_status: string;
        name: string;
        auto_categorized?: boolean;
      }>("/documents", form);
      setNote(
        res.scan_status === "clean"
          ? `✅ "${res.name}" uploaded and scanned clean.` +
            (res.auto_categorized ? ` Auto-filed as "${category}".` : "")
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

  async function upload(e: React.FormEvent) {
    e.preventDefault();
    const file = fileRef.current?.files?.[0];
    if (!file) return;
    await doUpload(file);
  }

  // drag & drop onto the upload card
  function onDrop(e: React.DragEvent) {
    e.preventDefault();
    setDragging(false);
    const file = e.dataTransfer.files?.[0];
    if (file && !busy) void doUpload(file);
  }

  // ---- host file browser: native "Choose File" dialog is blocked in the
  // embedded webview, so Jarvis browses this machine's disk server-side.
  async function fsOpen(path: string | null) {
    setFsBrowser((s) => ({ ...s, open: true, loading: true, picked: null }));
    try {
      const qs = path ? `?path=${encodeURIComponent(path)}` : "";
      const data = await api<{
        path: string | null;
        parent: string | null;
        entries: FsEntry[];
      }>(`/documents/fs/list${qs}`);
      setFsBrowser((s) => ({
        ...s,
        path: data.path,
        parent: data.parent,
        entries: Array.isArray(data.entries) ? data.entries : [],
        loading: false,
      }));
    } catch (err) {
      setFsBrowser((s) => ({ ...s, loading: false }));
      setError(err instanceof ApiError ? err.message : "Cannot read that folder");
    }
  }

  function fsClose() {
    setFsBrowser((s) => ({ ...s, open: false, picked: null }));
  }

  async function fsIngest() {
    const picked = fsBrowser.picked;
    if (!picked) return;
    setBusy(true);
    setNote("");
    try {
      const res = await api<{
        name: string;
        scan_status: string;
        auto_categorized?: boolean;
      }>("/documents/fs/ingest", {
        method: "POST",
        json: { path: picked.path, category, folder_id: current },
      });
      setNote(
        res.scan_status === "clean"
          ? `✅ "${res.name}" taken from this computer and scanned clean.`
          : `⚠️ "${res.name}" taken from this computer — status: ${res.scan_status}.`,
      );
      fsClose();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not take that file");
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
  const crumbs = pathTo(current);

  return (
    <div>
      <SectionTitle
        title="Documents"
        subtitle="Company file room — folders, secure scans, Excel/CSV previews"
      />

      {canUpload && (
        <div
          className={`mb-5 rounded-xl border transition-colors ${
            dragging ? "border-zinc-400 bg-zinc-500/10" : "border-transparent"
          }`}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
        >
        <Card>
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
            <Button
              type="button"
              variant="ghost"
              onClick={() => void fsOpen(null)}
              title="Pick a file from this computer's folders (works where the native dialog is blocked)"
            >
              🖥 Browse computer
            </Button>
          </form>
          {note && <p className="mt-2 text-sm text-zinc-300">{note}</p>}
          <p className="mt-1 text-xs text-jx-muted">
            {dragging
              ? "📥 Drop to upload into here"
              : current
                ? `Uploading into "${pathTo(current).at(-1)?.name ?? ""}" — drag & drop or 🖥 Browse computer`
                : "Uploading to Root — .xlsx/.csv get a sheet preview; drag & drop or 🖥 Browse computer (no native dialog needed)"}
          </p>
        </Card>
        </div>
      )}

      {error && (
        <div role="alert" className="mb-4 rounded-lg border border-zinc-500/40 bg-zinc-500/10 px-3 py-2 text-sm text-zinc-200">
          {error}
        </div>
      )}

      {/* --------------------------------------- content search (Batch 1) */}
      <div className="mb-4 flex items-center gap-2">
        <input
          type="search"
          className="jx-input !w-72"
          placeholder="Search inside files — name, text, sheet cells…"
          aria-label="Search documents by content"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        {q && (
          <button
            onClick={() => setQ("")}
            className="text-xs text-jx-muted hover:text-white"
          >
            Clear
          </button>
        )}
        {dq && (
          <span className="text-xs text-jx-muted">
            {docs.length} match(es) for “{dq}”
          </span>
        )}
      </div>

      <div className="flex flex-col gap-4 md:flex-row">
        {/* ------------------------------------------------ folder tree */}
        <aside className="w-full shrink-0 md:w-60">
          <Card className="!p-3">
            <div className="mb-2 flex items-center justify-between">
              <span className="text-xs font-semibold uppercase tracking-wide text-jx-muted">
                Folders
              </span>
              {canUpload && (
                <button
                  onClick={() => void createFolder()}
                  className="text-xs text-zinc-300 hover:text-white"
                >
                  + New
                </button>
              )}
            </div>
            <button
              onClick={() => setCurrent(null)}
              className={`block w-full rounded-lg px-2 py-1.5 text-left text-sm ${
                current === null
                  ? "bg-zinc-500/30 text-white"
                  : "text-zinc-400 hover:bg-zinc-500/15 hover:text-white"
              }`}
            >
              📁 Root
              <span className="ml-1 text-xs text-jx-muted">(all files)</span>
            </button>
            {folders.map((f) => (
              <div key={f.id} className="group flex items-center gap-1">
                <button
                  onClick={() => setCurrent(f.id)}
                  style={{ paddingLeft: `${8 + depthOf(f) * 12}px` }}
                  className={`min-w-0 flex-1 truncate rounded-lg px-2 py-1.5 text-left text-sm ${
                    current === f.id
                      ? "bg-zinc-500/30 text-white"
                      : "text-zinc-400 hover:bg-zinc-500/15 hover:text-white"
                  }`}
                  title={f.name}
                >
                  📁 {f.name}
                </button>
                {canUpload && (
                  <span className="hidden shrink-0 gap-1 group-hover:flex">
                    <button
                      onClick={() => void renameFolder(f)}
                      title="Rename folder"
                      className="px-1 text-xs text-zinc-500 hover:text-white"
                    >
                      ✎
                    </button>
                    <button
                      onClick={() => void deleteFolder(f)}
                      title="Delete folder (files move to root)"
                      className="px-1 text-xs text-zinc-500 hover:text-red-400"
                    >
                      ✕
                    </button>
                  </span>
                )}
              </div>
            ))}
            {folders.length === 0 && (
              <p className="mt-2 text-xs text-jx-muted">
                No folders yet — group contracts, invoices, sheets here.
              </p>
            )}
          </Card>
        </aside>

        {/* -------------------------------------------------- file list */}
        <div className="min-w-0 flex-1">
          <nav aria-label="Folder path" className="mb-3 flex flex-wrap items-center gap-1 text-sm text-jx-muted">
            <button onClick={() => setCurrent(null)} className="hover:text-white">
              Root
            </button>
            {crumbs.map((c) => (
              <span key={c.id} className="flex items-center gap-1">
                <span>/</span>
                <button onClick={() => setCurrent(c.id)} className="hover:text-white">
                  {c.name}
                </button>
              </span>
            ))}
            <span className="ml-auto text-xs">{docs.length} file(s)</span>
          </nav>

          {docs.length === 0 ? (
            <EmptyState
              title="No documents here"
              hint="Upload contracts, reports or Excel sheets — Jarvis scans them and previews sheets inline."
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

                  {canUpload && (
                    <select
                      className="jx-input !mt-2 !w-full !py-1 !text-xs"
                      value={d.folder_id ?? ""}
                      onChange={(e) => void moveDoc(d.id, e.target.value)}
                      aria-label={`Move ${d.name} to folder`}
                    >
                      <option value="">📁 Root</option>
                      {folders.map((f) => (
                        <option key={f.id} value={f.id}>
                          📁 {f.name}
                        </option>
                      ))}
                    </select>
                  )}

                  <div className="mt-3 flex items-center justify-between text-xs">
                    <span className="text-jx-muted">{fmtDateTime(d.created_at)}</span>
                    <span className="flex gap-2">
                      {d.has_sheet && (
                        <button
                          onClick={() => void openPreview(d)}
                          className="text-emerald-400 hover:text-emerald-300"
                        >
                          Sheet
                        </button>
                      )}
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
      </div>

      {/* ------------------------------------------------- sheet preview */}
      {preview && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
          onClick={() => setPreview(null)}
          role="dialog"
          aria-label={`Sheet preview of ${preview.name}`}
        >
          <div
            className="max-h-[80vh] w-full max-w-4xl overflow-auto rounded-xl border border-zinc-600 bg-zinc-900 p-4"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-3 flex items-center justify-between gap-3">
              <div className="truncate font-semibold text-white">
                📊 {preview.name}
              </div>
              <Button variant="ghost" onClick={() => setPreview(null)}>
                Close
              </Button>
            </div>
            {preview.data.sheets.map((s, i) => (
              <div key={`${s.name}-${i}`} className="mb-4">
                <div className="mb-1 text-xs font-bold uppercase tracking-wide text-jx-muted">
                  {s.name} — {s.rows.length} row(s)
                </div>
                {s.rows.length === 0 ? (
                  <p className="text-sm text-jx-muted">Empty sheet.</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="min-w-full text-xs">
                      <tbody>
                        {s.rows.map((row, ri) => (
                          <tr
                            key={ri}
                            className={
                              ri === 0
                                ? "bg-zinc-500/30 font-semibold text-white"
                                : "odd:bg-zinc-800/40"
                            }
                          >
                            {row.map((cell, ci) => (
                              <td
                                key={ci}
                                className="border border-zinc-700 px-2 py-1 text-zinc-200"
                              >
                                {cell === null || cell === "" ? "—" : String(cell)}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ------------------------------------- host file browser (no native dialog) */}
      {fsBrowser.open && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
          onClick={fsClose}
          role="dialog"
          aria-label="Browse this computer"
        >
          <div
            className="flex max-h-[80vh] w-full max-w-3xl flex-col rounded-xl border border-zinc-600 bg-zinc-900 p-4"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-3 flex items-center justify-between gap-3">
              <div className="font-semibold text-white">
                🖥 Browse this computer
              </div>
              <Button variant="ghost" onClick={fsClose}>
                Close
              </Button>
            </div>

            {/* navigation bar */}
            <div className="mb-2 flex flex-wrap items-center gap-2">
              <Button
                variant="ghost"
                onClick={() => void fsOpen(null)}
                disabled={fsBrowser.loading}
              >
                🏠 Home
              </Button>
              <Button
                variant="ghost"
                onClick={() => void fsOpen(fsBrowser.parent)}
                disabled={!fsBrowser.parent || fsBrowser.loading}
              >
                ↑ Up
              </Button>
              <input
                className="jx-input min-w-0 flex-1 !py-1 !text-xs"
                aria-label="Folder path"
                value={fsBrowser.path ?? ""}
                placeholder="Type a folder path and press Enter"
                onChange={(e) =>
                  setFsBrowser((s) => ({ ...s, path: e.target.value || null }))
                }
                onKeyDown={(e) => {
                  if (e.key === "Enter" && fsBrowser.path) {
                    void fsOpen(fsBrowser.path);
                  }
                }}
              />
              <Button
                variant="ghost"
                onClick={() => fsBrowser.path && void fsOpen(fsBrowser.path)}
                disabled={fsBrowser.loading}
              >
                Go
              </Button>
            </div>

            {/* entries */}
            <div className="min-h-40 flex-1 overflow-y-auto rounded-lg border border-zinc-700">
              {fsBrowser.loading ? (
                <Spinner label="Listing folder" />
              ) : fsBrowser.entries.length === 0 ? (
                <p className="p-4 text-sm text-jx-muted">
                  Empty folder (or no access).
                </p>
              ) : (
                <ul>
                  {fsBrowser.entries.map((e) => (
                    <li key={e.path}>
                      <button
                        onClick={() =>
                          e.is_dir
                            ? void fsOpen(e.path)
                            : setFsBrowser((s) => ({ ...s, picked: e }))
                        }
                        className={`flex w-full items-center gap-2 px-3 py-1.5 text-left text-sm ${
                          fsBrowser.picked?.path === e.path
                            ? "bg-zinc-500/40 text-white"
                            : "text-zinc-300 hover:bg-zinc-500/15 hover:text-white"
                        }`}
                        title={e.path}
                      >
                        <span className="shrink-0">
                          {e.is_dir ? "📁" : "📄"}
                        </span>
                        <span className="min-w-0 flex-1 truncate">{e.name}</span>
                        {!e.is_dir && e.size !== null && (
                          <span className="shrink-0 text-xs text-jx-muted">
                            {fmtBytes(e.size)}
                          </span>
                        )}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {/* action bar */}
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs text-jx-muted">
                {fsBrowser.picked
                  ? `Selected: ${fsBrowser.picked.name} — Jarvis copies it into the File Room (same security scan).`
                  : "Click a folder to open it, click a file to select it."}
              </span>
              <div className="flex gap-2">
                {fsBrowser.picked && (
                  <Button
                    variant="ghost"
                    onClick={() => setFsBrowser((s) => ({ ...s, picked: null }))}
                  >
                    Clear
                  </Button>
                )}
                <Button
                  onClick={() => void fsIngest()}
                  disabled={!fsBrowser.picked || busy}
                >
                  {busy ? "Scanning…" : "⬇ Take into File Room"}
                </Button>
              </div>
            </div>
          </div>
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

"use client";

/**
 * Reusable data-table page: fetch + search + status filter + create modal
 * + row actions. Every module page composes this so behavior stays uniform.
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  SectionTitle,
  Spinner,
} from "./ui";
import { api, ApiError } from "@/lib/api";

export type Column<T> = {
  key: string;
  header: string;
  render: (row: T) => ReactNode;
};

type Props<T> = {
  title: string;
  subtitle?: string;
  endpoint: string; // e.g. "/crm/leads"
  columns: Column<T>[];
  /** Field used for the text search box (client-side filter). */
  searchField?: keyof T;
  /** Field compared against the status filter (client-side). */
  statusField?: keyof T;
  statuses?: string[];
  canCreate?: boolean;
  createLabel?: string;
  onCreate?: () => void;
  /** Rendered inside the create modal when open. */
  createForm?: ReactNode;
  rowActions?: (row: T) => ReactNode;
  /** Extra header controls (e.g. pipeline stats). */
  headerExtra?: ReactNode;
  emptyTitle?: string;
  emptyHint?: string;
  /** Bump this counter to force a refetch (e.g. after a modal action). */
  refreshKey?: number;
};

export function DataTable<T extends { id: string }>({
  title,
  subtitle,
  endpoint,
  columns,
  searchField,
  statusField,
  statuses = [],
  canCreate = false,
  createLabel = "+ New",
  onCreate,
  createForm,
  rowActions,
  headerExtra,
  emptyTitle = "Nothing here yet",
  emptyHint,
  refreshKey = 0,
}: Props<T>) {
  const [rows, setRows] = useState<T[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [open, setOpen] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api<T[] | { items: T[] }>(endpoint);
      const list = Array.isArray(data) ? data : data.items;
      setRows(list ?? []);
      setError("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [endpoint]);

  useEffect(() => {
    setTimeout(() => void load(), 0);
  }, [load, refreshKey]);

  const filtered = rows.filter((r) => {
    if (status && statusField && String(r[statusField]) !== status) return false;
    if (search && searchField) {
      const hay = String(r[searchField] ?? "").toLowerCase();
      if (!hay.includes(search.toLowerCase())) return false;
    }
    return true;
  });

  return (
    <div>
      <SectionTitle
        title={title}
        subtitle={subtitle ?? `${rows.length} record${rows.length === 1 ? "" : "s"}`}
        action={
          <div className="flex flex-wrap gap-2">
            {headerExtra}
            {canCreate && (
              <Button
                onClick={() => (onCreate ? onCreate() : setOpen(true))}
              >
                {createLabel}
              </Button>
            )}
          </div>
        }
      />

      {(searchField || statuses.length > 0) && (
        <div className="mb-4 flex flex-wrap gap-2">
          {searchField && (
            <input
              className="jx-input !w-64"
              placeholder="Search…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              aria-label="Search"
            />
          )}
          {statuses.length > 0 && statusField && (
            <select
              className="jx-input !w-auto"
              value={status}
              onChange={(e) => setStatus(e.target.value)}
              aria-label="Filter by status"
            >
              <option value="">All statuses</option>
              {statuses.map((s) => (
                <option key={s} value={s}>
                  {s.replace("_", " ")}
                </option>
              ))}
            </select>
          )}
          <Button variant="ghost" onClick={() => void load()}>
            ↻ Refresh
          </Button>
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="mb-4 rounded-lg border border-zinc-500/40 bg-zinc-500/10 px-3 py-2 text-sm text-zinc-200"
        >
          {error}
        </div>
      )}

      {loading ? (
        <Spinner label="Loading" />
      ) : filtered.length === 0 ? (
        <EmptyState
          title={emptyTitle}
          hint={emptyHint ?? "Records will appear here once created."}
        />
      ) : (
        <Card className="!p-0 overflow-x-auto">
          <table className="jx-table">
            <thead>
              <tr>
                {columns.map((c) => (
                  <th key={c.key}>{c.header}</th>
                ))}
                {rowActions && <th aria-label="Actions" />}
              </tr>
            </thead>
            <tbody>
              {filtered.map((row) => (
                <tr key={row.id}>
                  {columns.map((c) => (
                    <td key={c.key}>{c.render(row)}</td>
                  ))}
                  {rowActions && (
                    <td className="whitespace-nowrap text-right">
                      {rowActions(row)}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      {/* Create modal */}
      {open && createForm && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
          onClick={() => setOpen(false)}
          role="dialog"
          aria-modal="true"
        >
          <div
            className="jx-card max-h-[85vh] w-full max-w-lg overflow-y-auto p-6"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-lg font-bold text-white">{createLabel}</h2>
              <button
                className="jx-btn jx-btn-ghost !px-2.5 !py-1"
                onClick={() => setOpen(false)}
                aria-label="Close"
              >
                ✕
              </button>
            </div>
            <FormBridge
              onDone={() => {
                setOpen(false);
                void load();
              }}
            >
              {createForm}
            </FormBridge>
          </div>
        </div>
      )}
    </div>
  );
}

/**
 * Clones the form child and injects an onSubmit that closes + reloads.
 * Forms receive `onSubmitted` via props from module pages instead — this is
 * a simple context-free helper: pages pass a form that calls `useCreateForm`.
 */
function FormBridge({
  children,
  onDone,
}: {
  children: ReactNode;
  onDone: () => void;
}) {
  return <CreateContextCtx.Provider value={onDone}>{children}</CreateContextCtx.Provider>;
}

const CreateContextCtx = createContext<(() => void) | null>(null);

export function useCreateDone(): () => void {
  return useContext(CreateContextCtx) ?? (() => {});
}

export { Badge };

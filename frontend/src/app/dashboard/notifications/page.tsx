"use client";

/** Notifications page — full inbox, unread filter, mark read. */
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
import { fmtDateTime } from "@/lib/format";

type Item = {
  id: string;
  kind: string;
  title: string;
  body: string | null;
  link: string | null;
  read: boolean;
  created_at: string | null;
};

const KIND_ICONS: Record<string, string> = {
  approval: "⚖",
  trading: "📈",
  security: "🛡",
  social: "📣",
  task: "☑",
  error: "⚠",
  info: "ℹ",
};

export default function NotificationsPage() {
  const [items, setItems] = useState<Item[]>([]);
  const [unread, setUnread] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const res = await api<{ unread: number; items: Item[] }>(
        `/notifications?limit=100${unreadOnly ? "&unread_only=true" : ""}`,
      );
      setItems(res.items);
      setUnread(res.unread);
      setError("");
    } catch (e) {
      setError(
        e instanceof ApiError
          ? e.detail
          : e instanceof Error
            ? e.message
            : "Load failed",
      );
    } finally {
      setLoading(false);
    }
  }, [unreadOnly]);

  useEffect(() => {
    setTimeout(() => void load(), 0);
  }, [load]);

  async function markAll() {
    setBusy(true);
    try {
      await api("/notifications/read", { method: "POST", json: { all: true } });
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.detail : "Mark failed");
    } finally {
      setBusy(false);
    }
  }

  async function markOne(id: string) {
    setBusy(true);
    try {
      await api("/notifications/read", { method: "POST", json: { id } });
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.detail : "Mark failed");
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <Spinner label="Notifications load ho rahi hain" />;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <SectionTitle
          title="🔔 Notifications"
          subtitle={`${unread} unread — approvals, security, trading alerts yahan aati hain.`}
        />
        <div className="flex gap-2">
          <Button
            variant="ghost"
            onClick={() => setUnreadOnly((v) => !v)}
          >
            {unreadOnly ? "Show all" : "Unread only"}
          </Button>
          <Button disabled={busy || unread === 0} onClick={markAll}>
            Mark all read
          </Button>
        </div>
      </div>

      {error ? <ErrorNote message={error} /> : null}

      <Card>
        {items.length === 0 ? (
          <EmptyState
            title={unreadOnly ? "Koi unread nahi" : "Inbox khaali hai"}
            hint="Approvals, emergency-stop aur trading alerts yahan dikhte hain."
          />
        ) : (
          <div className="divide-y divide-white/5">
            {items.map((n) => (
              <div
                key={n.id}
                className={`flex flex-wrap items-start justify-between gap-3 py-3 ${
                  n.read ? "opacity-60" : ""
                }`}
              >
                <div className="min-w-0">
                  <div className="text-sm">
                    <span className="mr-2" aria-hidden>
                      {KIND_ICONS[n.kind] ?? "ℹ"}
                    </span>
                    {n.link ? (
                      <Link
                        href={n.link}
                        className={`font-semibold hover:underline ${
                          n.read ? "text-jx-muted" : "text-white"
                        }`}
                      >
                        {n.title}
                      </Link>
                    ) : (
                      <span
                        className={`font-semibold ${
                          n.read ? "text-jx-muted" : "text-white"
                        }`}
                      >
                        {n.title}
                      </span>
                    )}
                    <Badge status={n.read ? "closed" : "pending"}
                      label={n.read ? "read" : "unread"} />
                  </div>
                  {n.body ? (
                    <p className="mt-0.5 text-xs text-jx-muted">{n.body}</p>
                  ) : null}
                  <div className="mt-1 text-[11px] text-jx-muted">
                    {fmtDateTime(n.created_at)}
                  </div>
                </div>
                {!n.read ? (
                  <Button
                    variant="ghost"
                    disabled={busy}
                    onClick={() => void markOne(n.id)}
                  >
                    Mark read
                  </Button>
                ) : null}
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}

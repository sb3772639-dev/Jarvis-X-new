"use client";

/** Topbar notification bell — unread badge, dropdown, mark-all-read. */
import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";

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

export default function NotificationBell() {
  const [open, setOpen] = useState(false);
  const [unread, setUnread] = useState(0);
  const [items, setItems] = useState<Item[]>([]);
  const ref = useRef<HTMLDivElement | null>(null);

  const refresh = useCallback(async () => {
    try {
      const { api } = await import("@/lib/api");
      const res = await api<{ unread: number; items: Item[] }>(
        "/notifications?limit=8",
      );
      setUnread(res.unread);
      setItems(res.items);
    } catch {
      /* bell is best-effort — never blocks the UI */
    }
  }, []);

  useEffect(() => {
    setTimeout(() => void refresh(), 0);
    const t = setInterval(() => void refresh(), 30_000);
    return () => clearInterval(t);
  }, [refresh]);

  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node))
        setOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [open]);

  async function markAll() {
    try {
      const { api } = await import("@/lib/api");
      await api("/notifications/read", {
        method: "POST",
        json: { all: true },
      });
      await refresh();
    } catch {
      /* ignore */
    }
  }

  return (
    <div className="relative" ref={ref}>
      <button
        className="jx-btn jx-btn-ghost relative !px-2.5 !py-1.5"
        aria-label={`Notifications (${unread} unread)`}
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
      >
        🔔
        {unread > 0 ? (
          <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-zinc-500 px-1 text-[10px] font-bold text-white">
            {unread > 99 ? "99+" : unread}
          </span>
        ) : null}
      </button>
      {open ? (
        <div className="jx-card absolute right-0 top-12 z-30 w-80 p-2">
          <div className="flex items-center justify-between px-2 pb-1.5">
            <span className="text-xs font-bold uppercase tracking-wider text-jx-muted">
              Notifications
            </span>
            {unread > 0 ? (
              <button
                className="text-xs text-zinc-300 hover:underline"
                onClick={() => void markAll()}
              >
                Mark all read
              </button>
            ) : null}
          </div>
          {items.length === 0 ? (
            <div className="px-2 py-4 text-center text-xs text-jx-muted">
              Koi notification nahi — sab quiet hai.
            </div>
          ) : (
            <div className="max-h-80 overflow-y-auto">
              {items.map((n) => (
                <Link
                  key={n.id}
                  href={n.link ?? "/dashboard/notifications"}
                  onClick={() => setOpen(false)}
                  className={`block rounded-lg px-2 py-2 text-sm hover:bg-white/5 ${
                    n.read ? "opacity-60" : ""
                  }`}
                >
                  <span className="mr-1.5" aria-hidden>
                    {KIND_ICONS[n.kind] ?? "ℹ"}
                  </span>
                  <span className={n.read ? "text-jx-muted" : "text-white"}>
                    {n.title}
                  </span>
                  {n.body ? (
                    <div className="ml-5 truncate text-xs text-jx-muted">
                      {n.body}
                    </div>
                  ) : null}
                </Link>
              ))}
            </div>
          )}
          <Link
            href="/dashboard/notifications"
            onClick={() => setOpen(false)}
            className="mt-1 block rounded-lg px-2 py-1.5 text-center text-xs text-zinc-300 hover:bg-white/5"
          >
            View all →
          </Link>
        </div>
      ) : null}
    </div>
  );
}

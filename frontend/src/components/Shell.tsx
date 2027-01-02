"use client";

/** Dashboard shell — responsive sidebar + topbar. */
import Link from "next/link";
import Image from "next/image";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { useAuth } from "@/lib/auth";
import NotificationBell from "@/components/NotificationBell";

type NavItem = {
  href: string;
  label: string;
  icon: string;
  perm?: string;
  group: string;
};

const NAV: NavItem[] = [
  { href: "/dashboard", label: "Command Center", icon: "🧭", group: "AI" },
  { href: "/dashboard/chat", label: "AI Chat", icon: "💬", group: "AI" },
  { href: "/dashboard/voice", label: "Voice Assistant", icon: "🎙", group: "AI" },
  { href: "/dashboard/agents", label: "Agents & Runs", icon: "🤖", group: "AI" },
  { href: "/dashboard/memory", label: "Memory", icon: "🧠", group: "AI", perm: "ai.chat" },
  { href: "/dashboard/approvals", label: "Approvals", icon: "⚖", group: "AI", perm: "approval.decide" },
  { href: "/dashboard/notifications", label: "Notifications", icon: "🔔", group: "AI" },
  { href: "/dashboard/video", label: "Video Automation", icon: "🎬", group: "AI", perm: "video.create" },
  { href: "/dashboard/youtube", label: "YouTube", icon: "▶️", group: "AI", perm: "video.create" },
  { href: "/dashboard/social", label: "Social Media", icon: "📣", group: "AI", perm: "social.create" },

  { href: "/dashboard/tasks", label: "Tasks & Projects", icon: "✅", group: "Operations", perm: "task.view" },
  { href: "/dashboard/workflows", label: "Workflows", icon: "⚙", group: "Operations", perm: "task.view" },
  { href: "/dashboard/documents", label: "Documents", icon: "📄", group: "Operations", perm: "doc.view" },
  { href: "/dashboard/browser", label: "Browser Automation", icon: "🌐", group: "Operations" },
  { href: "/dashboard/computer", label: "Computer Control", icon: "🖥", group: "Operations", perm: "computer.use" },

  { href: "/dashboard/crm", label: "CRM & Sales", icon: "🤝", group: "Business", perm: "crm.view" },
  { href: "/dashboard/outreach", label: "Client Finder", icon: "🎯", group: "Business", perm: "crm.view" },
  { href: "/dashboard/whatsapp", label: "WhatsApp", icon: "📲", group: "Business", perm: "crm.view" },
  { href: "/dashboard/jobs", label: "LinkedIn & Jobs", icon: "💼", group: "Business", perm: "task.view" },
  { href: "/dashboard/hr", label: "HR & Recruitment", icon: "📋", group: "Business", perm: "hr.view" },
  { href: "/dashboard/finance", label: "Finance", icon: "💰", group: "Business", perm: "finance.view" },
  { href: "/dashboard/marketing", label: "Analytics", icon: "📊", group: "Business", perm: "report.view" },
  { href: "/dashboard/trading", label: "Trading", icon: "📈", group: "Business", perm: "trading.view" },
  { href: "/dashboard/dropship", label: "Dropshipping", icon: "🛍", group: "Business", perm: "dropship.view" },
  { href: "/dashboard/inventory", label: "Inventory", icon: "📦", group: "Business", perm: "inventory.view" },

  { href: "/dashboard/team", label: "Team & Roles", icon: "👥", group: "Admin", perm: "member.view" },
  { href: "/dashboard/security", label: "Security Center", icon: "🛡", group: "Admin", perm: "security.view" },
  { href: "/dashboard/logs", label: "Logs & Reports", icon: "📜", group: "Admin", perm: "security.view" },
  { href: "/dashboard/integrations", label: "Integrations", icon: "🔗", group: "Admin", perm: "integration.view" },
  { href: "/dashboard/billing", label: "Billing & Plans", icon: "💳", group: "Admin", perm: "billing.view" },
  { href: "/dashboard/settings", label: "Settings", icon: "🛠", group: "Admin" },
  { href: "/dashboard/monitors", label: "Uptime Monitors", icon: "📡", group: "Admin" },
  { href: "/dashboard/health", label: "System Health", icon: "🩺", group: "Admin" },
];

export default function Shell({ children }: { children: ReactNode }) {
  const { me, logout, can } = useAuth();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [menu, setMenu] = useState(false);

  useEffect(() => {
    setTimeout(() => setOpen(false), 0);
  }, [pathname]);

  if (!me) return null;

  const groups = Array.from(new Set(NAV.map((n) => n.group)));
  const visible = NAV.filter((n) => !n.perm || can(n.perm));

  const sidebar = (
    <nav aria-label="Main navigation" className="flex h-full flex-col">
      <div className="flex items-center gap-2.5 px-5 py-5">
        <Image src="/jarvis.svg" alt="Jarvis X" width={36} height={36} unoptimized className="h-9 w-9" />
        <div className="leading-tight">
          <div className="text-sm font-extrabold tracking-wide text-white">
            JARVIS X
          </div>
          <div className="text-[10px] font-semibold uppercase tracking-widest text-jx-muted">
            Enterprise
          </div>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-3 pb-4">
        {groups.map((g) => {
          const items = visible.filter((n) => n.group === g);
          if (!items.length) return null;
          return (
            <div key={g} className="mb-4">
              <div className="px-3 pb-1.5 text-[10px] font-bold uppercase tracking-widest text-jx-muted/70">
                {g}
              </div>
              {items.map((item) => {
                const active =
                  item.href === "/dashboard"
                    ? pathname === "/dashboard"
                    : pathname.startsWith(item.href);
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    aria-current={active ? "page" : undefined}
                    className={`mb-0.5 flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition ${
                      active
                        ? "bg-zinc-400/12 font-semibold text-zinc-300 ring-1 ring-zinc-400/30"
                        : "text-jx-muted hover:bg-white/5 hover:text-white"
                    }`}
                  >
                    <span aria-hidden className="w-4 text-center text-xs">
                      {item.icon}
                    </span>
                    {item.label}
                  </Link>
                );
              })}
            </div>
          );
        })}
      </div>

      <div className="border-t border-jx-line px-4 py-3 text-[11px] text-jx-muted">
        v0.1.0 · local dev build
      </div>
    </nav>
  );

  return (
    <div className="flex min-h-screen">
      {/* Desktop sidebar */}
      <aside className="jx-glass fixed inset-y-0 left-0 z-30 hidden w-60 lg:block">
        {sidebar}
      </aside>

      {/* Mobile drawer */}
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div
            className="absolute inset-0 bg-black/60"
            onClick={() => setOpen(false)}
            aria-hidden
          />
          <aside className="jx-glass absolute inset-y-0 left-0 w-64">
            {sidebar}
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col lg:pl-60">
        {/* Topbar */}
        <header className="jx-glass sticky top-0 z-20 flex items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <button
              className="jx-btn jx-btn-ghost !px-2.5 !py-1.5 lg:hidden"
              onClick={() => setOpen((v) => !v)}
              aria-label="Toggle navigation menu"
            >
              ☰
            </button>
            <div className="min-w-0">
              <div className="truncate text-sm font-bold text-white">
                {me.organization.name}
              </div>
              <div className="flex items-center gap-2 text-[11px] text-jx-muted">
                <span className="jx-dot jx-dot-live" aria-hidden />
                <span className="uppercase tracking-wider">{me.role}</span>
                <span aria-hidden>·</span>
                <span className="truncate">{me.user.email}</span>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <NotificationBell />
          <div className="relative">
            <button
              className="jx-btn jx-btn-ghost !py-1.5"
              onClick={() => setMenu((v) => !v)}
              aria-expanded={menu}
              aria-haspopup="menu"
            >
              <span className="flex h-6 w-6 items-center justify-center rounded-full bg-gradient-to-br from-zinc-400 to-zinc-500 text-[11px] font-black text-black">
                {me.user.full_name.charAt(0).toUpperCase()}
              </span>
              <span className="hidden sm:inline">{me.user.full_name}</span>
            </button>
            {menu && (
              <div
                role="menu"
                className="jx-card absolute right-0 top-12 z-30 w-52 p-2"
                onMouseLeave={() => setMenu(false)}
              >
                <Link
                  role="menuitem"
                  href="/dashboard/settings"
                  className="block rounded-lg px-3 py-2 text-sm text-jx-muted hover:bg-white/5 hover:text-white"
                  onClick={() => setMenu(false)}
                >
                  ⚙ Settings
                </Link>
                <button
                  role="menuitem"
                  className="block w-full rounded-lg px-3 py-2 text-left text-sm text-zinc-300 hover:bg-zinc-500/10"
                  onClick={() => void logout()}
                >
                  ⇥ Sign out
                </button>
              </div>
            )}
          </div>
          </div>
        </header>

        <main id="main" className="min-w-0 flex-1 px-4 py-6 sm:px-6">
          {children}
        </main>
      </div>
    </div>
  );
}

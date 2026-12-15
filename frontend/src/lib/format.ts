/** Formatting helpers shared across the dashboard. */

export function fmtMoney(v: number | string | null | undefined, currency = "USD"): string {
  const n = typeof v === "string" ? parseFloat(v) : (v ?? 0);
  if (Number.isNaN(n)) return "—";
  try {
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency,
      maximumFractionDigits: 2,
    }).format(n);
  } catch {
    return `${n.toFixed(2)} ${currency}`;
  }
}

export function fmtDate(v: string | null | undefined): string {
  if (!v) return "—";
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

export function fmtDateTime(v: string | null | undefined): string {
  if (!v) return "—";
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function fmtBytes(v: number | null | undefined): string {
  if (!v && v !== 0) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let n = v;
  let i = 0;
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024;
    i++;
  }
  return `${n.toFixed(n < 10 && i > 0 ? 1 : 0)} ${units[i]}`;
}

export const STATUS_COLORS: Record<string, string> = {
  // generic
  active: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  pending: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  approved: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  rejected: "bg-red-500/15 text-red-300 border-red-500/40",
  cancelled: "bg-slate-500/15 text-slate-300 border-slate-500/40",
  expired: "bg-slate-500/15 text-slate-400 border-slate-500/40",
  // tasks
  todo: "bg-slate-500/15 text-slate-300 border-slate-500/40",
  in_progress: "bg-sky-500/15 text-sky-300 border-sky-500/40",
  review: "bg-violet-500/15 text-violet-300 border-violet-500/40",
  blocked: "bg-red-500/15 text-red-300 border-red-500/40",
  done: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  // finance
  draft: "bg-slate-500/15 text-slate-300 border-slate-500/40",
  sent: "bg-sky-500/15 text-sky-300 border-sky-500/40",
  paid: "bg-emerald-500/15 text-emerald-300 border-emerald-300/40",
  overdue: "bg-red-500/15 text-red-300 border-red-500/40",
  // crm
  new: "bg-cyan-500/15 text-cyan-300 border-cyan-500/40",
  contacted: "bg-sky-500/15 text-sky-300 border-sky-500/40",
  qualified: "bg-violet-500/15 text-violet-300 border-violet-500/40",
  converted: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  lost: "bg-red-500/15 text-red-300 border-red-500/40",
  lead: "bg-slate-500/15 text-slate-300 border-slate-500/40",
  proposal: "bg-sky-500/15 text-sky-300 border-sky-500/40",
  negotiation: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  won: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  // hr
  probation: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  on_leave: "bg-violet-500/15 text-violet-300 border-violet-500/40",
  terminated: "bg-red-500/15 text-red-300 border-red-500/40",
  // integration / misc
  connected: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  not_configured: "bg-slate-500/15 text-slate-400 border-slate-500/40",
  awaiting_auth: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  error: "bg-red-500/15 text-red-300 border-red-500/40",
  disabled: "bg-slate-500/15 text-slate-400 border-slate-500/40",
  clean: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  suspicious: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  trialing: "bg-cyan-500/15 text-cyan-300 border-cyan-500/40",
  past_due: "bg-red-500/15 text-red-300 border-red-500/40",
  open: "bg-sky-500/15 text-sky-300 border-sky-500/40",
  in_progress_ticket: "bg-violet-500/15 text-violet-300 border-violet-500/40",
  answered: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  closed: "bg-slate-500/15 text-slate-400 border-slate-500/40",
  running: "bg-cyan-500/15 text-cyan-300 border-cyan-500/40",
  completed: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  failed: "bg-red-500/15 text-red-300 border-red-500/40",
  stopped: "bg-red-500/15 text-red-300 border-red-500/40",
  blocked_approval: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  // analytics / misc
  info: "bg-sky-500/15 text-sky-300 border-sky-500/40",
  ok: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  not_supported: "bg-slate-500/15 text-slate-400 border-slate-500/40",
  scheduled: "bg-sky-500/15 text-sky-300 border-sky-500/40",
  // trading
  filled: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  submitted: "bg-sky-500/15 text-sky-300 border-sky-500/40",
  pending_approval: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  paper: "bg-cyan-500/15 text-cyan-300 border-cyan-500/40",
  live: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  halted: "bg-red-500/15 text-red-300 border-red-500/40",
  long: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  short: "bg-red-500/15 text-red-300 border-red-500/40",
  no_signal: "bg-slate-500/15 text-slate-400 border-slate-500/40",
  yahoo: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  demo: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  // dropshipping
  researching: "bg-sky-500/15 text-sky-300 border-sky-500/40",
  selected: "bg-cyan-500/15 text-cyan-300 border-cyan-500/40",
  listed: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  ordered_from_supplier: "bg-sky-500/15 text-sky-300 border-sky-500/40",
  shipped: "bg-violet-500/15 text-violet-300 border-violet-500/40",
  refund_requested: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  refunded: "bg-slate-500/15 text-slate-400 border-slate-500/40",
  verified_manually: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
};

export function statusClass(status: string): string {
  return (
    STATUS_COLORS[status] ??
    "bg-slate-500/15 text-slate-300 border-slate-500/40"
  );
}

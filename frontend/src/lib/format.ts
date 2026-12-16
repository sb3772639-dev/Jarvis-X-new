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
  active: "bg-zinc-400/15 text-zinc-100 border-zinc-400/40",
  pending: "bg-zinc-500/20 text-zinc-200 border-zinc-500/50",
  approved: "bg-zinc-400/15 text-zinc-100 border-zinc-400/40",
  rejected: "bg-zinc-200/25 text-zinc-50 border-zinc-200/60",
  cancelled: "bg-zinc-600/15 text-zinc-400 border-zinc-600/40",
  expired: "bg-zinc-600/15 text-zinc-400 border-zinc-600/40",
  // tasks
  todo: "bg-zinc-600/15 text-zinc-400 border-zinc-600/40",
  in_progress: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  review: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  blocked: "bg-zinc-200/25 text-zinc-50 border-zinc-200/60",
  done: "bg-zinc-400/15 text-zinc-100 border-zinc-400/40",
  // finance
  draft: "bg-zinc-600/15 text-zinc-400 border-zinc-600/40",
  sent: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  paid: "bg-zinc-400/15 text-zinc-100 border-zinc-400/40",
  overdue: "bg-zinc-200/25 text-zinc-50 border-zinc-200/60",
  // crm
  new: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  contacted: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  qualified: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  converted: "bg-zinc-400/15 text-zinc-100 border-zinc-400/40",
  lost: "bg-zinc-200/25 text-zinc-50 border-zinc-200/60",
  lead: "bg-zinc-600/15 text-zinc-400 border-zinc-600/40",
  proposal: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  negotiation: "bg-zinc-500/20 text-zinc-200 border-zinc-500/50",
  won: "bg-zinc-400/15 text-zinc-100 border-zinc-400/40",
  // hr
  probation: "bg-zinc-500/20 text-zinc-200 border-zinc-500/50",
  on_leave: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  terminated: "bg-zinc-200/25 text-zinc-50 border-zinc-200/60",
  // integration / misc
  connected: "bg-zinc-400/15 text-zinc-100 border-zinc-400/40",
  not_configured: "bg-zinc-600/15 text-zinc-400 border-zinc-600/40",
  awaiting_auth: "bg-zinc-500/20 text-zinc-200 border-zinc-500/50",
  error: "bg-zinc-200/25 text-zinc-50 border-zinc-200/60",
  disabled: "bg-zinc-600/15 text-zinc-400 border-zinc-600/40",
  clean: "bg-zinc-400/15 text-zinc-100 border-zinc-400/40",
  suspicious: "bg-zinc-500/20 text-zinc-200 border-zinc-500/50",
  trialing: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  past_due: "bg-zinc-200/25 text-zinc-50 border-zinc-200/60",
  open: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  in_progress_ticket: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  answered: "bg-zinc-400/15 text-zinc-100 border-zinc-400/40",
  closed: "bg-zinc-600/15 text-zinc-400 border-zinc-600/40",
  running: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  completed: "bg-zinc-400/15 text-zinc-100 border-zinc-400/40",
  failed: "bg-zinc-200/25 text-zinc-50 border-zinc-200/60",
  stopped: "bg-zinc-200/25 text-zinc-50 border-zinc-200/60",
  blocked_approval: "bg-zinc-500/20 text-zinc-200 border-zinc-500/50",
  // analytics / misc
  info: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  ok: "bg-zinc-400/15 text-zinc-100 border-zinc-400/40",
  not_supported: "bg-zinc-600/15 text-zinc-400 border-zinc-600/40",
  scheduled: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  // trading
  filled: "bg-zinc-400/15 text-zinc-100 border-zinc-400/40",
  submitted: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  pending_approval: "bg-zinc-500/20 text-zinc-200 border-zinc-500/50",
  paper: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  live: "bg-zinc-500/20 text-zinc-200 border-zinc-500/50",
  halted: "bg-zinc-200/25 text-zinc-50 border-zinc-200/60",
  long: "bg-zinc-400/15 text-zinc-100 border-zinc-400/40",
  short: "bg-zinc-200/25 text-zinc-50 border-zinc-200/60",
  no_signal: "bg-zinc-600/15 text-zinc-400 border-zinc-600/40",
  yahoo: "bg-zinc-400/15 text-zinc-100 border-zinc-400/40",
  demo: "bg-zinc-500/20 text-zinc-200 border-zinc-500/50",
  // dropshipping
  researching: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  selected: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  listed: "bg-zinc-400/15 text-zinc-100 border-zinc-400/40",
  ordered_from_supplier: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  shipped: "bg-zinc-500/15 text-zinc-300 border-zinc-500/40",
  refund_requested: "bg-zinc-500/20 text-zinc-200 border-zinc-500/50",
  refunded: "bg-zinc-600/15 text-zinc-400 border-zinc-600/40",
  verified_manually: "bg-zinc-400/15 text-zinc-100 border-zinc-400/40",
};

export function statusClass(status: string): string {
  return (
    STATUS_COLORS[status] ??
    "bg-zinc-600/15 text-zinc-400 border-zinc-600/40"
  );
}

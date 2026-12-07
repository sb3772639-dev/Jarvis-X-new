/** Shared UI primitives — consistent, accessible, theme-aware. */
"use client";

import type { ReactNode, InputHTMLAttributes, TextareaHTMLAttributes, SelectHTMLAttributes } from "react";
import { statusClass } from "@/lib/format";

export function Card({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return <div className={`jx-card p-5 ${className}`}>{children}</div>;
}

export function SectionTitle({
  title,
  subtitle,
  action,
}: {
  title: string;
  subtitle?: string;
  action?: ReactNode;
}) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-bold tracking-tight text-white sm:text-2xl">
          {title}
        </h1>
        {subtitle ? (
          <p className="mt-1 text-sm text-jx-muted">{subtitle}</p>
        ) : null}
      </div>
      {action}
    </div>
  );
}

export function Badge({ status, label }: { status: string; label?: string }) {
  return (
    <span className={`jx-badge border ${statusClass(status)}`}>
      {(label ?? status).replace(/_/g, " ")}
    </span>
  );
}

export function Button({
  children,
  variant = "primary",
  className = "",
  ...props
}: {
  children: ReactNode;
  variant?: "primary" | "ghost" | "danger";
} & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  const v =
    variant === "primary"
      ? "jx-btn-primary"
      : variant === "danger"
        ? "jx-btn-danger"
        : "jx-btn-ghost";
  return (
    <button className={`jx-btn ${v} ${className}`} {...props}>
      {children}
    </button>
  );
}

export function Input({
  label,
  hint,
  className = "",
  ...props
}: { label?: string; hint?: string } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="block">
      {label ? (
        <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-jx-muted">
          {label}
        </span>
      ) : null}
      <input className={`jx-input ${className}`} {...props} />
      {hint ? <span className="mt-1 block text-xs text-jx-muted">{hint}</span> : null}
    </label>
  );
}

export function Textarea({
  label,
  className = "",
  ...props
}: { label?: string } & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return (
    <label className="block">
      {label ? (
        <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-jx-muted">
          {label}
        </span>
      ) : null}
      <textarea className={`jx-input resize-y ${className}`} {...props} />
    </label>
  );
}

export function Select({
  label,
  children,
  className = "",
  ...props
}: { label?: string; children: ReactNode } & SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <label className="block">
      {label ? (
        <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-jx-muted">
          {label}
        </span>
      ) : null}
      <select className={`jx-input ${className}`} {...props}>
        {children}
      </select>
    </label>
  );
}

export function StatCard({
  label,
  value,
  hint,
  accent = false,
}: {
  label: string;
  value: ReactNode;
  hint?: string;
  accent?: boolean;
}) {
  return (
    <div className={`jx-card p-4 ${accent ? "ring-1 ring-cyan-400/40" : ""}`}>
      <div className="text-xs font-semibold uppercase tracking-wider text-jx-muted">
        {label}
      </div>
      <div
        className={`mt-1.5 text-2xl font-bold ${accent ? "jx-grad-text" : "text-white"}`}
      >
        {value}
      </div>
      {hint ? <div className="mt-1 text-xs text-jx-muted">{hint}</div> : null}
    </div>
  );
}

export function EmptyState({
  title,
  hint,
  action,
}: {
  title: string;
  hint?: string;
  action?: ReactNode;
}) {
  return (
    <div className="jx-card flex flex-col items-center justify-center gap-2 p-10 text-center">
      <div className="text-3xl" aria-hidden>
        ◈
      </div>
      <div className="font-semibold text-white">{title}</div>
      {hint ? <p className="max-w-md text-sm text-jx-muted">{hint}</p> : null}
      {action}
    </div>
  );
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div
      className="flex items-center gap-3 text-sm text-jx-muted"
      role="status"
      aria-live="polite"
    >
      <span
        className="inline-block h-4 w-4 animate-spin rounded-full border-2 border-cyan-400 border-t-transparent"
        aria-hidden
      />
      {label}…
    </div>
  );
}

export function ErrorNote({ message }: { message: string }) {
  if (!message) return null;
  return (
    <div
      role="alert"
      className="rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-200"
    >
      {message}
    </div>
  );
}

export function SuccessNote({ message }: { message: string }) {
  if (!message) return null;
  return (
    <div
      role="status"
      className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-sm text-emerald-200"
    >
      {message}
    </div>
  );
}

export function Modal({
  open,
  title,
  onClose,
  children,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  if (!open) return null;
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label={title}
    >
      <div
        className="jx-card max-h-[85vh] w-full max-w-lg overflow-y-auto p-6"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-bold text-white">{title}</h2>
          <button
            className="jx-btn jx-btn-ghost !px-2.5 !py-1"
            onClick={onClose}
            aria-label="Close dialog"
          >
            ✕
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

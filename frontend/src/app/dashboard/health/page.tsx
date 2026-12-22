"use client";

/** System Health Monitoring — live backend/db/AI + hardware info. */
import { useCallback, useEffect, useState } from "react";
import {
  Badge,
  Button,
  Card,
  SectionTitle,
  Spinner,
  StatCard,
} from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { useLiveStatus } from "@/lib/useLiveStatus";

type Health = {
  status: string;
  app: string;
  version: string;
  env: string;
  time: string;
  database: { ok: boolean; error: string | null };
  ai: {
    provider: string;
    ollama: boolean;
    gemini?: { configured: boolean; model: string };
  };
};

type SystemInfo = {
  os: string;
  python: string;
  ram_gb: number | null;
  gpu: string | null;
  recommended_models: string[];
  ollama_installed: boolean;
};

export default function HealthPage() {
  const [health, setHealth] = useState<Health | null>(null);
  const [sys, setSys] = useState<SystemInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [checkedAt, setCheckedAt] = useState<string | null>(null);

  // Spec §17 — WebSocket live channel: connected dikhta hai + har push
  // notification yahan "last event" ke tor par nazar aata hai.
  const live = useLiveStatus();

  const load = useCallback(async () => {
    try {
      const [h, s] = await Promise.all([
        api<Health>("/health"),
        api<SystemInfo>("/system-info"),
      ]);
      setHealth(h);
      setSys(s);
      setCheckedAt(new Date().toISOString());
      setError("");
    } catch (e) {
      setError(
        e instanceof ApiError
          ? e.detail
          : e instanceof Error
            ? e.message
            : "Health check failed",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setTimeout(() => void load(), 0);
    const t = setInterval(() => void load(), 15_000);
    return () => clearInterval(t);
  }, [load]);

  if (loading && !health) return <Spinner label="Health check chal raha hai" />;

  const ok = health?.status === "ok";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <SectionTitle
          title="🩺 System Health"
          subtitle="15s auto-refresh — backend, database, Ollama aur hardware ki asli halat."
        />
        <div className="flex items-center gap-3">
          <Badge
            status={live.connected ? "ok" : "info"}
            label={live.connected ? "● LIVE" : "○ polling"}
          />
          {checkedAt ? (
            <span className="text-xs text-jx-muted">
              checked {fmtDateTime(checkedAt)}
            </span>
          ) : null}
          <Button variant="ghost" onClick={() => void load()}>
            ↻ Refresh now
          </Button>
        </div>
      </div>

      {error ? (
        <div className="jx-card border-zinc-500/40 p-4 text-sm text-zinc-300">
          Backend reachable nahi: {error}
        </div>
      ) : null}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <StatCard
          label="Overall"
          value={health?.status ?? "…"}
          hint={ok ? "sab theek" : "degraded — check below"}
          accent={ok}
        />
        <StatCard
          label="Database"
          value={health?.database.ok ? "OK" : "DOWN"}
          hint={health?.database.error ?? "sqlite/postgres"}
        />
        <StatCard
          label="AI Brain"
          value={
            health?.ai.provider === "gemini"
              ? health?.ai.gemini?.configured
                ? "Gemini"
                : "Gemini (no key)"
              : health?.ai.ollama
                ? "Ollama"
                : "Offline"
          }
          hint={`provider: ${health?.ai.provider ?? "—"}${
            health?.ai.provider === "gemini" && health?.ai.gemini?.model
              ? ` · ${health.ai.gemini.model}`
              : ""
          }`}
          accent={
            health?.ai.provider === "gemini"
              ? Boolean(health?.ai.gemini?.configured)
              : Boolean(health?.ai.ollama)
          }
        />
        <StatCard
          label="Environment"
          value={health?.env ?? "…"}
          hint={`v${health?.version ?? "?"}`}
        />
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <h3 className="mb-3 font-bold">Service detail</h3>
          <ul className="space-y-2 text-sm">
            <li className="flex items-center justify-between">
              <span className="text-jx-muted">App</span>
              <span>
                {health?.app ?? "—"}{" "}
                <Badge status={ok ? "ok" : "error"} label={health?.status ?? ""} />
              </span>
            </li>
            <li className="flex items-center justify-between">
              <span className="text-jx-muted">Database</span>
              <Badge
                status={health?.database.ok ? "ok" : "error"}
                label={health?.database.ok ? "connected" : "error"}
              />
            </li>
            <li className="flex items-center justify-between">
              <span className="text-jx-muted">Ollama (local)</span>
              <Badge
                status={health?.ai.ollama ? "ok" : "not_configured"}
                label={health?.ai.ollama ? "reachable" : "unreachable"}
              />
            </li>
            <li className="flex items-center justify-between">
              <span className="text-jx-muted">Gemini (cloud)</span>
              <Badge
                status={health?.ai.gemini?.configured ? "ok" : "not_configured"}
                label={
                  health?.ai.gemini?.configured
                    ? (health?.ai.gemini?.model ?? "configured")
                    : "no key"
                }
              />
            </li>
            <li className="flex items-center justify-between">
              <span className="text-jx-muted">Server time</span>
              <span className="text-xs">
                {health ? fmtDateTime(health.time) : "—"}
              </span>
            </li>
          </ul>
          {!health?.ai.ollama &&
          !(
            health?.ai.provider === "gemini" &&
            health?.ai.gemini?.configured
          ) ? (
            <p className="mt-3 rounded-lg border border-zinc-500/30 bg-zinc-500/5 p-2 text-xs text-zinc-200">
              Ollama band hai aur Gemini key nahi — AI chat degraded rahegi.{" "}
              <code>ollama serve</code> start karo ya GEMINI_API_KEY daalo.
            </p>
          ) : null}
        </Card>

        <Card>
          <h3 className="mb-3 font-bold">Hardware & model advice</h3>
          <ul className="space-y-2 text-sm">
            <li className="flex items-start justify-between gap-3">
              <span className="text-jx-muted">OS</span>
              <span className="text-right text-xs">{sys?.os ?? "—"}</span>
            </li>
            <li className="flex items-center justify-between">
              <span className="text-jx-muted">Python</span>
              <span>{sys?.python ?? "—"}</span>
            </li>
            <li className="flex items-center justify-between">
              <span className="text-jx-muted">RAM</span>
              <span>{sys?.ram_gb ? `${sys.ram_gb} GB` : "unknown"}</span>
            </li>
            <li className="flex items-start justify-between gap-3">
              <span className="text-jx-muted">GPU</span>
              <span className="text-right text-xs">{sys?.gpu ?? "none detected"}</span>
            </li>
            <li className="flex items-center justify-between">
              <span className="text-jx-muted">Ollama installed</span>
              <Badge
                status={sys?.ollama_installed ? "ok" : "not_configured"}
                label={sys?.ollama_installed ? "yes" : "no"}
              />
            </li>
          </ul>
          {sys?.recommended_models.length ? (
            <div className="mt-3 border-t border-white/10 pt-3">
              <div className="mb-1 text-xs font-semibold uppercase tracking-wider text-jx-muted">
                Aapki RAM ke liye recommended models
              </div>
              <div className="flex flex-wrap gap-2">
                {sys.recommended_models.map((m) => (
                  <Badge key={m} status="info" label={m} />
                ))}
              </div>
            </div>
          ) : null}
        </Card>
      </div>

      <p className="text-xs text-jx-muted">
        Ye sab asli backend probes hain — koi hardcoded &quot;green&quot; nahi. Agar
        kuch down hai to yahan red dikhega.
      </p>
    </div>
  );
}

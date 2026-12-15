"use client";

/** Voice Assistant — real command history + controls reference (spec Part 3/22). */
import { useCallback, useEffect, useState } from "react";
import {
  Badge,
  Card,
  EmptyState,
  ErrorNote,
  SectionTitle,
  Spinner,
} from "@/components/ui";
import { ApiError, api } from "@/lib/api";

type AuditItem = {
  id: string;
  action: string;
  actor: string;
  entity: string;
  entity_id: string | null;
  detail: string | null;
  created_at: string | null;
};

type VoiceRow = {
  id: string;
  text: string;
  reply: string;
  status: string;
  agent: string;
  at: string | null;
};

function parseDetail(raw: string | null): Record<string, unknown> {
  if (!raw) return {};
  try {
    const d = JSON.parse(raw);
    return d && typeof d === "object" ? (d as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}

function errText(e: unknown): string {
  if (e instanceof ApiError) return e.detail || `Failed (${e.status})`;
  return e instanceof Error ? e.message : "Something went wrong";
}

export default function VoicePage() {
  const [rows, setRows] = useState<VoiceRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const res = await api<{ items: AuditItem[] }>(
        "/security/audit-logs?action=agent.voice_command&limit=50",
      );
      setRows(
        res.items
          .map((i) => {
            const d = parseDetail(i.detail);
            return {
              id: i.id,
              text: typeof d.text === "string" ? d.text : "",
              reply: typeof d.reply === "string" ? d.reply : "",
              status: typeof d.status === "string" ? d.status : "",
              agent: typeof d.agent === "string" ? d.agent : "",
              at: i.created_at,
            };
          })
          .filter((r) => r.text || r.reply),
      );
      setError("");
    } catch (e) {
      setError(errText(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (loading) return <Spinner label="Voice history load ho raha hai" />;

  return (
    <div className="space-y-6">
      <SectionTitle
        title="🎙 Voice Assistant"
        subtitle="Bolo: 'Hey Jarvis' — JARVIS sunta hai, jawab deta hai. Yahan har di hui command aur JARVIS ka jawab (asli audit record) hai."
      />

      {error ? <ErrorNote message={error} /> : null}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card>
          <h3 className="mb-2 font-bold">Hotkeys (desktop par)</h3>
          <ul className="space-y-1.5 text-sm text-jx-muted">
            <li>
              <span className="font-mono text-cyan-300">Hey Jarvis</span> —
              wake word, phir command bolo
            </li>
            <li>
              <span className="font-mono text-cyan-300">Ctrl+Alt+M</span> —
              mic mute / unmute
            </li>
            <li>
              <span className="font-mono text-cyan-300">Ctrl+Alt+T</span> —
              push-to-talk (abhi bolo)
            </li>
            <li>
              <span className="font-mono text-cyan-300">
                Ctrl+Alt+Shift+E
              </span>{" "}
              — Emergency Stop (sirf activate hota hai)
            </li>
          </ul>
          <p className="mt-3 text-xs text-jx-muted">
            Mic level check: <code>python desktop\voice.py --self-test</code> —
            &quot;TOO QUIET&quot; aaye to Windows Sound &gt; Input me mic
            Volume 100 + Boost lagayen.
          </p>
        </Card>

        <Card>
          <h3 className="mb-2 font-bold">Latency — imandar numbers</h3>
          <ul className="space-y-1.5 text-sm text-jx-muted">
            <li>
              Greeting / apps / tasks / chitchat:{" "}
              <span className="text-emerald-400">local, ~0s</span> (koi AI call
              nahi)
            </li>
            <li>
              AI sawal: <span className="text-amber-400">6–16s</span> (1 Gemini
              call, network-bound) + awaz ~5s
            </li>
            <li>
              Roman Urdu = ab <b>1</b> AI call (doosra rewrite call skip hota
              hai)
            </li>
            <li>Sub-second AI jawab network se mumkin nahi — honest limit.</li>
          </ul>
        </Card>
      </div>

      <Card>
        <h3 className="mb-3 font-bold">Voice command history ({rows.length})</h3>
        {rows.length === 0 ? (
          <EmptyState
            title="Abhi tak koi voice command nahi"
            hint="Laptop par 'Hey Jarvis' bolo — uski har command yahan audit ke saath dikhegi."
          />
        ) : (
          <div className="space-y-2">
            {rows.map((r) => (
              <div
                key={r.id}
                className="rounded-lg border border-white/10 p-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-sm font-semibold text-cyan-300">
                    🗣 {r.text}
                  </span>
                  <div className="flex items-center gap-2">
                    {r.status ? (
                      <Badge
                        status={
                          r.status === "completed"
                            ? "success"
                            : r.status === "stopped"
                              ? "error"
                              : "warning"
                        }
                        label={r.status}
                      />
                    ) : null}
                    <span className="text-[11px] text-jx-muted">
                      {r.at ? new Date(r.at).toLocaleString() : ""}
                    </span>
                  </div>
                </div>
                <p className="mt-1 text-sm text-jx-muted">
                  <span className="text-jx-muted/70">JARVIS:</span>{" "}
                  {r.reply || "(koi jawab nahi)"}
                </p>
                {r.agent ? (
                  <p className="mt-1 text-[11px] text-jx-muted">
                    agent: {r.agent}
                  </p>
                ) : null}
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}

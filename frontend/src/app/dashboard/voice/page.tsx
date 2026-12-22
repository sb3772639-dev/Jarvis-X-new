"use client";

/** Voice Assistant — LIVE control panel (spec §6) + command history.
 *  Panel ka data asli hai: config files, voice.log (mic level + latency),
 *  pyaudio device list. Koi simulated meter nahi. */
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorNote,
  Input,
  SectionTitle,
  Select,
  Spinner,
  SuccessNote,
} from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { useAuth } from "@/lib/auth";

type MicLevel = { score: number; loudest: number; at: string | null };
type Latency = Record<string, number | string> & { raw?: string };
type VoiceStatus = {
  config: Record<string, number | string>;
  tts: { rate: number; volume: number; voice: string };
  listener: { alive: boolean; age_seconds: number | null;
              last_activity_at: string | null };
  mic_level: MicLevel | null;
  latency: Latency | null;
  mic: { available: boolean; reason?: string; default?: string;
         devices: Array<{ index: number; name: string; channels: number;
                          is_default: boolean }> };
  stt: { chain: string[]; offline_model: boolean; language: string;
         note: string };
  tts_engine: { engine: string; voice: string };
  apply_note: string;
};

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
  const { can } = useAuth();
  const [rows, setRows] = useState<VoiceRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  // --- live control panel state (§6) ---
  const [status, setStatus] = useState<VoiceStatus | null>(null);
  const [statusErr, setStatusErr] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveNote, setSaveNote] = useState("");
  const [saveErr, setSaveErr] = useState("");
  const [form, setForm] = useState<Record<string, string>>({});
  const [ttsForm, setTtsForm] = useState({ rate: "", volume: "", voice: "" });
  const formTouched = useRef(false);

  const loadStatus = useCallback(async () => {
    try {
      const s = await api<VoiceStatus>("/voice/status");
      setStatus(s);
      setStatusErr("");
      // form sirf tab refill kare jab user ne edit na ki ho (poll se
      // typing kabhi na udaye)
      if (!formTouched.current) {
        setForm(Object.fromEntries(
          Object.entries(s.config).map(([k, v]) => [k, String(v)])));
        setTtsForm({ rate: String(s.tts.rate),
                     volume: String(s.tts.volume), voice: s.tts.voice });
      }
    } catch (e) {
      setStatusErr(errText(e));
    }
  }, []);

  useEffect(() => {
    setTimeout(() => void loadStatus(), 0);
    const t = setInterval(() => void loadStatus(), 4000);
    return () => clearInterval(t);
  }, [loadStatus]);

  const canEdit = can("org.edit");

  async function saveConfig() {
    if (!status) return;
    setSaving(true); setSaveErr(""); setSaveNote("");
    try {
      // sirf asli badle hue keys bhejo (audit chhota aur saaf rahe)
      const patch: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(form)) {
        if (String(status.config[k]) !== v) {
          patch[k] = Number.isNaN(Number(v)) ? v : Number(v);
        }
      }
      if (Object.keys(patch).length === 0) {
        setSaveNote("Koi badlav nahi — sab pehle jaisa hai.");
        return;
      }
      const res = await api<{ config: Record<string, unknown>;
                              apply_note: string }>(
        "/voice/config", { method: "PUT", json: patch });
      setSaveNote(`Saved. ${res.apply_note}`);
      formTouched.current = false;
      await loadStatus();
    } catch (e) {
      setSaveErr(errText(e));
    } finally {
      setSaving(false);
    }
  }

  async function saveTts() {
    setSaving(true); setSaveErr(""); setSaveNote("");
    try {
      const patch: Record<string, unknown> = {};
      if (ttsForm.rate !== "" && status &&
          Number(ttsForm.rate) !== status.tts.rate) patch.rate = Number(ttsForm.rate);
      if (ttsForm.volume !== "" && status &&
          Number(ttsForm.volume) !== status.tts.volume) patch.volume = Number(ttsForm.volume);
      if (status && ttsForm.voice !== status.tts.voice) patch.voice = ttsForm.voice;
      if (Object.keys(patch).length === 0) {
        setSaveNote("Koi badlav nahi — sab pehle jaisa hai.");
        return;
      }
      const res = await api<{ tts: Record<string, unknown>;
                              apply_note: string }>(
        "/voice/tts", { method: "PUT", json: patch });
      setSaveNote(`Saved. ${res.apply_note}`);
      formTouched.current = false;
      await loadStatus();
    } catch (e) {
      setSaveErr(errText(e));
    } finally {
      setSaving(false);
    }
  }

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
    setTimeout(() => void load(), 0);
  }, [load]);

  if (loading) return <Spinner label="Voice history load ho raha hai" />;

  return (
    <div className="space-y-6">
      <SectionTitle
        title="🎙 Voice Assistant"
        subtitle="Bolo: 'Hey Jarvis' — JARVIS sunta hai, jawab deta hai. Yahan har di hui command aur JARVIS ka jawab (asli audit record) hai."
      />

      {error ? <ErrorNote message={error} /> : null}
      {statusErr ? <ErrorNote message={statusErr} /> : null}
      {saveErr ? <ErrorNote message={saveErr} /> : null}
      {saveNote ? <SuccessNote message={saveNote} /> : null}

      {/* ---------------- LIVE voice control panel (spec §6) --------------- */}
      <Card>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-bold">🎛 Live voice panel</h3>
          {status && (
            <span className="jx-badge border border-zinc-500/60 text-zinc-300">
              <span className={`jx-dot ${status.listener.alive ? "jx-dot-live" : ""}`} />
              {status.listener.alive
                ? `Listener LIVE · last activity ${status.listener.age_seconds}s ago`
                : `Listener ka data nahi (${status.listener.age_seconds ?? "?"}s purana)`}
            </span>
          )}
        </div>

        {!status && !statusErr ? (
          <Spinner label="Panel load ho raha hai" />
        ) : status ? (
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
            {/* --- col 1: live diagnostics (asli voice.log data) --- */}
            <div className="space-y-4">
              <div>
                <div className="mb-1.5 flex items-center justify-between">
                  <span className="text-xs font-semibold uppercase tracking-wide text-jx-muted">
                    Input level (live)
                  </span>
                  <span className="font-mono text-xs text-zinc-300">
                    {status.mic_level
                      ? `RMS ${Math.round(status.mic_level.loudest)}`
                      : "—"}
                  </span>
                </div>
                <div className="h-3 overflow-hidden rounded-full bg-jx-line">
                  <div
                    className="h-full rounded-full bg-gradient-to-r from-zinc-500 via-zinc-300 to-white transition-all duration-500"
                    style={{
                      width: status.mic_level
                        ? `${Math.min(100, (status.mic_level.loudest / 5000) * 100)}%`
                        : "0%",
                    }}
                  />
                </div>
                <p className="mt-1 text-[11px] text-jx-muted">
                  Mic ki asli RMS jo listener har wake-scan me log karta hai
                  (har ~2.5s). Bolne par bar upar jayega.
                </p>
              </div>

              <div>
                <div className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-jx-muted">
                  Last measured latency
                </div>
                {status.latency ? (
                  <div className="flex flex-wrap gap-1.5">
                    {["wake", "stt", "dispatch", "ack", "e2e"].map((k) =>
                      k in status.latency! ? (
                        <span key={k}
                          className="jx-badge border border-zinc-500/60 text-zinc-300">
                          {k}: {String(status.latency![k])}ms
                        </span>
                      ) : null,
                    )}
                  </div>
                ) : (
                  <p className="text-sm text-jx-muted">
                    Abhi tak koi measurement nahi — ek command boliye, phir
                    yahan asli numbers aayenge.
                  </p>
                )}
              </div>

              <div className="rounded-lg border border-jx-line p-3 text-sm">
                <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-jx-muted">
                  Providers
                </div>
                <p className="text-jx-muted">
                  STT: <span className="text-zinc-300">{status.stt.chain[0]}</span>
                  {" · offline fallback: "}
                  <span className="text-zinc-300">
                    {status.stt.offline_model ? "vosk installed" : "nahi (English hi)"}
                  </span>
                </p>
                <p className="mt-1 text-jx-muted">
                  TTS: <span className="text-zinc-300">{status.tts_engine.engine}</span>
                  {" · voice: "}
                  <span className="text-zinc-300">{status.tts_engine.voice}</span>
                </p>
                <p className="mt-1 text-[11px] text-jx-muted">{status.stt.note}</p>
              </div>
            </div>

            {/* --- col 2: wake & mic settings (voice_config.json) --- */}
            <div className="space-y-3">
              <div className="text-xs font-semibold uppercase tracking-wide text-jx-muted">
                Wake &amp; mic settings
              </div>
              <label className="block">
                <span className="mb-1 flex items-center justify-between text-xs text-jx-muted">
                  Wake threshold <b className="font-mono text-zinc-300">{form.wake_threshold}</b>
                </span>
                <input type="range" min={0.05} max={0.95} step={0.01}
                  value={Number(form.wake_threshold ?? 0.15)}
                  disabled={!canEdit}
                  onChange={(e) => {
                    formTouched.current = true;
                    setForm({ ...form, wake_threshold: e.target.value });
                  }}
                  className="w-full accent-white" />
              </label>
              <label className="block">
                <span className="mb-1 flex items-center justify-between text-xs text-jx-muted">
                  Mic gain (dB) <b className="font-mono text-zinc-300">{form.mic_gain_db}</b>
                </span>
                <input type="range" min={0} max={40} step={1}
                  value={Number(form.mic_gain_db ?? 20)}
                  disabled={!canEdit}
                  onChange={(e) => {
                    formTouched.current = true;
                    setForm({ ...form, mic_gain_db: e.target.value });
                  }}
                  className="w-full accent-white" />
              </label>
              <div className="grid grid-cols-2 gap-3">
                <Select label="Wake hits needed" value={form.wake_need ?? "1"}
                  disabled={!canEdit}
                  onChange={(e) => {
                    formTouched.current = true;
                    setForm({ ...form, wake_need: e.target.value });
                  }}>
                  {["1", "2", "3"].map((n) => <option key={n} value={n}>{n}</option>)}
                </Select>
                <Select label="STT language" value={form.stt_language ?? "en-IN"}
                  disabled={!canEdit}
                  onChange={(e) => {
                    formTouched.current = true;
                    setForm({ ...form, stt_language: e.target.value });
                  }}>
                  {["en-IN", "en-US", "en-PK", "ur-PK", "hi-IN"].map((l) => (
                    <option key={l} value={l}>{l}</option>
                  ))}
                </Select>
                <Select label="Mic device"
                  value={form.mic_device ?? ""}
                  disabled={!canEdit || !status.mic.available}
                  onChange={(e) => {
                    formTouched.current = true;
                    setForm({ ...form, mic_device: e.target.value });
                  }}>
                  <option value="">auto (default input)</option>
                  {status.mic.devices.map((d) => (
                    <option key={d.index} value={d.name}>
                      {d.name}{d.is_default ? " (default)" : ""}
                    </option>
                  ))}
                </Select>
                <Input label="Push-to-talk hotkey" value={form.ptt_hotkey ?? "f8"}
                  disabled={!canEdit}
                  onChange={(e) => {
                    formTouched.current = true;
                    setForm({ ...form, ptt_hotkey: e.target.value });
                  }} />
              </div>
              <div className="grid grid-cols-3 gap-2">
                <Input label="Pre-wait (s)" type="number" step={0.5}
                  value={form.endpoint_pre_s ?? "5"} disabled={!canEdit}
                  onChange={(e) => {
                    formTouched.current = true;
                    setForm({ ...form, endpoint_pre_s: e.target.value });
                  }} />
                <Input label="Fluent (s)" type="number" step={0.5}
                  value={form.endpoint_fluent_s ?? "1"} disabled={!canEdit}
                  onChange={(e) => {
                    formTouched.current = true;
                    setForm({ ...form, endpoint_fluent_s: e.target.value });
                  }} />
                <Input label="Pause (s)" type="number" step={0.5}
                  value={form.endpoint_pause_s ?? "4.5"} disabled={!canEdit}
                  onChange={(e) => {
                    formTouched.current = true;
                    setForm({ ...form, endpoint_pause_s: e.target.value });
                  }} />
              </div>
              {canEdit ? (
                <Button onClick={() => void saveConfig()} disabled={saving}>
                  {saving ? "Saving…" : "Save wake & mic"}
                </Button>
              ) : (
                <p className="text-xs text-jx-muted">
                  Settings change karne ke liye org admin/owner permission chahiye.
                </p>
              )}
            </div>

            {/* --- col 3: TTS controls (voice_settings.json) --- */}
            <div className="space-y-3">
              <div className="text-xs font-semibold uppercase tracking-wide text-jx-muted">
                Speech (TTS)
              </div>
              <Input label="Speed (−10 … +10)" type="number" step={1}
                value={ttsForm.rate} disabled={!canEdit}
                onChange={(e) => {
                  formTouched.current = true;
                  setTtsForm({ ...ttsForm, rate: e.target.value });
                }} />
              <Input label="Volume (0 … 100)" type="number" step={5}
                value={ttsForm.volume} disabled={!canEdit}
                onChange={(e) => {
                  formTouched.current = true;
                  setTtsForm({ ...ttsForm, volume: e.target.value });
                }} />
              <Input label="Windows voice name (khali = system default)"
                value={ttsForm.voice} disabled={!canEdit}
                placeholder="e.g. Microsoft Zira Desktop"
                onChange={(e) => {
                  formTouched.current = true;
                  setTtsForm({ ...ttsForm, voice: e.target.value });
                }} />
              {canEdit ? (
                <Button onClick={() => void saveTts()} disabled={saving}
                  variant="ghost">
                  {saving ? "Saving…" : "Save speech settings"}
                </Button>
              ) : null}
              <div className="rounded-lg border border-jx-line p-3 text-[11px] text-jx-muted">
                {status.apply_note}
              </div>
            </div>
          </div>
        ) : null}
      </Card>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card>
          <h3 className="mb-2 font-bold">Hotkeys (desktop par)</h3>
          <ul className="space-y-1.5 text-sm text-jx-muted">
            <li>
              <span className="font-mono text-zinc-300">Hey Jarvis</span> —
              wake word, phir command bolo
            </li>
            <li>
              <span className="font-mono text-zinc-300">Ctrl+Alt+M</span> —
              mic mute / unmute
            </li>
            <li>
              <span className="font-mono text-zinc-300">Ctrl+Alt+T</span> —
              push-to-talk (abhi bolo)
            </li>
            <li>
              <span className="font-mono text-zinc-300">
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
              <span className="text-zinc-400">local, ~0s</span> (koi AI call
              nahi)
            </li>
            <li>
              AI sawal: <span className="text-zinc-400">6–16s</span> (1 Gemini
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
                  <span className="text-sm font-semibold text-zinc-300">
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

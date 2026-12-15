"use client";

/** AI Chat — real token-by-token streaming (SSE) from /ai/chat/stream,
 * guard feedback, memory. Deltas live render hote hain; agar stream toot
 * jaye to backend khud non-streamed reply bhejta hai (done.note me flag). */
import { useEffect, useRef, useState } from "react";
import { Badge, Button, EmptyState, SectionTitle, Textarea } from "@/components/ui";
import { API_BASE, tokens } from "@/lib/api";
import {
  SPEECH_LANGS,
  speak,
  stopSpeaking,
  ttsSupported,
  useDictation,
} from "@/lib/speech";

type Msg = {
  role: "user" | "assistant";
  content: string;
  language?: string;
  guard?: { risk_blocked: boolean; findings: string[]; risk_score: number };
  offline_fallback?: boolean;
  status?: string;
  stream_note?: string; // e.g. "stream failed — reply delivered non-streamed"
};

const SUGGESTIONS = [
  "Show company overview",
  "Meri company ki tasks ki list batao",
  "کیا ہمارے پاس نئے لیڈز ہیں؟",
  "What is our outstanding invoice total?",
  "Create a task to follow up with the supplier",
];

export default function ChatPage() {
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const bottomRef = useRef<HTMLDivElement>(null);
  const [voiceLang, setVoiceLang] = useState("en-US");
  const [speakingIdx, setSpeakingIdx] = useState<number | null>(null);

  // Voice input: streams into the box while listening, sends when you stop
  // talking (or click the mic again).
  const dictation = useDictation({
    lang: voiceLang,
    onInterim: (text) => setInput(text),
    onFinal: (text) => {
      setInput("");
      void send(text);
    },
  });

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, busy]);

  async function send(text?: string) {
    const content = (text ?? input).trim();
    if (!content || busy) return;
    stopSpeaking(); // don't talk over a new question
    setError("");
    setMessages((m) => [
      ...m,
      { role: "user", content },
      { role: "assistant", content: "" }, // placeholder — live-filled below
    ]);
    setInput("");
    setBusy(true);

    // Live patch of the placeholder while deltas stream in.
    const patchLast = (patch: Partial<Msg>) =>
      setMessages((m) => {
        const copy = [...m];
        const last = copy[copy.length - 1];
        if (last && last.role === "assistant") {
          copy[copy.length - 1] = { ...last, ...patch };
        }
        return copy;
      });

    try {
      const res = await fetch(`${API_BASE}/ai/chat/stream`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(tokens.access
            ? { Authorization: `Bearer ${tokens.access}` }
            : {}),
        },
        body: JSON.stringify({
          message: content,
          conversation_id: conversationId,
        }),
      });
      if (!res.ok || !res.body) {
        let detail = `Chat failed (HTTP ${res.status})`;
        try {
          const body = (await res.json()) as { detail?: unknown };
          if (body.detail) detail = String(body.detail);
        } catch {
          /* non-JSON error body — keep the HTTP message */
        }
        throw new Error(detail);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      let reply = "";
      let meta: {
        conversation_id?: string;
        provider?: string;
        language?: string;
        note?: string | null;
      } | null = null;
      let blocked: { detail: string; findings: string[] } | null = null;

      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const frames = buf.split("\n\n");
        buf = frames.pop() ?? ""; // incomplete frame waits for more bytes
        for (const frame of frames) {
          const line = frame.split("\n").find((l) => l.startsWith("data: "));
          if (!line) continue;
          let ev: {
            type: string;
            text?: string;
            detail?: string;
            findings?: string[];
            conversation_id?: string;
            provider?: string;
            language?: string;
            note?: string | null;
          };
          try {
            ev = JSON.parse(line.slice(6)) as typeof ev;
          } catch {
            continue; // malformed frame — skip, next one may be fine
          }
          if (ev.type === "delta") {
            reply += ev.text ?? "";
            patchLast({ content: reply });
          } else if (ev.type === "blocked") {
            blocked = {
              detail: ev.detail ?? "Input blocked",
              findings: ev.findings ?? [],
            };
          } else if (ev.type === "done") {
            meta = ev;
          } else if (ev.type === "error") {
            throw new Error(ev.detail ?? "Stream error");
          }
        }
      }

      if (blocked) {
        patchLast({
          content: blocked.detail,
          guard: {
            risk_blocked: true,
            findings: blocked.findings,
            risk_score: 1,
          },
        });
      } else if (!reply && !meta) {
        throw new Error("Server se koi reply nahi mila (empty stream)");
      }

      if (meta?.conversation_id) setConversationId(meta.conversation_id);
      patchLast({
        content: reply || blocked?.detail || "",
        language: meta?.language,
        offline_fallback: meta?.provider === "offline_fallback",
        stream_note: meta?.note ?? undefined,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Chat failed");
      // hata do: empty placeholder jo kabhi fill nahi hua (honest UI)
      setMessages((m) =>
        m.length && m[m.length - 1].role === "assistant" &&
        !m[m.length - 1].content
          ? m.slice(0, -1)
          : m,
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex h-[calc(100vh-7rem)] flex-col">
      <SectionTitle
        title="AI Chat"
        subtitle="English · اردو · Roman Urdu — Jarvis understands all three"
        action={
          conversationId ? (
            <Button
              variant="ghost"
              onClick={() => {
                setMessages([]);
                setConversationId(null);
              }}
            >
              + New conversation
            </Button>
          ) : undefined
        }
      />

      <div className="jx-card flex min-h-0 flex-1 flex-col p-0">
        {/* Messages */}
        <div className="flex-1 space-y-4 overflow-y-auto p-4 sm:p-5">
          {messages.length === 0 && (
            <div className="mx-auto max-w-2xl py-6 text-center">
              <div className="mb-3 text-4xl">◈</div>
              <h2 className="text-lg font-bold text-white">
                Ask anything about your company
              </h2>
              <p className="mt-1 text-sm text-jx-muted">
                Jarvis reads live data from your workspace — tasks, CRM, finance,
                HR — and never invents numbers.
              </p>
              <div className="mt-5 flex flex-wrap justify-center gap-2">
                {SUGGESTIONS.map((s) => (
                  <button
                    key={s}
                    onClick={() => void send(s)}
                    className="rounded-full border border-jx-line px-3.5 py-1.5 text-xs text-jx-muted transition hover:border-cyan-400/60 hover:text-cyan-300"
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((m, i) => (
            <div
              key={i}
              className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}
            >
              <div
                className={`max-w-[85%] rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                  m.role === "user"
                    ? "bg-gradient-to-br from-cyan-500/25 to-indigo-500/25 text-white ring-1 ring-cyan-400/30"
                    : "bg-jx-panel-2 text-jx-text ring-1 ring-jx-line"
                }`}
              >
                <div className="whitespace-pre-wrap break-words">{m.content}</div>

                {m.role === "assistant" && (
                  <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-jx-line/60 pt-2">
                    {ttsSupported() && (
                      <button
                        type="button"
                        onClick={() => {
                          if (speakingIdx === i) {
                            stopSpeaking();
                            setSpeakingIdx(null);
                          } else {
                            speak(m.content, voiceLang);
                            setSpeakingIdx(i);
                          }
                        }}
                        className="rounded-full border border-jx-line px-2.5 py-0.5 text-[11px] text-jx-muted transition hover:border-cyan-400/60 hover:text-cyan-300"
                        aria-label={speakingIdx === i ? "Stop reading aloud" : "Read aloud"}
                      >
                        {speakingIdx === i ? "◼ Stop" : "🔊 Sunen"}
                      </button>
                    )}
                    {m.language && (
                      <Badge status="active" label={m.language.replace("_", " ")} />
                    )}
                    {m.offline_fallback && (
                      <Badge status="not_configured" label="offline mode" />
                    )}
                    {m.stream_note && (
                      <span
                        className="text-[11px] text-amber-200/90"
                        title="Native stream fail hua; backend ne reply non-streamed bheja"
                      >
                        ⚠ {m.stream_note}
                      </span>
                    )}
                    {m.guard?.risk_blocked && (
                      <Badge status="rejected" label="injection blocked" />
                    )}
                    {m.status === "blocked_approval" && (
                      <Badge status="pending" label="approval needed" />
                    )}
                  </div>
                )}

                {m.guard && m.guard.findings.length > 0 && (
                  <div className="mt-2 rounded-lg border border-amber-500/30 bg-amber-500/8 px-3 py-2 text-xs text-amber-200">
                    <strong>Security guard:</strong>{" "}
                    {m.guard.findings.join("; ")} (risk {m.guard.risk_score})
                  </div>
                )}
              </div>
            </div>
          ))}

          {busy && !messages[messages.length - 1]?.content && (
            <div className="flex justify-start">
              <div className="jx-typing rounded-2xl bg-jx-panel-2 px-4 py-3 ring-1 ring-jx-line">
                <span />
                <span />
                <span />
              </div>
            </div>
          )}
          <div ref={bottomRef} />
        </div>

        {/* Composer */}
        <div className="border-t border-jx-line p-3 sm:p-4">
          {error && (
            <div role="alert" className="mb-2 text-sm text-red-300">
              {error}
            </div>
          )}
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-1.5 text-[11px] text-jx-muted">
              Voice
              <select
                value={voiceLang}
                onChange={(e) => setVoiceLang(e.target.value)}
                disabled={dictation.listening}
                className="rounded-md border border-jx-line bg-jx-panel-2 px-2 py-1 text-[11px] text-jx-text outline-none focus:border-cyan-400/60"
              >
                {SPEECH_LANGS.map((l) => (
                  <option key={l.code} value={l.code} title={l.hint}>
                    {l.label}
                  </option>
                ))}
              </select>
            </label>
            <span className="text-[11px] text-jx-muted">
              {dictation.listening
                ? "● Sun raha hoon… dobara click = bhej do"
                : "Bolen — Jarvis sun kar khud bhej dega"}
            </span>
          </div>

          {dictation.error && (
            <div role="alert" className="mb-2 text-sm text-amber-300">
              {dictation.error}
            </div>
          )}

          <form
            onSubmit={(e) => {
              e.preventDefault();
              void send();
            }}
            className="flex items-end gap-2"
          >
            <Textarea
              rows={2}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void send();
                }
              }}
              placeholder={
                dictation.listening
                  ? "Sun raha hoon…"
                  : "Ask Jarvis… (Enter to send, Shift+Enter for newline)"
              }
              aria-label="Message"
            />
            {dictation.supported && (
              <button
                type="button"
                onClick={dictation.toggle}
                aria-label={dictation.listening ? "Stop and send" : "Speak"}
                title={dictation.listening ? "Stop & send" : "Bol kar kaam karwayen"}
                className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-full border transition ${
                  dictation.listening
                    ? "border-red-400/70 bg-red-500/20 text-red-200 animate-pulse"
                    : "border-jx-line bg-jx-panel-2 text-jx-muted hover:border-cyan-400/60 hover:text-cyan-300"
                }`}
              >
                {dictation.listening ? "◼" : "🎤"}
              </button>
            )}
            <Button type="submit" disabled={busy || !input.trim()}>
              {busy ? "…" : "Send ➤"}
            </Button>
          </form>
          <p className="mt-1.5 text-[11px] text-jx-muted">
            Sensitive actions (email, delete, payment, computer control) always
            require human approval.
          </p>
        </div>
      </div>
    </div>
  );
}

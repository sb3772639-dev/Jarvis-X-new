"use client";

/** AI Chat — talks to /ai/chat with streaming-like UX, guard feedback, memory. */
import { useEffect, useRef, useState } from "react";
import { Badge, Button, EmptyState, SectionTitle, Textarea } from "@/components/ui";
import { api } from "@/lib/api";

type Msg = {
  role: "user" | "assistant";
  content: string;
  language?: string;
  guard?: { risk_blocked: boolean; findings: string[]; risk_score: number };
  offline_fallback?: boolean;
  status?: string;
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

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, busy]);

  async function send(text?: string) {
    const content = (text ?? input).trim();
    if (!content || busy) return;
    setError("");
    setMessages((m) => [...m, { role: "user", content }]);
    setInput("");
    setBusy(true);
    try {
      const data = await api<{
        reply: string;
        conversation_id: string;
        language: string;
        offline_fallback: boolean;
        status: string;
        guard: { risk_blocked: boolean; findings: string[]; risk_score: number };
      }>("/ai/chat", {
        method: "POST",
        json: {
          message: content,
          conversation_id: conversationId,
        },
      });
      setConversationId(data.conversation_id);
      setMessages((m) => [
        ...m,
        {
          role: "assistant",
          content: data.reply,
          language: data.language,
          guard: data.guard,
          offline_fallback: data.offline_fallback,
          status: data.status,
        },
      ]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Chat failed");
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
                    {m.language && (
                      <Badge status="active" label={m.language.replace("_", " ")} />
                    )}
                    {m.offline_fallback && (
                      <Badge status="not_configured" label="offline mode" />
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

          {busy && (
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
              placeholder="Ask Jarvis… (Enter to send, Shift+Enter for newline)"
              aria-label="Message"
            />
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

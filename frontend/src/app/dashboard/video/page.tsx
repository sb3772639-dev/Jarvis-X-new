"use client";

/** Video Automation — topic → AI script + voiceover + slides → MP4 → YouTube. */
import { useCallback, useEffect, useState } from "react";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  SectionTitle,
  Select,
  Spinner,
  Textarea,
} from "@/components/ui";
import { API_BASE, api, tokens } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDateTime } from "@/lib/format";

type VideoJob = {
  id: string;
  topic: string;
  language: string;
  status: string;
  stage: string;
  progress: number;
  title: string | null;
  description: string | null;
  hashtags: string[];
  voice: string | null;
  youtube_id: string | null;
  youtube_url: string | null;
  error: string | null;
  has_video: boolean;
  created_at: string | null;
  finished_at: string | null;
};

type YtStatus = {
  configured: boolean;
  connected: boolean;
  account?: string | null;
  hint?: string;
};

const RUNNING = ["queued", "scripting", "tts", "rendering"];

const LANGS = [
  { value: "en", label: "English" },
  { value: "roman_ur", label: "Roman Urdu" },
  { value: "ur", label: "اردو (Urdu script)" },
];

export default function VideoPage() {
  const { can } = useAuth();
  const canCreate = can("video.create");
  const canUpload = can("video.upload");

  const [items, setItems] = useState<VideoJob[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [topic, setTopic] = useState("");
  const [language, setLanguage] = useState("en");
  const [busy, setBusy] = useState(false);
  const [yt, setYt] = useState<YtStatus | null>(null);
  const [preview, setPreview] = useState<{ id: string; url: string } | null>(null);
  const [uploadingId, setUploadingId] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const data = await api<VideoJob[]>("/video/jobs");
      setItems(Array.isArray(data) ? data : []);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadYt = useCallback(async () => {
    try {
      setYt(await api<YtStatus>("/video/youtube/status"));
    } catch {
      /* status is non-critical */
    }
  }, []);

  useEffect(() => {
    setTimeout(() => void load(), 0);
    setTimeout(() => void loadYt(), 0);
    // surface the OAuth callback result (backend redirects here)
    setTimeout(() => {
      const p = new URLSearchParams(window.location.search);
      if (p.get("yt") === "connected") {
        setNotice("YouTube connect ho gaya — ab video upload kar sakte hain.");
        window.history.replaceState({}, "", window.location.pathname);
      } else if (p.get("yt") === "error") {
        setError(`YouTube connect fail: ${p.get("reason") ?? "unknown error"}`);
        window.history.replaceState({}, "", window.location.pathname);
      }
    }, 0);
  }, [load, loadYt]);

  // poll while any job is still running
  const anyRunning = items.some((j) => RUNNING.includes(j.status));
  useEffect(() => {
    if (!anyRunning) return;
    const t = setInterval(() => void load(), 2500);
    return () => clearInterval(t);
  }, [anyRunning, load]);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    if (topic.trim().length < 3) {
      setError("Topic kam se kam 3 characters ka likhein.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await api<VideoJob>("/video/jobs", {
        method: "POST",
        json: { topic: topic.trim(), language },
      });
      setTopic("");
      await load();
      setNotice("Video banana shuru — niche progress dekhte rahein.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Create failed");
    } finally {
      setBusy(false);
    }
  }

  async function connectYouTube() {
    try {
      const res = await api<{ url: string }>("/video/youtube/auth");
      window.location.href = res.url;
    } catch (err) {
      setError(err instanceof Error ? err.message : "YouTube auth failed");
    }
  }

  /** fetch a protected file as a blob (bearer token can't go in <video src>) */
  async function fetchFile(job: VideoJob, kind: "video" | "srt" | "meta", download = false) {
    try {
      const res = await fetch(`${API_BASE}/video/jobs/${job.id}/file?kind=${kind}`, {
        headers: { Authorization: `Bearer ${tokens.access ?? ""}` },
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      if (download) {
        const a = document.createElement("a");
        a.href = url;
        a.download =
          kind === "video" ? "video.mp4" : kind === "srt" ? "captions.srt" : "metadata.txt";
        a.click();
        URL.revokeObjectURL(url);
      } else {
        setPreview({ id: job.id, url });
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Download failed");
    }
  }

  async function uploadToYouTube(job: VideoJob) {
    setUploadingId(job.id);
    setError("");
    try {
      const res = await api<{ youtube_url: string }>(
        `/video/jobs/${job.id}/youtube`,
        { method: "POST" },
      );
      setItems((js) =>
        js.map((j) =>
          j.id === job.id
            ? { ...j, youtube_id: "done", youtube_url: res.youtube_url }
            : j,
        ),
      );
      setNotice(`YouTube pe upload ho gaya: ${res.youtube_url}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploadingId(null);
    }
  }

  if (loading) return <Spinner label="Loading videos" />;

  return (
    <div>
      <SectionTitle
        title="Video Automation"
        subtitle="Topic do — Jarvis script, voiceover, slides aur captions khud banata hai. Phir ek click mein YouTube pe upload."
      />

      {error && (
        <div
          role="alert"
          className="mb-4 rounded-lg border border-zinc-500/40 bg-zinc-500/10 px-3 py-2 text-sm text-zinc-200"
        >
          {error}
        </div>
      )}
      {notice && (
        <div
          role="status"
          className="mb-4 flex items-start justify-between gap-3 rounded-lg border border-zinc-500/40 bg-zinc-500/10 px-3 py-2 text-sm text-zinc-100"
        >
          <span>{notice}</span>
          <button
            type="button"
            className="text-zinc-200/70 hover:text-white"
            onClick={() => setNotice("")}
            aria-label="Dismiss"
          >
            ✕
          </button>
        </div>
      )}

      {/* YouTube connection */}
      <Card className="mb-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <span className="font-semibold text-white">YouTube Upload</span>
              {yt?.configured ? (
                <Badge
                  status={yt.connected ? "active" : "disabled"}
                  label={yt.connected ? "Connected" : "Not connected"}
                />
              ) : (
                <Badge status="disabled" label="Not configured" />
              )}
            </div>
            <p className="mt-1 text-xs text-jx-muted">
              {yt?.configured
                ? yt.connected
                  ? `Account: ${yt.account ?? "YouTube channel"}`
                  : "Google consent screen par apna channel select karke allow karein."
                : "Setup: GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET .env mein daalein — poori guide docs/VIDEO_AUTOMATION.md mein hai."}
            </p>
          </div>
          {yt?.configured && !yt.connected && canUpload && (
            <Button onClick={() => void connectYouTube()}>Connect YouTube</Button>
          )}
        </div>
      </Card>

      {/* create form */}
      {canCreate && (
        <Card className="mb-5">
          <form onSubmit={create} className="space-y-3">
            <Textarea
              label="Video ka topic?"
              rows={2}
              required
              value={topic}
              onChange={(e) => setTopic(e.target.value)}
              placeholder="misal: 5 tips to save money as a student, ya Instagram business ko kaise grow karein"
            />
            <div className="flex flex-wrap items-end gap-3">
              <Select
                label="Language"
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
              >
                {LANGS.map((l) => (
                  <option key={l.value} value={l.value}>
                    {l.label}
                  </option>
                ))}
              </Select>
              <Button type="submit" disabled={busy}>
                {busy ? "Starting…" : "🎬 Video Banao"}
              </Button>
            </div>
            <p className="text-xs text-jx-muted">
              Har video: AI script → neural voiceover → 1080p slides → burned captions + SRT
              file. Pehli baar 2-4 minute lagta hai.
            </p>
          </form>
        </Card>
      )}

      {/* jobs */}
      {items.length === 0 ? (
        <EmptyState
          title="No videos yet"
          hint="Upar topic likh kar pehli video banwayein — Jarvis khud script, awaz aur captions tayyar karega."
        />
      ) : (
        <div className="space-y-3">
          {items.map((j) => (
            <Card key={j.id}>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-white">
                      {j.title || j.topic}
                    </span>
                    <Badge
                      status={
                        j.status === "ready"
                          ? "active"
                          : j.status === "failed"
                            ? "error"
                            : "pending"
                      }
                      label={j.status}
                    />
                    <span className="text-xs text-jx-muted">
                      {LANGS.find((l) => l.value === j.language)?.label ?? j.language}
                    </span>
                  </div>
                  {j.title && <p className="mt-1 text-sm text-jx-muted">{j.topic}</p>}
                  <div className="mt-1.5 text-xs text-jx-muted">
                    {fmtDateTime(j.created_at)}
                    {j.voice ? ` · voice: ${j.voice}` : ""}
                    {j.hashtags.length ? ` · ${j.hashtags.slice(0, 4).map((h) => `#${h}`).join(" ")}` : ""}
                  </div>
                </div>

                <div className="flex flex-wrap gap-2">
                  {j.status === "ready" && j.has_video && (
                    <>
                      <Button variant="ghost" onClick={() => void fetchFile(j, "video")}>
                        ▶ Preview
                      </Button>
                      <Button variant="ghost" onClick={() => void fetchFile(j, "video", true)}>
                        Download MP4
                      </Button>
                      <Button variant="ghost" onClick={() => void fetchFile(j, "srt", true)}>
                        SRT
                      </Button>
                      <Button variant="ghost" onClick={() => void fetchFile(j, "meta", true)}>
                        Title/Desc
                      </Button>
                      {canUpload &&
                        (j.youtube_url ? (
                          <a
                            href={j.youtube_url}
                            target="_blank"
                            rel="noreferrer"
                            className="rounded-lg border border-zinc-500/40 px-3 py-1.5 text-sm text-zinc-300 hover:bg-zinc-500/10"
                          >
                            Watch on YouTube ↗
                          </a>
                        ) : (
                          <Button
                            variant="primary"
                            disabled={uploadingId === j.id}
                            onClick={() => void uploadToYouTube(j)}
                          >
                            {uploadingId === j.id ? "Uploading…" : "↑ YouTube"}
                          </Button>
                        ))}
                    </>
                  )}
                </div>
              </div>

              {RUNNING.includes(j.status) && (
                <div className="mt-3">
                  <div className="mb-1 flex justify-between text-xs text-jx-muted">
                    <span>{j.stage}</span>
                    <span>{j.progress}%</span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-white/10">
                    <div
                      className="h-full rounded-full bg-zinc-400 transition-all"
                      style={{ width: `${Math.max(4, j.progress)}%` }}
                    />
                  </div>
                </div>
              )}

              {j.status === "failed" && j.error && (
                <p className="mt-3 rounded-lg bg-zinc-500/10 px-3 py-2 text-xs text-zinc-200">
                  {j.error}
                </p>
              )}

              {preview?.id === j.id && (
                <div className="mt-3">
                  <video controls className="w-full rounded-lg" src={preview.url} />
                  <button
                    type="button"
                    className="mt-1 text-xs text-jx-muted hover:text-white"
                    onClick={() => {
                      URL.revokeObjectURL(preview.url);
                      setPreview(null);
                    }}
                  >
                    ✕ Close preview
                  </button>
                </div>
              )}
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

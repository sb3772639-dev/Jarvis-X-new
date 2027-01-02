"use client";

/** YouTube — dedicated channel page: OAuth connection + upload queue.
 *  Sirf asli API data (`/video/youtube/status`, `/video/jobs`); OAuth
 *  callback backend se yahin redirect hota hai (?yt=connected|error). */
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorNote,
  SectionTitle,
  Spinner,
  SuccessNote,
} from "@/components/ui";
import { api } from "@/lib/api";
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
  youtube_id: string | null;
  youtube_url: string | null;
  error: string | null;
  has_video: boolean;
  created_at: string | null;
};

type YtStatus = {
  configured: boolean;
  connected: boolean;
  account?: string | null;
  hint?: string;
};

const RUNNING = ["queued", "scripting", "tts", "rendering"];

export default function YouTubePage() {
  const { can } = useAuth();
  const canUpload = can("video.upload");
  const canManage = can("video.create");

  const [items, setItems] = useState<VideoJob[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [yt, setYt] = useState<YtStatus | null>(null);
  const [uploadingId, setUploadingId] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const data = await api<VideoJob[]>("/video/jobs");
      setItems(Array.isArray(data) ? data : []);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load videos");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadYt = useCallback(async () => {
    try {
      setYt(await api<YtStatus>("/video/youtube/status"));
    } catch {
      /* status is non-critical — card stays honest with a load note */
    }
  }, []);

  useEffect(() => {
    setTimeout(() => void load(), 0);
    setTimeout(() => void loadYt(), 0);
    // OAuth callback result (backend redirects here)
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

  async function connectYouTube() {
    try {
      const res = await api<{ url: string }>("/video/youtube/auth");
      window.location.href = res.url;
    } catch (err) {
      setError(err instanceof Error ? err.message : "YouTube auth failed");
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

  if (loading) return <Spinner label="Loading YouTube data" />;

  const ready = items.filter((j) => j.status === "ready" && j.has_video);
  const uploaded = items.filter((j) => !!j.youtube_url);

  return (
    <div className="space-y-6">
      <SectionTitle
        title="▶ YouTube"
        subtitle="Channel connect, ready videos upload aur har upload ka status — ek jagah. Nayi video banane ke liye Video Automation page."
        action={
          canManage ? (
            <Link href="/dashboard/video" className="jx-btn">
              + New video
            </Link>
          ) : undefined
        }
      />

      {error ? <ErrorNote message={error} /> : null}
      {notice ? <SuccessNote message={notice} /> : null}

      {/* ---------------- channel connection ---------------- */}
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <span className="font-semibold text-white">Channel</span>
            {yt ? (
              <div className="mt-1 flex flex-wrap items-center gap-2 text-sm text-jx-muted">
                <Badge
                  status={yt.connected ? "active" : yt.configured ? "pending" : "disabled"}
                  label={
                    yt.connected
                      ? "Connected"
                      : yt.configured
                        ? "OAuth keys set — connect karein"
                        : "Not configured"
                  }
                />
                {yt.connected && yt.account ? (
                  <span className="text-zinc-300">{yt.account}</span>
                ) : null}
              </div>
            ) : (
              <div className="mt-1 text-sm text-jx-muted">
                Status load nahi hua — upar error dekhein.
              </div>
            )}
            {yt?.hint ? (
              <p className="mt-1 max-w-xl text-xs text-jx-muted">{yt.hint}</p>
            ) : null}
          </div>
          {canManage && yt && !yt.connected ? (
            <Button onClick={() => void connectYouTube()}>Connect YouTube</Button>
          ) : null}
        </div>
      </Card>

      {/* ---------------- upload queue ---------------- */}
      <Card>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-bold">
            Videos ({items.length}) — ready {ready.length} · uploaded{" "}
            {uploaded.length}
          </h3>
          <span className="text-xs text-jx-muted">
            Upload tabhi hota hai jab Google OAuth connected ho — warna honest
            error, koi fake upload nahi.
          </span>
        </div>

        {items.length === 0 ? (
          <EmptyState
            title="Koi video nahi"
            hint="Video Automation page se topic do — Jarvis script, voiceover aur MP4 khud banata hai, phir yahan upload."
          />
        ) : (
          <div className="space-y-2">
            {items.map((j) => (
              <div
                key={j.id}
                className="rounded-lg border border-white/10 p-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0">
                    <span className="text-sm font-semibold text-zinc-200">
                      {j.title || j.topic}
                    </span>
                    <span className="ml-2 text-xs text-jx-muted">
                      {fmtDateTime(j.created_at)}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge
                      status={
                        j.status === "ready"
                          ? "active"
                          : RUNNING.includes(j.status)
                            ? "pending"
                            : j.status === "failed"
                              ? "error"
                              : "disabled"
                      }
                      label={j.status}
                    />
                    {j.status === "ready" && !RUNNING.includes(j.status) ? (
                      <span className="text-xs text-jx-muted">{j.stage}</span>
                    ) : null}
                    {j.youtube_url ? (
                      <a
                        href={j.youtube_url}
                        target="_blank"
                        rel="noreferrer"
                        className="jx-btn !py-1 !text-xs"
                      >
                        Watch ↗
                      </a>
                    ) : canUpload && j.status === "ready" && j.has_video ? (
                      <Button
                        onClick={() => void uploadToYouTube(j)}
                        disabled={uploadingId === j.id}
                        variant="ghost"
                      >
                        {uploadingId === j.id ? "Uploading…" : "↑ Upload"}
                      </Button>
                    ) : null}
                  </div>
                </div>
                {j.error ? (
                  <p className="mt-1 text-xs text-red-300">{j.error}</p>
                ) : null}
                {!j.youtube_url && j.status === "ready" && !j.has_video ? (
                  <p className="mt-1 text-xs text-jx-muted">
                    MP4 abhi ready nahi — thodi der me dobara check karein.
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

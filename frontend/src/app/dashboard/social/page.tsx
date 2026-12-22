"use client";

/** Social Media — AI caption + trending hashtags → approval → publish. */
import { useCallback, useEffect, useState } from "react";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  Input,
  SectionTitle,
  Select,
  Spinner,
  Textarea,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDateTime } from "@/lib/format";

type PlatformStatus = {
  label: string;
  configured: boolean;
  hint: string;
};

type SocialPost = {
  id: string;
  topic: string;
  language: string;
  platforms: string[];
  caption: string;
  hashtags: string[];
  image_url: string | null;
  status: string;
  approval_id: string | null;
  approval_status: string | null;
  results: Record<string, { status: string; detail?: string; url?: string }>;
  error: string | null;
  publish_at: string | null;
  created_at: string | null;
  published_at: string | null;
};

type MetricsMap = Record<
  string,
  {
    status: string;
    detail?: string;
    likes?: number;
    comments?: number;
    retweets?: number;
    replies?: number;
    impressions?: number;
    fetched_at?: string;
  }
>;

type AnalyticsSummary = {
  published_posts: number;
  posts_with_metrics: number;
  totals: Record<string, Record<string, number>>;
};

const PLATFORM_NAMES: Record<string, string> = {
  facebook: "Facebook",
  instagram: "Instagram",
  x: "X (Twitter)",
  linkedin: "LinkedIn",
};

const LANGS = [
  { value: "en", label: "English" },
  { value: "roman_ur", label: "Roman Urdu" },
];

export default function SocialPage() {
  const { can } = useAuth();
  const canCreate = can("social.create");
  const canPublish = can("social.publish");
  const canDecide = can("approval.decide");

  const [items, setItems] = useState<SocialPost[]>([]);
  const [platforms, setPlatforms] = useState<Record<string, PlatformStatus>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [topic, setTopic] = useState("");
  const [caption, setCaption] = useState("");
  const [imageUrl, setImageUrl] = useState("");
  const [language, setLanguage] = useState("roman_ur");
  const [chosen, setChosen] = useState<string[]>(["facebook"]);
  const [publishAt, setPublishAt] = useState(""); // datetime-local, empty = abhi
  const [busy, setBusy] = useState(false);
  const [actingId, setActingId] = useState<string | null>(null);

  // analytics
  const [summary, setSummary] = useState<AnalyticsSummary | null>(null);
  const [metrics, setMetrics] = useState<Record<string, MetricsMap>>({});

  const load = useCallback(async () => {
    try {
      const data = await api<SocialPost[]>("/social/posts");
      setItems(Array.isArray(data) ? data : []);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadPlatforms = useCallback(async () => {
    try {
      setPlatforms(await api<Record<string, PlatformStatus>>("/social/platforms"));
    } catch {
      /* status is non-critical */
    }
  }, []);

  const loadSummary = useCallback(async () => {
    try {
      setSummary(await api<AnalyticsSummary>("/social/analytics"));
    } catch {
      /* summary is non-critical */
    }
  }, []);

  useEffect(() => {
    setTimeout(() => void load(), 0);
    setTimeout(() => void loadPlatforms(), 0);
    setTimeout(() => void loadSummary(), 0);
  }, [load, loadPlatforms, loadSummary]);

  function togglePlatform(p: string) {
    setChosen((cs) => (cs.includes(p) ? cs.filter((x) => x !== p) : [...cs, p]));
  }

  async function create(e: React.FormEvent) {
    e.preventDefault();
    if (topic.trim().length < 3) {
      setError("Topic kam se kam 3 characters ka likhein.");
      return;
    }
    if (chosen.length === 0) {
      setError("Kam se kam ek platform chunein.");
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api<SocialPost>("/social/posts", {
        method: "POST",
        json: {
          topic: topic.trim(),
          platforms: chosen,
          language,
          caption: caption.trim() || null,
          image_url: imageUrl.trim() || null,
          publish_at: publishAt
            ? new Date(publishAt).toISOString()
            : null,
        },
      });
      setTopic("");
      setCaption("");
      setImageUrl("");
      setPublishAt("");
      await load();
      setNotice(
        publishAt
          ? "Draft ban gaya + schedule set — approval ke baad us waqt khud publish hoga."
          : "Post draft ban gaya (caption + hashtags) — approval ke baad publish hoga.",
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Create failed");
    } finally {
      setBusy(false);
    }
  }

  async function regenerate(post: SocialPost) {
    setActingId(post.id);
    setError("");
    try {
      await api<SocialPost>(`/social/posts/${post.id}/regenerate`, {
        method: "POST",
      });
      await load();
      setNotice("Naya caption + hashtags ban gaya (approval payload bhi update).");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Regenerate failed");
    } finally {
      setActingId(null);
    }
  }

  async function approve(post: SocialPost) {
    if (!post.approval_id) return;
    setActingId(post.id);
    setError("");
    try {
      const res = await api<{ status: string; executed?: string | null }>(
        `/agents/approvals/${post.approval_id}/decide`,
        { method: "POST", json: { decision: "approved" } },
      );
      await load();
      const ex = res.executed || "";
      if (ex.includes("social_published")) {
        setNotice("Approved + publish ho gaya!");
      } else if (ex.includes("social_scheduled")) {
        setNotice(
          "Approved — ab post apne schedule ka intezaar kar rahi hai; time aane par khud publish hogi.",
        );
      } else if (ex.includes("social_not_configured")) {
        setNotice(
          "Approved, par platform credentials nahi milne — .env me setup karein (upar hint dekhein).",
        );
      } else if (ex.includes("social_failed")) {
        setError("Approved par publish fail hua — details post card me hain.");
      } else {
        setNotice("Approved.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Approve failed");
    } finally {
      setActingId(null);
    }
  }

  async function publish(post: SocialPost) {
    setActingId(post.id);
    setError("");
    try {
      await api<SocialPost>(`/social/posts/${post.id}/publish`, {
        method: "POST",
      });
      await load();
      setNotice("Publish command chala — result card me dekhein.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Publish failed");
    } finally {
      setActingId(null);
    }
  }

  async function fetchMetrics(post: SocialPost) {
    setActingId(post.id);
    setError("");
    try {
      const res = await api<{ metrics: MetricsMap }>(
        `/social/posts/${post.id}/analytics`,
        { method: "POST" },
      );
      setMetrics((m) => ({ ...m, [post.id]: res.metrics }));
      void loadSummary();
      const entries = Object.entries(res.metrics);
      if (entries.length === 0) {
        setNotice("Is post ki kisi platform par asli metrics nahi mili.");
      } else {
        setNotice("Platform APIs se live metrics aa gaye.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Metrics failed");
    } finally {
      setActingId(null);
    }
  }

  if (loading) return <Spinner label="Loading posts" />;

  const missing = Object.entries(platforms).filter(([, v]) => !v.configured);

  return (
    <div>
      <SectionTitle
        title="Social Media Posts"
        subtitle="Topic do — Jarvis caption + trending hashtags likhta hai, approval ke baad Facebook / Instagram / X / LinkedIn par publish hota hai. Bina approval ke kuch nahi jata."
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

      {/* platform connection status — honest configured / not_configured */}
      <Card className="mb-5">
        <div className="mb-2 font-semibold text-white">Platforms</div>
        <div className="flex flex-wrap gap-3">
          {Object.entries(platforms).map(([key, v]) => (
            <div
              key={key}
              className="rounded-lg border border-white/10 bg-white/5 px-3 py-2"
            >
              <div className="flex items-center gap-2">
                <span className="text-sm text-white">{v.label}</span>
                <Badge
                  status={v.configured ? "active" : "disabled"}
                  label={v.configured ? "Ready" : "Not configured"}
                />
              </div>
              {!v.configured && (
                <p className="mt-1 max-w-md text-xs text-jx-muted">{v.hint}</p>
              )}
            </div>
          ))}
        </div>
        {missing.length > 0 && (
          <p className="mt-3 text-xs text-zinc-200/80">
            ⚠ Credentials set hone tak post &quot;not_configured&quot rahega —
            hum kabhi fake &quot;published&quot; nahi dikhate. Approve karne par
            bhi asli jawab yehi aayega.
          </p>
        )}
      </Card>

      {/* analytics summary — stored metrics only, honest totals */}
      {summary && summary.published_posts > 0 && (
        <Card className="mb-5">
          <div className="mb-2 font-semibold text-white">Analytics</div>
          <div className="flex flex-wrap gap-3 text-sm text-jx-muted">
            <span>Published posts: {summary.published_posts}</span>
            <span>Jinke paas metrics: {summary.posts_with_metrics}</span>
          </div>
          {Object.keys(summary.totals).length > 0 ? (
            <div className="mt-3 flex flex-wrap gap-3">
              {Object.entries(summary.totals).map(([p, t]) => (
                <div
                  key={p}
                  className="rounded-lg border border-white/10 bg-white/5 px-3 py-2 text-xs"
                >
                  <div className="mb-1 font-semibold text-white">
                    {PLATFORM_NAMES[p] ?? p}
                  </div>
                  <div className="text-jx-muted">
                    {t.posts} post · {t.likes} likes · {t.comments} comments
                    {t.retweets ? ` · ${t.retweets} retweets` : ""}
                    {t.impressions ? ` · ${t.impressions} impressions` : ""}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <p className="mt-2 text-xs text-jx-muted">
              Abhi tak kisi post ki metrics fetch nahi hui — published post par
              &quot;Metrics&quot; button dabayein (platform APIs se asli numbers
              aate hain, kuch bhi estimate nahi hota).
            </p>
          )}
        </Card>
      )}

      {/* create form */}
      {canCreate && (
        <Card className="mb-5">
          <form onSubmit={create} className="space-y-3">
            <Textarea
              label="Post kis baare mein?"
              rows={2}
              required
              value={topic}
              onChange={(e) => setTopic(e.target.value)}
              placeholder="misal: hamari nayi service launch ho rahi hai Karachi me"
            />
            <div>
              <div className="mb-1 text-sm text-jx-muted">Platforms</div>
              <div className="flex flex-wrap gap-4">
                {Object.keys(PLATFORM_NAMES).map((p) => (
                  <label key={p} className="flex items-center gap-2 text-sm text-white">
                    <input
                      type="checkbox"
                      checked={chosen.includes(p)}
                      onChange={() => togglePlatform(p)}
                      className="accent-zinc-500"
                    />
                    {PLATFORM_NAMES[p]}
                  </label>
                ))}
              </div>
            </div>
            <Textarea
              label="Caption (khali chhorein to AI khud likhega)"
              rows={2}
              value={caption}
              onChange={(e) => setCaption(e.target.value)}
              placeholder="optional — apna caption likhein ya AI par chhorein"
            />
            <Input
              label="Image URL (Instagram ke liye zaroori)"
              value={imageUrl}
              onChange={(e) => setImageUrl(e.target.value)}
              placeholder="https://... (public image link)"
            />
            <Input
              label="Schedule (khali = approval ke baad foran publish)"
              type="datetime-local"
              value={publishAt}
              onChange={(e) => setPublishAt(e.target.value)}
            />
            {publishAt && (
              <p className="text-xs text-jx-muted">
                Post approval ke baad is waqt khud publish hogi — scheduler har
                minute check karta hai.
              </p>
            )}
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
                {busy ? "AI caption likh raha hai…" : "Draft banao (AI + approval)"}
              </Button>
            </div>
            {busy && (
              <p className="text-xs text-jx-muted">
                Local AI caption + hashtags bana raha hai — 10-40 second lag sakte
                hain (CPU par chalta hai).
              </p>
            )}
          </form>
        </Card>
      )}

      {/* posts list */}
      {items.length === 0 ? (
        <EmptyState
          title="Koi post nahi"
          hint="Upar form se pehla post draft banayein."
        />
      ) : (
        <div className="space-y-4">
          {items.map((post) => {
            const pending = post.approval_status === "pending";
            const approved = post.approval_status === "approved";
            return (
              <Card key={post.id}>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-white">{post.topic}</span>
                      <Badge status={post.status} />
                      {post.approval_status && (
                        <Badge
                          status={
                            post.approval_status === "approved"
                              ? "active"
                              : post.approval_status === "rejected"
                                ? "disabled"
                                : "pending"
                          }
                          label={`approval: ${post.approval_status}`}
                        />
                      )}
                      <span className="text-xs text-jx-muted">
                        {post.platforms.map((p) => PLATFORM_NAMES[p] ?? p).join(", ")}
                      </span>
                    </div>

                    <p className="mt-2 whitespace-pre-wrap text-sm text-white/90">
                      {post.caption}
                    </p>
                    {post.hashtags.length > 0 && (
                      <p className="mt-1 text-sm text-zinc-300">
                        {post.hashtags.map((h) => `#${h}`).join(" ")}
                      </p>
                    )}

                    {/* per-platform honest results */}
                    {Object.keys(post.results).length > 0 && (
                      <div className="mt-2 space-y-1">
                        {Object.entries(post.results).map(([p, r]) => (
                          <div key={p} className="flex flex-wrap items-center gap-2 text-xs">
                            <span className="text-jx-muted">
                              {PLATFORM_NAMES[p] ?? p}:
                            </span>
                            <Badge status={r.status} />
                            {r.url && (
                              <a
                                href={r.url}
                                target="_blank"
                                rel="noreferrer"
                                className="text-zinc-300 underline"
                              >
                                open
                              </a>
                            )}
                            {r.detail && (
                              <span className="text-jx-muted">{r.detail}</span>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                    {post.error && (
                      <p className="mt-2 text-xs text-zinc-200/90">{post.error}</p>
                    )}
                    <p className="mt-2 text-xs text-jx-muted">
                      created {fmtDateTime(post.created_at)}
                      {post.published_at && ` · published ${fmtDateTime(post.published_at)}`}
                      {post.publish_at &&
                        post.status !== "published" &&
                        ` · scheduled ${fmtDateTime(post.publish_at)}`}
                    </p>

                    {/* fetched metrics — only real platform numbers */}
                    {metrics[post.id] && (
                      <div className="mt-2 space-y-1">
                        {Object.entries(metrics[post.id]).map(([p, m]) => (
                          <div key={p} className="flex flex-wrap items-center gap-2 text-xs">
                            <span className="text-jx-muted">
                              {PLATFORM_NAMES[p] ?? p}:
                            </span>
                            <Badge status={m.status} />
                            {m.status === "ok" ? (
                              <span className="text-white/90">
                                {m.likes ?? 0} likes · {m.comments ?? 0} comments
                                {typeof m.retweets === "number" &&
                                  ` · ${m.retweets} retweets`}
                                {typeof m.replies === "number" &&
                                  ` · ${m.replies} replies`}
                                {typeof m.impressions === "number" &&
                                  ` · ${m.impressions} impressions`}
                              </span>
                            ) : (
                              <span className="text-jx-muted">{m.detail}</span>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="flex flex-shrink-0 flex-col gap-2">
                    {canCreate && post.status !== "published" && (
                      <Button
                        variant="ghost"
                        disabled={actingId === post.id}
                        onClick={() => void regenerate(post)}
                      >
                        Naya caption
                      </Button>
                    )}
                    {pending && canDecide && (
                      <Button
                        disabled={actingId === post.id}
                        onClick={() => void approve(post)}
                      >
                        Approve &amp; Publish
                      </Button>
                    )}
                    {approved && post.status !== "published" && canPublish && (
                      <Button
                        variant="ghost"
                        disabled={actingId === post.id}
                        onClick={() => void publish(post)}
                      >
                        Publish / Retry
                      </Button>
                    )}
                    {post.status === "published" && canCreate && (
                      <Button
                        variant="ghost"
                        disabled={actingId === post.id}
                        onClick={() => void fetchMetrics(post)}
                      >
                        Metrics
                      </Button>
                    )}
                  </div>
                </div>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}

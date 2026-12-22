"use client";

/** LinkedIn & Jobs — real job tracker (spec Part 10).
 *
 * Honest: LinkedIn ki koi free official job-search API nahi, isliye
 * auto-search/auto-apply BLOCKED hai. Jo asli hai: job save karo (paste
 * ya URL), AI se CV match score karwao (0-100 + notes), status track
 * karo. Koi fake listing ya fake application confirmation kabhi nahi. */
import { useCallback, useEffect, useState } from "react";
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
  Textarea,
} from "@/components/ui";
import { ApiError, api } from "@/lib/api";

type Job = {
  id: string;
  title: string;
  company: string;
  url: string;
  location: string;
  source: string;
  status: string;
  match_score: number | null;
  match_notes: string;
  notes: string;
  created_at: string | null;
  updated_at: string | null;
};

type JobList = {
  items: Job[];
  statuses: string[];
  auto_search: boolean;
  auto_apply: boolean;
};

const DEFAULT_PROFILE =
  "Full Stack Development, React.js, Next.js, backend development, " +
  "APIs, AI development, AI agents, automation, e-commerce development " +
  "(Shopify), custom web applications.";

const STATUS_LABEL: Record<string, string> = {
  saved: "Saved",
  matched: "Matched",
  applied: "Applied",
  interview: "Interview",
  offered: "Offered",
  rejected: "Rejected",
  withdrawn: "Withdrawn",
};

function errText(e: unknown): string {
  if (e instanceof ApiError) return e.detail || `Failed (${e.status})`;
  return e instanceof Error ? e.message : "Something went wrong";
}

export default function JobsPage() {
  const [data, setData] = useState<JobList | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  const [title, setTitle] = useState("");
  const [company, setCompany] = useState("");
  const [url, setUrl] = useState("");
  const [location, setLocation] = useState("");
  const [notes, setNotes] = useState("");

  // AI score dialog state
  const [scoreJob, setScoreJob] = useState<Job | null>(null);
  const [jobText, setJobText] = useState("");
  const [profile, setProfile] = useState(DEFAULT_PROFILE);

  const load = useCallback(async () => {
    try {
      setData(await api<JobList>("/jobs"));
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

  async function addJob() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api("/jobs", {
        method: "POST",
        json: {
          title: title.trim(),
          company: company.trim(),
          url: url.trim(),
          location: location.trim(),
          notes: notes.trim(),
          source: url.trim() ? "url" : "manual",
        },
      });
      setNotice(`"${title.trim()}" tracker me save ho gaya.`);
      setTitle("");
      setCompany("");
      setUrl("");
      setLocation("");
      setNotes("");
      await load();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  async function setStatus(id: string, status: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api(`/jobs/${id}`, { method: "PATCH", json: { status } });
      await load();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  async function remove(id: string, t: string) {
    if (!window.confirm(`"${t}" tracker se hata dein?`)) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api(`/jobs/${id}`, { method: "DELETE" });
      setNotice("Job delete ho gayi.");
      await load();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  async function runScore() {
    if (!scoreJob) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const res = await api<{
        match_score: number;
        match_notes: string;
        provider: string;
      }>(`/jobs/${scoreJob.id}/score`, {
        method: "POST",
        json: { job_text: jobText, profile_text: profile },
      });
      setNotice(
        `AI score: ${res.match_score}/100 (provider: ${res.provider}) — ` +
          res.match_notes,
      );
      setScoreJob(null);
      setJobText("");
      await load();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <Spinner label="Job tracker load ho raha hai" />;

  const items = data?.items ?? [];
  const statuses = data?.statuses ?? [];

  return (
    <div className="space-y-6">
      <SectionTitle
        title="💼 LinkedIn & Jobs"
        subtitle="Apni jobs track karo — paste karo, AI se CV match score karwao, status lagao. (Spec Part 10)"
      />

      <div className="rounded-lg border border-zinc-500/40 bg-zinc-500/10 p-4 text-sm text-zinc-200">
        <b>⚠ BLOCKED (honest):</b> LinkedIn ki koi free official job-search
        API nahi hai, aur platform ToS ke khilaf auto-search/auto-apply
        automation nahi ki jayegi. Isliye:{" "}
        <b>auto-search {data?.auto_search ? "on" : "off"}</b>,{" "}
        <b>auto-apply {data?.auto_apply ? "on" : "off"}</b>. Jo asli kaam
        karta hai: job posting paste karo → save → <b>AI CV-match score</b>{" "}
        (0-100 + honest notes) → status tracking (saved → matched → applied →
        interview). Apply khud ya JARVIS ke draft se karo — bina aapki approval
        ke kuch bhi submit nahi hota.
      </div>

      {error ? <ErrorNote message={error} /> : null}
      {notice ? <SuccessNote message={notice} /> : null}

      <Card>
        <h3 className="mb-3 font-bold">Nayi job save karo</h3>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Input
            label="Title *"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Full Stack Developer"
          />
          <Input
            label="Company"
            value={company}
            onChange={(e) => setCompany(e.target.value)}
            placeholder="Acme Corp"
          />
          <Input
            label="URL"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://…"
          />
          <Input
            label="Location"
            value={location}
            onChange={(e) => setLocation(e.target.value)}
            placeholder="Remote"
          />
          <div className="sm:col-span-2 lg:col-span-3">
            <Textarea
              label="Notes / pasted posting"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Posting ka text paste karo — score ke liye bhi yahi use hoga"
              rows={3}
            />
          </div>
          <div className="flex items-end">
            <Button
              disabled={busy || !title.trim()}
              onClick={() => void addJob()}
            >
              Save job
            </Button>
          </div>
        </div>
      </Card>

      <Card>
        <h3 className="mb-3 font-bold">Tracked jobs ({items.length})</h3>
        {items.length === 0 ? (
          <EmptyState
            title="Tracker khaali hai"
            hint="Upar se pehli job save karo — phir AI score aur status laga sakte ho."
          />
        ) : (
          <div className="space-y-2">
            {items.map((j) => (
              <div
                key={j.id}
                className="rounded-lg border border-white/10 p-3"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-zinc-300">
                        {j.title}
                      </span>
                      {j.company ? (
                        <span className="text-sm text-jx-muted">
                          · {j.company}
                        </span>
                      ) : null}
                      <Badge status="info" label={j.source} />
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-jx-muted">
                      {j.location ? <span>{j.location}</span> : null}
                      {j.url ? (
                        <a
                          href={j.url}
                          target="_blank"
                          rel="noreferrer"
                          className="text-zinc-400 underline"
                        >
                          posting ↗
                        </a>
                      ) : null}
                      <span>
                        updated:{" "}
                        {j.updated_at
                          ? new Date(j.updated_at).toLocaleString()
                          : "—"}
                      </span>
                    </div>
                    {j.match_score !== null ? (
                      <div className="mt-2 rounded bg-white/5 p-2 text-xs">
                        <span className="font-bold text-zinc-400">
                          AI match {j.match_score}/100
                        </span>
                        <span className="text-jx-muted"> — {j.match_notes}</span>
                      </div>
                    ) : (
                      <div className="mt-2 text-[11px] text-jx-muted">
                        AI score: abhi nahi (null — koi bana hua score nahi)
                      </div>
                    )}
                    {j.notes ? (
                      <p className="mt-1 whitespace-pre-wrap text-xs text-jx-muted">
                        {j.notes}
                      </p>
                    ) : null}
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Select
                      value={j.status}
                      onChange={(e) => void setStatus(j.id, e.target.value)}
                      disabled={busy}
                    >
                      {statuses.map((s) => (
                        <option key={s} value={s}>
                          {STATUS_LABEL[s] || s}
                        </option>
                      ))}
                    </Select>
                    <Button
                      variant="ghost"
                      disabled={busy}
                      onClick={() => {
                        setScoreJob(j);
                        setJobText(
                          j.notes ||
                            `${j.title}${j.company ? ` at ${j.company}` : ""}`,
                        );
                      }}
                    >
                      AI score
                    </Button>
                    <Button
                      variant="ghost"
                      disabled={busy}
                      onClick={() => void remove(j.id, j.title)}
                    >
                      Delete
                    </Button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>

      {scoreJob ? (
        <Card>
          <h3 className="mb-3 font-bold">
            AI CV-match: {scoreJob.title}
            {scoreJob.company ? ` @ ${scoreJob.company}` : ""}
          </h3>
          <div className="space-y-3">
            <Textarea
              label="Job posting text (poori detail — score isi se banega)"
              value={jobText}
              onChange={(e) => setJobText(e.target.value)}
              rows={6}
            />
            <Textarea
              label="Meri asli profile / skills (edit kar sakte ho — kuch bhi invent nahi hota)"
              value={profile}
              onChange={(e) => setProfile(e.target.value)}
              rows={4}
            />
            <div className="flex gap-2">
              <Button
                disabled={busy || jobText.trim().length < 20 || profile.trim().length < 10}
                onClick={() => void runScore()}
              >
                {busy ? "Scoring…" : "Score karo (real AI call)"}
              </Button>
              <Button variant="ghost" onClick={() => setScoreJob(null)}>
                Cancel
              </Button>
            </div>
            <p className="text-xs text-jx-muted">
              Score 0-100 AI ka asli judgment hai (Gemini → Ollama → offline
              chain). Agar AI jawab na de to honest error aayega — koi bana
              hua score save nahi hoga.
            </p>
          </div>
        </Card>
      ) : null}
    </div>
  );
}

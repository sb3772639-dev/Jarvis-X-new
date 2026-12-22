"use client";

/** Client Finder + Outreach — leads dhundho → import → AI proposal → approval → send + followup. */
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

type FinderStatus = {
  places: { configured: boolean; hint: string };
  hunter: { configured: boolean; hint: string };
  whatsapp: { configured: boolean; hint: string; status: string };
};

type Candidate = {
  name: string;
  company?: string;
  email?: string;
  phone?: string;
  title?: string;
  website?: string;
  address?: string;
  source?: string;
};

type FindResult = {
  status: string; // ok | empty | not_configured
  results: Candidate[];
  notes: string[];
};

type Lead = {
  id: string;
  name: string;
  company: string | null;
  email: string | null;
  phone: string | null;
  source: string | null;
  status: string;
};

type Draft = {
  lead_id: string;
  to: string | null;
  subject: string;
  body: string;
  generated_by: string;
};

export default function OutreachPage() {
  const { can } = useAuth();
  const canManage = can("crm.lead.manage");
  const canView = can("crm.view");

  const [status, setStatus] = useState<FinderStatus | null>(null);
  const [leads, setLeads] = useState<Lead[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // finder form
  const [query, setQuery] = useState("");
  const [location, setLocation] = useState("");
  const [finding, setFinding] = useState(false);
  const [found, setFound] = useState<FindResult | null>(null);
  const [picked, setPicked] = useState<number[]>([]);
  const [importing, setImporting] = useState(false);

  // outreach form
  const [leadId, setLeadId] = useState("");
  const [offer, setOffer] = useState("");
  const [language, setLanguage] = useState("roman_ur");
  const [drafting, setDrafting] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [sending, setSending] = useState(false);
  const [followupDays, setFollowupDays] = useState("2");

  const load = useCallback(async () => {
    try {
      const [st, ld] = await Promise.all([
        api<FinderStatus>("/outreach/status"),
        api<{ items: Lead[] }>("/crm/leads"),
      ]);
      setStatus(st);
      setLeads(Array.isArray(ld?.items) ? ld.items : []);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setTimeout(() => void load(), 0);
  }, [load]);

  async function find(e: React.FormEvent) {
    e.preventDefault();
    if (query.trim().length < 2) {
      setError("Query likhein (misal: software house, ya example.com).");
      return;
    }
    setFinding(true);
    setError("");
    setNotice("");
    setPicked([]);
    try {
      const res = await api<FindResult>("/outreach/find", {
        method: "POST",
        json: { query: query.trim(), location: location.trim(), limit: 5 },
      });
      setFound(res);
      if (res.status === "not_configured") {
        setNotice("API keys set nahi hain — upar hint me likha hai kya karna hai.");
      } else if (res.status === "empty") {
        setNotice("Koi naya result nahi mila — query badal kar dekhein.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Search failed");
    } finally {
      setFinding(false);
    }
  }

  function togglePick(i: number) {
    setPicked((p) => (p.includes(i) ? p.filter((x) => x !== i) : [...p, i]));
  }

  async function importSelected() {
    if (!found || picked.length === 0) return;
    setImporting(true);
    setError("");
    try {
      const res = await api<{ created: number; skipped_duplicates: number }>(
        "/outreach/import",
        {
          method: "POST",
          json: {
            candidates: picked.map((i) => found.results[i]),
          },
        },
      );
      setNotice(
        `${res.created} lead CRM me add ho gaye` +
          (res.skipped_duplicates
            ? `, ${res.skipped_duplicates} duplicate skip (pehle se maujood).`
            : "."),
      );
      setPicked([]);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Import failed");
    } finally {
      setImporting(false);
    }
  }

  async function makeDraft(e: React.FormEvent) {
    e.preventDefault();
    if (!leadId || offer.trim().length < 3) {
      setError("Lead chunein aur offer likhein.");
      return;
    }
    setDrafting(true);
    setError("");
    setDraft(null);
    try {
      const res = await api<Draft>("/outreach/draft", {
        method: "POST",
        json: { lead_id: leadId, offer: offer.trim(), language },
      });
      setDraft(res);
      setNotice("Proposal draft ban gaya — bhejne se pehle parhein aur edit karein.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Draft failed");
    } finally {
      setDrafting(false);
    }
  }

  async function sendForApproval() {
    if (!draft || !leadId) return;
    setSending(true);
    setError("");
    try {
      const res = await api<{ status: string; approval_id: string; to: string }>(
        "/outreach/send",
        {
          method: "POST",
          json: {
            lead_id: leadId,
            subject: draft.subject,
            body: draft.body,
          },
        },
      );
      setNotice(
        `Approval me bhej diya gaya (${res.to}) — Approvals Center me manzoori ke baad hi email jayegi.`,
      );
      setDraft(null);
      setOffer("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Send failed");
    } finally {
      setSending(false);
    }
  }

  async function scheduleFollowup() {
    if (!leadId) return;
    setError("");
    try {
      const res = await api<{ title: string; due: string }>(
        "/outreach/followup",
        {
          method: "POST",
          json: { lead_id: leadId, days: Number(followupDays) || 2 },
        },
      );
      setNotice(
        `Follow-up task ban gaya: "${res.title}" — due ${fmtDateTime(res.due)}.`,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Followup failed");
    }
  }

  if (loading) return <Spinner label="Loading outreach" />;

  const selectedLead = leads.find((l) => l.id === leadId);

  return (
    <div>
      <SectionTitle
        title="Client Finder + Outreach"
        subtitle="Naye clients dhundho (Google Places / Hunter.io) → CRM me import → AI proposal likhe → approval ke baad email bhejo → follow-up reminder. Bina approval ke ek email bhi nahi jata."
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

      {/* honest key status */}
      {status && (
        <Card className="mb-5">
          <div className="mb-2 font-semibold text-white">Finder keys</div>
          <div className="flex flex-wrap gap-3">
            <div className="rounded-lg border border-white/10 bg-white/5 px-3 py-2">
              <div className="flex items-center gap-2">
                <span className="text-sm text-white">Google Places</span>
                <Badge
                  status={status.places.configured ? "active" : "disabled"}
                  label={status.places.configured ? "Ready" : "Not configured"}
                />
              </div>
              {!status.places.configured && (
                <p className="mt-1 max-w-md text-xs text-jx-muted">
                  {status.places.hint}
                </p>
              )}
            </div>
            <div className="rounded-lg border border-white/10 bg-white/5 px-3 py-2">
              <div className="flex items-center gap-2">
                <span className="text-sm text-white">Hunter.io (emails)</span>
                <Badge
                  status={status.hunter.configured ? "active" : "disabled"}
                  label={status.hunter.configured ? "Ready" : "Not configured"}
                />
              </div>
              {!status.hunter.configured && (
                <p className="mt-1 max-w-md text-xs text-jx-muted">
                  {status.hunter.hint}
                </p>
              )}
            </div>
            <div className="rounded-lg border border-white/10 bg-white/5 px-3 py-2">
              <div className="flex items-center gap-2">
                <span className="text-sm text-white">WhatsApp (messages)</span>
                <Badge
                  status={status.whatsapp?.configured ? "active" : "disabled"}
                  label={
                    status.whatsapp?.configured ? "Ready" : "Not configured"
                  }
                />
              </div>
              {!status.whatsapp?.configured && (
                <p className="mt-1 max-w-md text-xs text-jx-muted">
                  {status.whatsapp?.hint}
                </p>
              )}
              {status.whatsapp?.configured && (
                <p className="mt-1 max-w-md text-xs text-jx-muted">
                  Jarvis se bolo &quot;whatsapp pe &lt;name&gt; ko message
                  karo&quot; — approval ke baad hi send hoga.
                </p>
              )}
            </div>
          </div>
          <p className="mt-3 text-xs text-zinc-200/80">
            ⚠ Keys ke bagair search honest &quot;not_configured&quot deta hai —
            hum kabhi bane-banaye fake leads nahi dikhate.
          </p>
        </Card>
      )}

      {/* find form */}
      {canView && (
        <Card className="mb-5">
          <form onSubmit={find} className="space-y-3">
            <div className="flex flex-wrap items-end gap-3">
              <div className="min-w-[240px] flex-1">
                <Input
                  label="Kya dhundhna hai?"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="misal: software house  ya  example.com"
                />
              </div>
              <div className="min-w-[180px] flex-1">
                <Input
                  label="Shehar / area (optional)"
                  value={location}
                  onChange={(e) => setLocation(e.target.value)}
                  placeholder="misal: Karachi"
                />
              </div>
              <Button type="submit" disabled={finding}>
                {finding ? "Dhundh raha hai…" : "Clients dhundho"}
              </Button>
            </div>
            {finding && (
              <p className="text-xs text-jx-muted">
                Places/Hunter APIs call ho rahi hain — 2-5 second.
              </p>
            )}
          </form>

          {found && found.results.length > 0 && (
            <div className="mt-4">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <span className="text-sm text-white">
                  {found.results.length} results
                </span>
                <Button
                  variant="ghost"
                  disabled={picked.length === 0 || importing}
                  onClick={() => void importSelected()}
                >
                  {importing
                    ? "Import ho raha hai…"
                    : `Import selected (${picked.length})`}
                </Button>
              </div>
              <div className="space-y-2">
                {found.results.map((r, i) => (
                  <label
                    key={`${r.name}-${i}`}
                    className="flex cursor-pointer items-start gap-3 rounded-lg border border-white/10 bg-white/5 px-3 py-2"
                  >
                    <input
                      type="checkbox"
                      checked={picked.includes(i)}
                      onChange={() => togglePick(i)}
                      className="mt-1 accent-zinc-500"
                    />
                    <div className="min-w-0 flex-1 text-sm">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-white">
                          {r.name || "(naam nahi)"}
                        </span>
                        {r.company && (
                          <span className="text-jx-muted">{r.company}</span>
                        )}
                        {r.source && (
                          <Badge status="info" label={r.source} />
                        )}
                      </div>
                      <div className="mt-1 flex flex-wrap gap-3 text-xs text-jx-muted">
                        {r.email && <span>{r.email}</span>}
                        {r.phone && <span>{r.phone}</span>}
                        {r.website && <span>{r.website}</span>}
                        {r.address && <span>{r.address}</span>}
                      </div>
                    </div>
                  </label>
                ))}
              </div>
            </div>
          )}
        </Card>
      )}

      {/* outreach: lead → draft → approval → send + followup */}
      {canManage && (
        <Card className="mb-5">
          <div className="mb-3 font-semibold text-white">
            Proposal bhejo (approval ke saath)
          </div>
          {leads.length === 0 ? (
            <EmptyState
              title="Koi lead nahi"
              hint="Upar se clients dhundh kar import karein — ya CRM me khud add karein."
            />
          ) : (
            <form onSubmit={makeDraft} className="space-y-3">
              <div className="flex flex-wrap items-end gap-3">
                <div className="min-w-[220px] flex-1">
                  <Select
                    label="Lead"
                    value={leadId}
                    onChange={(e) => setLeadId(e.target.value)}
                  >
                    <option value="">— lead chunein —</option>
                    {leads.map((l) => (
                      <option key={l.id} value={l.id}>
                        {l.name}
                        {l.company ? ` (${l.company})` : ""}
                        {l.email ? ` · ${l.email}` : " · email nahi"}
                      </option>
                    ))}
                  </Select>
                </div>
                <div className="min-w-[220px] flex-1">
                  <Input
                    label="Aapki offer"
                    value={offer}
                    onChange={(e) => setOffer(e.target.value)}
                    placeholder="misal: social media management"
                  />
                </div>
                <Select
                  label="Language"
                  value={language}
                  onChange={(e) => setLanguage(e.target.value)}
                >
                  <option value="roman_ur">Roman Urdu</option>
                  <option value="en">English</option>
                </Select>
                <Button type="submit" disabled={drafting}>
                  {drafting ? "AI likh raha hai…" : "AI proposal banao"}
                </Button>
              </div>
              {drafting && (
                <p className="text-xs text-jx-muted">
                  Local AI proposal likh raha hai — 10-40 second lag sakte hain.
                </p>
              )}

              {draft && (
                <div className="rounded-lg border border-zinc-400/40 bg-zinc-500/10 p-3">
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                    <span className="text-sm font-semibold text-white">
                      Draft → {draft.to || "email nahi"}
                    </span>
                    <Badge status="info" label={`by ${draft.generated_by}`} />
                  </div>
                  <Input
                    label="Subject"
                    value={draft.subject}
                    onChange={(e) =>
                      setDraft({ ...draft, subject: e.target.value })
                    }
                  />
                  <div className="mt-2">
                    <Textarea
                      label="Body (edit kar sakte hain)"
                      rows={7}
                      value={draft.body}
                      onChange={(e) =>
                        setDraft({ ...draft, body: e.target.value })
                      }
                    />
                  </div>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <Button
                      type="button"
                      disabled={sending}
                      onClick={() => void sendForApproval()}
                    >
                      {sending ? "Bhej raha hai…" : "Approval me bhejo"}
                    </Button>
                    <span className="self-center text-xs text-jx-muted">
                      Email tab jayegi jab aap Approvals Center me approve karein.
                    </span>
                  </div>
                </div>
              )}

              {selectedLead && (
                <div className="flex flex-wrap items-end gap-3 border-t border-white/10 pt-3">
                  <div className="text-xs text-jx-muted">
                    Follow-up: {selectedLead.name}
                    {selectedLead.email ? ` · ${selectedLead.email}` : " · email nahi"}
                  </div>
                  <Select
                    label="Days baad"
                    value={followupDays}
                    onChange={(e) => setFollowupDays(e.target.value)}
                  >
                    {["1", "2", "3", "7", "14"].map((d) => (
                      <option key={d} value={d}>
                        {d} din
                      </option>
                    ))}
                  </Select>
                  <Button
                    type="button"
                    variant="ghost"
                    onClick={() => void scheduleFollowup()}
                  >
                    Reminder banao
                  </Button>
                </div>
              )}
            </form>
          )}
        </Card>
      )}

      {/* leads list */}
      <Card>
        <div className="mb-3 font-semibold text-white">CRM Leads</div>
        {leads.length === 0 ? (
          <EmptyState
            title="Abhi koi lead nahi"
            hint="Client Finder se import karein."
          />
        ) : (
          <div className="space-y-2">
            {leads.map((l) => (
              <div
                key={l.id}
                className="flex flex-wrap items-center gap-3 rounded-lg border border-white/10 bg-white/5 px-3 py-2 text-sm"
              >
                <span className="font-semibold text-white">{l.name}</span>
                {l.company && <span className="text-jx-muted">{l.company}</span>}
                {l.email && <span className="text-jx-muted">{l.email}</span>}
                {l.phone && <span className="text-jx-muted">{l.phone}</span>}
                <Badge status={l.status === "new" ? "pending" : "info"} label={l.status} />
                {l.source && <span className="text-xs text-jx-muted">via {l.source}</span>}
                {canManage && (
                  <Button
                    variant="ghost"
                    className="ml-auto"
                    onClick={() => {
                      setLeadId(l.id);
                      setDraft(null);
                    }}
                  >
                    Select
                  </Button>
                )}
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}

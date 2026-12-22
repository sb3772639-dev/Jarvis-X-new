"use client";

/** Marketing & Analytics — real aggregates only (finance + social). */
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
  StatCard,
} from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { fmtMoney } from "@/lib/format";

type FinanceSummary = {
  currency_note: string;
  invoices_by_status: Record<
    string,
    { count: number; total: number }
  >;
  collected_total: number;
  outstanding_total: number;
  quotations_total: number;
};

type AnalyticsSummary = {
  published_posts: number;
  posts_with_metrics: number;
  totals: Record<string, Record<string, number>>;
};

const PLATFORM_LABELS: Record<string, string> = {
  facebook: "Facebook",
  instagram: "Instagram",
  x: "X (Twitter)",
  linkedin: "LinkedIn",
};

export default function MarketingPage() {
  const [fin, setFin] = useState<FinanceSummary | null>(null);
  const [soc, setSoc] = useState<AnalyticsSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [f, s] = await Promise.all([
        api<FinanceSummary>("/finance/summary"),
        api<AnalyticsSummary>("/social/analytics"),
      ]);
      setFin(f);
      setSoc(s);
      setError("");
    } catch (e) {
      setError(e instanceof ApiError ? e.detail : "Load failed");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setTimeout(() => void load(), 0);
  }, [load]);

  if (loading) return <Spinner label="Analytics load ho rahi hai" />;

  const platforms = soc ? Object.keys(soc.totals) : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <SectionTitle
          title="📊 Marketing & Analytics"
          subtitle="Sirf asli numbers — finance aapke invoices se, social metrics platform APIs se. Koi estimated stat nahi."
        />
        <div className="flex gap-2">
          <Link href="/dashboard/social">
            <Button variant="ghost">📣 Social posts</Button>
          </Link>
          <Button variant="ghost" onClick={() => void load()}>
            ↻ Refresh
          </Button>
        </div>
      </div>

      {error ? <ErrorNote message={error} /> : null}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <StatCard
          label="Collected"
          value={fmtMoney(fin?.collected_total ?? 0)}
          hint="paid invoices"
          accent
        />
        <StatCard
          label="Outstanding"
          value={fmtMoney(fin?.outstanding_total ?? 0)}
          hint="sent + overdue"
        />
        <StatCard
          label="Published posts"
          value={soc?.published_posts ?? 0}
          hint={`${soc?.posts_with_metrics ?? 0} with real metrics`}
        />
        <StatCard
          label="Quotations"
          value={fmtMoney(fin?.quotations_total ?? 0)}
          hint="total quoted"
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <h3 className="mb-3 font-bold">Social performance (per platform)</h3>
          {!platforms.length ? (
            <EmptyState
              title="Abhi koi platform metrics nahi"
              hint="Published posts par Metrics button dabao — Facebook/X ki asli API numbers yahan aggregate hongi."
            />
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs uppercase text-jx-muted">
                  <th className="py-1">Platform</th>
                  <th>Metric</th>
                  <th className="text-right">Value</th>
                </tr>
              </thead>
              <tbody>
                {platforms.map((p) => {
                  const metrics = soc?.totals[p] ?? {};
                  const keys = Object.keys(metrics);
                  if (!keys.length) return null;
                  return keys.map((m, i) => (
                    <tr key={`${p}-${m}`} className="border-t border-white/5">
                      <td className="py-2">
                        {i === 0 ? (
                          <Badge status="info"
                            label={PLATFORM_LABELS[p] ?? p} />
                        ) : null}
                      </td>
                      <td className="text-jx-muted">{m}</td>
                      <td className="text-right font-semibold">
                        {metrics[m]}
                      </td>
                    </tr>
                  ));
                })}
              </tbody>
            </table>
          )}
          <p className="mt-3 text-xs text-jx-muted">
            Source: platform Graph/X APIs (real, fetched timestamps stored).
            Instagram/LinkedIn abhi honest not_configured/not_supported
            dikhate hain — numbers invent nahi hote.
          </p>
        </Card>

        <Card>
          <h3 className="mb-3 font-bold">Invoice status breakdown</h3>
          {!fin || !Object.keys(fin.invoices_by_status).length ? (
            <EmptyState
              title="Koi invoice nahi"
              hint="Finance page se invoice banate hi yahan breakdown aayega."
            />
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs uppercase text-jx-muted">
                  <th className="py-1">Status</th>
                  <th className="text-right">Count</th>
                  <th className="text-right">Total</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(fin.invoices_by_status).map(
                  ([status, v]) => (
                    <tr key={status} className="border-t border-white/5">
                      <td className="py-2">
                        <Badge status={status} />
                      </td>
                      <td className="text-right">{v.count}</td>
                      <td className="text-right font-semibold">
                        {fmtMoney(v.total)}
                      </td>
                    </tr>
                  ),
                )}
              </tbody>
            </table>
          )}
          <p className="mt-3 text-xs text-jx-muted">{fin?.currency_note}</p>
        </Card>
      </div>

      <Card>
        <h3 className="mb-2 font-bold">Report honesty</h3>
        <ul className="list-inside list-disc space-y-1 text-sm text-jx-muted">
          <li>
            Har number backend ke real queries/API se aata hai — cached
            fake stats kahin nahi.
          </li>
          <li>
            Social metrics sirf tabhi dikhti hain jab platform se asli
            fetch hua ho (fetched_at ke saath).
          </li>
          <li>Zero = asli zero (abhi tak data nahi), estimate nahi.</li>
        </ul>
      </Card>
    </div>
  );
}

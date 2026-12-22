"use client";

/** Dropshipping Department — research (demo-labeled), margins, orders,
 * suppliers, Shopify (honest not_configured until keys exist). */
import { Fragment, useCallback, useEffect, useState } from "react";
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
  StatCard,
  SuccessNote,
  Textarea,
} from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDateTime, fmtMoney } from "@/lib/format";

type Margin = {
  unit_cost_usd: number;
  shipping_usd: number;
  platform_fee_usd: number;
  ads_cost_usd: number;
  selling_price_usd: number;
  profit_usd: number;
  margin_pct: number;
  meets_50_target: boolean;
  note: string;
};

type ResearchResult = {
  status: string;
  provider: string;
  results: Array<{
    title: string;
    price: number;
    category: string;
    brand?: string;
    source: string;
    url?: string;
  }>;
  note: string;
  ideas?: Array<{ title: string; category: string }>;
};

type Product = {
  id: string;
  title: string;
  category: string | null;
  source: string;
  unit_cost_usd: number;
  shipping_usd: number;
  selling_price_usd: number;
  profit_usd: number;
  margin_pct: number;
  margin_source: string;
  status: string;
  inventory_product_id: string | null;
};

type ResearchRow = {
  id: string;
  query: string;
  provider: string;
  result_count: number;
  note: string | null;
  auto_refresh: boolean;
  created_at: string | null;
};

type InvItem = {
  id: string;
  sku: string;
  name: string;
  quantity: number;
};

type Supplier = {
  id: string;
  name: string;
  website: string | null;
  country: string | null;
  verification: string;
  verification_note: string | null;
  lead_time_days: number | null;
};

type DropOrder = {
  id: string;
  order_number: string;
  product_title: string;
  customer_name: string | null;
  qty: number;
  unit_cost_usd: number;
  selling_price_usd: number;
  status: string;
  fulfillment_confirmed: boolean;
  tracking_number: string | null;
  created_at: string | null;
};

type Status = {
  research_provider: string;
  shopify: {
    configured: boolean;
    status: string;
    hint: string;
    store_domain: string | null;
  };
  budget_note: string;
};

type Tab = "Research" | "Products" | "Suppliers" | "Orders" | "Shopify";

const TABS: Tab[] = ["Research", "Products", "Suppliers", "Orders", "Shopify"];

function errText(e: unknown): string {
  if (e instanceof ApiError) return e.detail || `Request failed (${e.status})`;
  return e instanceof Error ? e.message : "Something went wrong";
}

export default function DropshipPage() {
  const { can } = useAuth();
  const canView = can("dropship.view");
  const canManage = can("dropship.manage");

  const [tab, setTab] = useState<Tab>("Research");
  const [status, setStatus] = useState<Status | null>(null);
  const [products, setProducts] = useState<Product[]>([]);
  const [suppliers, setSuppliers] = useState<Supplier[]>([]);
  const [orders, setOrders] = useState<DropOrder[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  // research
  const [query, setQuery] = useState("");
  const [research, setResearch] = useState<ResearchResult | null>(null);
  const [rHist, setRHist] = useState<ResearchRow[]>([]);
  // inventory link options (only loaded when the user can view inventory)
  const [invItems, setInvItems] = useState<InvItem[]>([]);
  // inline product edit
  const [editId, setEditId] = useState<string | null>(null);
  const [editF, setEditF] = useState({
    title: "",
    unit_cost_usd: "",
    shipping_usd: "",
    selling_price_usd: "",
    status: "researching",
  });
  // CSV import (products + suppliers) — text pasted by the owner
  const [csvOpen, setCsvOpen] = useState(false);
  const [csvText, setCsvText] = useState("");
  const [sCsvOpen, setSCsvOpen] = useState(false);
  const [sCsvText, setSCsvText] = useState("");
  // margin calculator
  const [mc, setMc] = useState({
    unit_cost_usd: 0,
    shipping_usd: 0,
    selling_price_usd: 0,
    platform_fee_pct: 0,
    ads_cost_usd: 0,
  });
  const [margin, setMargin] = useState<Margin | null>(null);
  // product form
  const [pTitle, setPTitle] = useState("");
  const [pCost, setPCost] = useState("");
  const [pShip, setPShip] = useState("");
  const [pPrice, setPPrice] = useState("");
  // supplier form
  const [sName, setSName] = useState("");
  const [sCountry, setSCountry] = useState("");
  const [sWeb, setSWeb] = useState("");
  // order form
  const [oNumber, setONumber] = useState("");
  const [oTitle, setOTitle] = useState("");
  const [oQty, setOQty] = useState("1");
  const [oCost, setOCost] = useState("");
  const [oPrice, setOPrice] = useState("");
  // shopify
  const [shopifyData, setShopifyData] = useState<Record<string, unknown> | null>(null);

  const load = useCallback(async () => {
    if (!canView) return;
    try {
      const [st, pr, su, od, rh] = await Promise.all([
        api<Status>("/dropship/status"),
        api<Product[]>("/dropship/products"),
        api<Supplier[]>("/dropship/suppliers"),
        api<DropOrder[]>("/dropship/orders"),
        api<ResearchRow[]>("/dropship/research"),
      ]);
      setStatus(st);
      setProducts(pr);
      setSuppliers(su);
      setOrders(od);
      setRHist(rh);
      setError("");
      // inventory link dropdown — honest empty list if the user lacks
      // inventory.view (linking then fails with the API's own 403)
      if (can("inventory.view")) {
        try {
          const inv = await api<{ items: InvItem[] }>(
            "/inventory/products?limit=200",
          );
          setInvItems(inv.items);
        } catch {
          setInvItems([]);
        }
      }
    } catch (e) {
      setError(errText(e));
    } finally {
      setLoading(false);
    }
  }, [canView, can]);

  useEffect(() => {
    setTimeout(() => void load(), 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canView]);

  async function run(fn: () => Promise<string | void>, ok?: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const msg = await fn();
      setNotice(ok ?? (msg ?? "Done."));
      await load();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  const doResearch = () =>
    run(async () => {
      const res = await api<ResearchResult>("/dropship/research", {
        method: "POST",
        json: { query },
      });
      setResearch(res);
      return `${res.results.length} result(s) — ${res.provider} (demo-labeled)`;
    });

  const calcMargin = () =>
    run(async () => {
      const m = await api<Margin>("/dropship/margin", {
        method: "POST",
        json: mc,
      });
      setMargin(m);
      setNotice(""); // result shown inline
      return undefined;
    }, "Margin calculate ho gaya.");

  const saveProduct = () =>
    run(async () => {
      await api("/dropship/products", {
        method: "POST",
        json: {
          title: pTitle,
          unit_cost_usd: Number(pCost) || 0,
          shipping_usd: Number(pShip) || 0,
          selling_price_usd: Number(pPrice) || 0,
        },
      });
      setPTitle("");
      setPCost("");
      setPShip("");
      setPPrice("");
      return "Product save — margin computed.";
    });

  // ---------------------------------------------------- product edit
  // money values come back as SQLite REALs (29.989999771118164) — round
  // to 2 decimals for editing so the owner never sees float noise
  const money = (v: number) => String(Math.round(v * 100) / 100);

  const startEdit = (p: Product) => {
    setEditId(editId === p.id ? null : p.id);
    setEditF({
      title: p.title,
      unit_cost_usd: money(p.unit_cost_usd),
      shipping_usd: money(p.shipping_usd),
      selling_price_usd: money(p.selling_price_usd),
      status: p.status,
    });
  };

  const saveEdit = (id: string) =>
    run(async () => {
      await api(`/dropship/products/${id}`, {
        method: "PATCH",
        json: {
          title: editF.title,
          unit_cost_usd: Number(editF.unit_cost_usd) || 0,
          shipping_usd: Number(editF.shipping_usd) || 0,
          selling_price_usd: Number(editF.selling_price_usd) || 0,
          status: editF.status,
        },
      });
      setEditId(null);
      return "Product update — margin recompute ho gaya.";
    });

  // ---------------------------------------------------- inventory link
  const setInvLink = (id: string, invId: string) =>
    run(async () => {
      if (!invId) {
        await api(`/dropship/products/${id}/link-inventory`, {
          method: "DELETE",
        });
        return "Inventory link hataya.";
      }
      await api(`/dropship/products/${id}/link-inventory`, {
        method: "POST",
        json: { inventory_product_id: invId },
      });
      return "Inventory se link lag gaya.";
    });

  // ---------------------------------------------------- CSV import
  const doImport = (kind: "products" | "suppliers", dry: boolean) =>
    run(async () => {
      const text = kind === "products" ? csvText : sCsvText;
      const res = await api<{
        dry_run: boolean;
        valid_rows?: number;
        created: number;
        duplicates: number;
        errors: string[];
      }>(`/dropship/${kind}/import`, {
        method: "POST",
        json: { csv: text, dry_run: dry },
      });
      if (dry) {
        return (
          `Dry run: ${res.valid_rows ?? 0} valid row(s), ` +
          `${res.errors.length} error(s) — kuch bhi save nahi hua.`
        );
      }
      if (kind === "products") setCsvText("");
      else setSCsvText("");
      return `Import: ${res.created} created, ${res.duplicates} duplicate, ${res.errors.length} row error(s).`;
    });

  // ---------------------------------------------------- auto-refresh
  const toggleAutoRefresh = (r: ResearchRow) =>
    run(async () => {
      await api(`/dropship/research/${r.id}`, {
        method: "PATCH",
        json: { auto_refresh: !r.auto_refresh },
      });
      return r.auto_refresh
        ? "Auto-refresh OFF — scheduled re-search band."
        : "Auto-refresh ON — har 24h me ek baar (demo label rehta hai).";
    });

  const saveSupplier = () =>
    run(async () => {
      await api("/dropship/suppliers", {
        method: "POST",
        json: { name: sName, country: sCountry || null, website: sWeb || null },
      });
      setSName("");
      setSCountry("");
      setSWeb("");
      return "Supplier add hua (status: not_verified — human verify karega).";
    });

  const verifySupplier = (id: string) =>
    run(async () => {
      const note = window.confirm(
        "Supplier ko manually verify mark karna hai? (Aapne khud check kiya hai — confirm karein)",
      )
        ? "Manually verified by owner"
        : null;
      if (!note) return "Cancel kiya gaya.";
      await api(`/dropship/suppliers/${id}/verify`, {
        method: "PUT",
        json: { verification: "verified_manually", verification_note: note },
      });
      return "Supplier verified_manually (audit me record).";
    });

  const saveOrder = () =>
    run(async () => {
      await api("/dropship/orders", {
        method: "POST",
        json: {
          order_number: oNumber,
          product_title: oTitle,
          qty: Number(oQty) || 1,
          unit_cost_usd: Number(oCost) || 0,
          selling_price_usd: Number(oPrice) || 0,
        },
      });
      setONumber("");
      setOTitle("");
      setOQty("1");
      setOCost("");
      setOPrice("");
      return "Order ban gaya (status: pending).";
    });

  const advanceOrder = (o: DropOrder) => {
    const next =
      o.status === "pending"
        ? "ordered_from_supplier"
        : o.status === "ordered_from_supplier"
          ? "shipped"
          : o.status === "shipped"
            ? "fulfilled"
            : null;
    if (!next) return;
    const confirmed =
      next === "fulfilled"
        ? window.confirm(
            "Fulfillment CONFIRMED hai? (Supplier ne bhej diya / delivery confirm) — sirf tab OK karein.",
          )
        : true;
    if (!confirmed) return;
    run(async () => {
      await api(`/dropship/orders/${o.id}`, {
        method: "PATCH",
        json: {
          status: next,
          ...(next === "fulfilled" ? { fulfillment_confirmed: true } : {}),
        },
      });
      return `Order → ${next}${next === "fulfilled" ? " (confirmed)" : ""}`;
    });
  };

  const shopifyCall = (path: string) =>
    run(async () => {
      const res = await api<Record<string, unknown>>(path);
      setShopifyData(res);
      if (res.status === "not_configured")
        return "Shopify not_configured — .env keys dalo, phir yahan live data aayega.";
      return "Shopify se asli data aa gaya.";
    });

  // -------------------------------------------------------------- render
  if (!canView)
    return (
      <EmptyState
        title="Dropship view permission nahi hai"
        hint="Owner se dropship.view access maangein."
      />
    );
  if (loading) return <Spinner label="Dropshipping data load ho raha hai" />;

  const openOrders = orders.filter(
    (o) => !["fulfilled", "cancelled", "refunded"].includes(o.status),
  );

  return (
    <div className="space-y-6">
      <SectionTitle
        title="🛍 Dropshipping Department"
        subtitle="Zero-cost research + transparent margins + honest orders. Shopify tab tak not_configured jab tak .env keys na hon."
      />

      <div className="flex flex-wrap gap-1 rounded-lg border border-white/10 p-1 w-fit">
        {TABS.map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`rounded-md px-3 py-1.5 text-xs font-semibold ${
              tab === t
                ? "bg-zinc-500/20 text-zinc-300"
                : "text-jx-muted hover:text-white"
            }`}
          >
            {t}
          </button>
        ))}
      </div>

      {error ? <ErrorNote message={error} /> : null}
      {notice ? <SuccessNote message={notice} /> : null}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <StatCard label="Products" value={products.length} accent />
        <StatCard label="Suppliers" value={suppliers.length} />
        <StatCard label="Open orders" value={openOrders.length} />
        <StatCard
          label="Shopify"
          value={status?.shopify.configured ? "Connected" : "Not set"}
          hint={status?.shopify.status}
        />
      </div>

      {tab === "Research" ? (
        <div className="space-y-4">
          <Card>
            <h3 className="mb-3 font-bold">Product research</h3>
            <div className="flex gap-2 sm:flex-row flex-col">
              <Input
                label="Query"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="led lights"
              />
              <div className="flex items-end">
                <Button
                  disabled={busy || query.trim().length < 2}
                  onClick={doResearch}
                >
                  🔍 Research
                </Button>
              </div>
            </div>
            {research ? (
              <div className="mt-4">
                <div className="mb-2 flex items-center gap-2">
                  <Badge
                    status={research.status === "ok" ? "info" : "not_configured"}
                    label={research.provider}
                  />
                  <span className="text-xs text-jx-muted">{research.note}</span>
                </div>
                {research.results.length ? (
                  <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                    {research.results.map((r, i) => (
                      <div
                        key={i}
                        className="rounded-lg border border-white/10 p-3 text-sm"
                      >
                        <div className="font-semibold">{r.title}</div>
                        <div className="text-xs text-jx-muted">
                          {r.category} · {r.brand ?? ""}
                        </div>
                        <div className="mt-1 flex items-center justify-between">
                          <span>{fmtMoney(r.price)}</span>
                          <Badge status="not_supported" label={r.source} />
                        </div>
                      </div>
                    ))}
                  </div>
                ) : research.ideas?.length ? (
                  <ul className="list-inside list-disc text-sm text-jx-muted">
                    {research.ideas.map((i2, i) => (
                      <li key={i}>{i2.title}</li>
                    ))}
                  </ul>
                ) : (
                  <EmptyState title="Koi result nahi" hint="Query badal ke dekho." />
                )}
              </div>
            ) : null}
          </Card>

          <Card>
            <h3 className="mb-1 font-bold">Saved research</h3>
            <p className="mb-3 text-xs text-jx-muted">
              Auto-refresh ON = scheduler is query ko har 24h me ek baar
              dobara chalata hai (provider hamesha demo-labeled rehta hai).
            </p>
            {rHist.length === 0 ? (
              <EmptyState
                title="Koi saved research nahi"
                hint="Upar se research karo — history yahan save hoti hai."
              />
            ) : (
              <ul className="divide-y divide-white/5">
                {rHist.map((r) => (
                  <li
                    key={r.id}
                    className="flex flex-wrap items-center gap-3 py-2 text-sm"
                  >
                    <span className="flex-1 min-w-40">{r.query}</span>
                    <Badge status="info" label={r.provider} />
                    <span className="text-xs text-jx-muted">
                      {r.result_count} results
                    </span>
                    {r.created_at ? (
                      <span className="text-xs text-jx-muted">
                        {fmtDateTime(r.created_at)}
                      </span>
                    ) : null}
                    {canManage ? (
                      <Button
                        variant={r.auto_refresh ? "primary" : "ghost"}
                        disabled={busy}
                        onClick={() => toggleAutoRefresh(r)}
                      >
                        {r.auto_refresh ? "Auto: ON" : "Auto: OFF"}
                      </Button>
                    ) : (
                      <span className="text-xs text-jx-muted">
                        Auto: {r.auto_refresh ? "ON" : "OFF"}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card>
            <h3 className="mb-3 font-bold">Margin calculator</h3>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
              {(
                [
                  ["unit_cost_usd", "Unit cost $"],
                  ["shipping_usd", "Shipping $"],
                  ["selling_price_usd", "Price $"],
                  ["platform_fee_pct", "Fee %"],
                  ["ads_cost_usd", "Ads $"],
                ] as const
              ).map(([k, label]) => (
                <Input
                  key={k}
                  label={label}
                  type="number"
                  value={mc[k]}
                  onChange={(e) =>
                    setMc({ ...mc, [k]: Number(e.target.value) })
                  }
                />
              ))}
            </div>
            <div className="mt-3 flex items-center gap-3">
              <Button disabled={busy} onClick={calcMargin}>
                Calculate
              </Button>
              {margin ? (
                <span
                  className={`text-sm font-semibold ${
                    margin.meets_50_target ? "text-zinc-300" : "text-zinc-300"
                  }`}
                >
                  Profit {fmtMoney(margin.profit_usd)} ({margin.margin_pct}%)
                  {margin.meets_50_target ? " ✓ 50%+ target" : " — 50% target se neeche"}
                </span>
              ) : null}
            </div>
            {margin ? (
              <p className="mt-2 text-xs text-jx-muted">{margin.note}</p>
            ) : null}
          </Card>
        </div>
      ) : null}

      {tab === "Products" ? (
        <div className="space-y-4">
          <Card>
            <h3 className="mb-3 font-bold">Products</h3>
            {products.length === 0 ? (
              <EmptyState
                title="Koi product nahi"
                hint="Research tab se dhundo ya manually add karo."
              />
            ) : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs uppercase text-jx-muted">
                    <th className="py-1">Title</th>
                    <th>Cost</th>
                    <th>Price</th>
                    <th>Profit</th>
                    <th>Margin</th>
                    <th>Status</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {products.map((p) => (
                    <Fragment key={p.id}>
                    <tr className="border-t border-white/5">
                      <td className="py-2">{p.title}</td>
                      <td>{fmtMoney(p.unit_cost_usd + p.shipping_usd)}</td>
                      <td>{fmtMoney(p.selling_price_usd)}</td>
                      <td className="text-zinc-300">
                        {fmtMoney(p.profit_usd)}
                      </td>
                      <td>{p.margin_pct}%</td>
                      <td>
                        <Badge status={p.status} />
                      </td>
                      <td className="text-right">
                        {canManage ? (
                          <span className="inline-flex gap-1">
                            <Button
                              variant="ghost"
                              disabled={busy}
                              onClick={() => startEdit(p)}
                            >
                              {editId === p.id ? "Close" : "Edit"}
                            </Button>
                            <Button
                              variant="ghost"
                              disabled={busy}
                              onClick={() =>
                                run(async () => {
                                  await api(`/dropship/products/${p.id}`, {
                                    method: "DELETE",
                                  });
                                  return "Product delete.";
                                })
                              }
                            >
                              Delete
                            </Button>
                          </span>
                        ) : null}
                      </td>
                    </tr>
                    {editId === p.id && canManage ? (
                      <tr className="border-t border-white/5 bg-black/20">
                        <td colSpan={7} className="py-3">
                          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
                            <Input
                              label="Title"
                              value={editF.title}
                              onChange={(e) =>
                                setEditF({ ...editF, title: e.target.value })
                              }
                            />
                            <Input
                              label="Cost $"
                              type="number"
                              value={editF.unit_cost_usd}
                              onChange={(e) =>
                                setEditF({
                                  ...editF,
                                  unit_cost_usd: e.target.value,
                                })
                              }
                            />
                            <Input
                              label="Ship $"
                              type="number"
                              value={editF.shipping_usd}
                              onChange={(e) =>
                                setEditF({
                                  ...editF,
                                  shipping_usd: e.target.value,
                                })
                              }
                            />
                            <Input
                              label="Price $"
                              type="number"
                              value={editF.selling_price_usd}
                              onChange={(e) =>
                                setEditF({
                                  ...editF,
                                  selling_price_usd: e.target.value,
                                })
                              }
                            />
                            <Select
                              label="Status"
                              value={editF.status}
                              onChange={(e) =>
                                setEditF({ ...editF, status: e.target.value })
                              }
                            >
                              <option value="researching">researching</option>
                              <option value="selected">selected</option>
                              <option value="listed">listed</option>
                              <option value="rejected">rejected</option>
                            </Select>
                          </div>
                          <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
                            <Select
                              label="Inventory link"
                              value={p.inventory_product_id ?? ""}
                              onChange={(e) =>
                                setInvLink(p.id, e.target.value)
                              }
                            >
                              <option value="">— none —</option>
                              {invItems.map((inv) => (
                                <option key={inv.id} value={inv.id}>
                                  {inv.sku} · {inv.name} (qty {inv.quantity})
                                </option>
                              ))}
                            </Select>
                            <div className="flex items-end gap-2">
                              <Button
                                disabled={busy}
                                onClick={() => saveEdit(p.id)}
                              >
                                Save changes
                              </Button>
                              <span className="text-xs text-jx-muted">
                                Margin cost/price se auto-recompute hota hai.
                              </span>
                            </div>
                          </div>
                        </td>
                      </tr>
                    ) : null}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            )}
            {canManage ? (
              <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
                <Input
                  label="Title"
                  value={pTitle}
                  onChange={(e) => setPTitle(e.target.value)}
                  placeholder="LED strip 5m"
                />
                <Input
                  label="Cost $"
                  type="number"
                  value={pCost}
                  onChange={(e) => setPCost(e.target.value)}
                />
                <Input
                  label="Ship $"
                  type="number"
                  value={pShip}
                  onChange={(e) => setPShip(e.target.value)}
                />
                <Input
                  label="Price $"
                  type="number"
                  value={pPrice}
                  onChange={(e) => setPPrice(e.target.value)}
                />
                <div className="flex items-end">
                  <Button
                    disabled={busy || !pTitle.trim()}
                    onClick={saveProduct}
                  >
                    + Product
                  </Button>
                </div>
              </div>
            ) : null}
            <p className="mt-2 text-xs text-jx-muted">
              Margin hamesha inputs se compute hota hai (margin_source:
              computed) — koi guessed number nahi.
            </p>
            {canManage ? (
              <div className="mt-4 border-t border-white/10 pt-4">
                <div className="flex items-center gap-3">
                  <Button
                    variant="ghost"
                    className="whitespace-nowrap"
                    onClick={() => setCsvOpen(!csvOpen)}
                  >
                    {csvOpen ? "CSV import band karo" : "CSV import (bulk)"}
                  </Button>
                  <span className="text-xs text-jx-muted">
                    Header row zaroori: title, unit_cost_usd, shipping_usd,
                    selling_price_usd (optional: category, platform_fee_pct,
                    ads_cost_usd, description, source_url)
                  </span>
                </div>
                {csvOpen ? (
                  <div className="mt-3 space-y-3">
                    <Textarea
                      label="CSV text paste karo"
                      rows={6}
                      value={csvText}
                      onChange={(e) => setCsvText(e.target.value)}
                      placeholder={
                        "title,unit_cost_usd,shipping_usd,selling_price_usd\n" +
                        "USB-C hub,12,3,39.99\nDesk lamp,8,2,29.99"
                      }
                    />
                    <div className="flex flex-wrap gap-2">
                      <Button
                        variant="ghost"
                        disabled={busy || !csvText.trim()}
                        onClick={() => doImport("products", true)}
                      >
                        Dry run (check only)
                      </Button>
                      <Button
                        disabled={busy || !csvText.trim()}
                        onClick={() => doImport("products", false)}
                      >
                        Import products
                      </Button>
                    </div>
                    <p className="text-xs text-jx-muted">
                      Har row ka margin compute hota hai; ghalat rows line
                      number ke sath report hoti hain (koi silent skip ya
                      zero-fill nahi). Duplicate titles count hote hain.
                    </p>
                  </div>
                ) : null}
              </div>
            ) : null}
          </Card>
        </div>
      ) : null}

      {tab === "Suppliers" ? (
        <div className="space-y-4">
          <Card>
            <h3 className="mb-3 font-bold">Suppliers</h3>
            {suppliers.length === 0 ? (
              <EmptyState
                title="Koi supplier nahi"
                hint="Add karo — verification sirf manual hai (koi auto-claim nahi)."
              />
            ) : (
              <div className="space-y-2">
                {suppliers.map((s) => (
                  <div
                    key={s.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-white/10 p-3 text-sm"
                  >
                    <div>
                      <span className="font-semibold">{s.name}</span>{" "}
                      <span className="text-jx-muted">{s.country ?? ""}</span>
                      {s.website ? (
                        <div className="text-xs text-jx-muted">{s.website}</div>
                      ) : null}
                    </div>
                    <div className="flex items-center gap-2">
                      <Badge
                        status={
                          s.verification === "verified_manually"
                            ? "ok"
                            : "not_configured"
                        }
                        label={s.verification}
                      />
                      {canManage && s.verification !== "verified_manually" ? (
                        <Button
                          variant="ghost"
                          disabled={busy}
                          onClick={() => verifySupplier(s.id)}
                        >
                          Verify (manual)
                        </Button>
                      ) : null}
                    </div>
                  </div>
                ))}
              </div>
            )}
            {canManage ? (
              <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-4">
                <Input
                  label="Name"
                  value={sName}
                  onChange={(e) => setSName(e.target.value)}
                  placeholder="Acme Traders"
                />
                <Input
                  label="Country"
                  value={sCountry}
                  onChange={(e) => setSCountry(e.target.value)}
                />
                <Input
                  label="Website"
                  value={sWeb}
                  onChange={(e) => setSWeb(e.target.value)}
                />
                <div className="flex items-end">
                  <Button
                    disabled={busy || !sName.trim()}
                    onClick={saveSupplier}
                  >
                    + Supplier
                  </Button>
                </div>
              </div>
            ) : null}
            {canManage ? (
              <div className="mt-4 border-t border-white/10 pt-4">
                <div className="flex items-center gap-3">
                  <Button
                    variant="ghost"
                    className="whitespace-nowrap"
                    onClick={() => setSCsvOpen(!sCsvOpen)}
                  >
                    {sCsvOpen ? "CSV import band karo" : "CSV import (bulk)"}
                  </Button>
                  <span className="text-xs text-jx-muted">
                    Header: name (required), website, country, contact_email,
                    lead_time_days, notes
                  </span>
                </div>
                {sCsvOpen ? (
                  <div className="mt-3 space-y-3">
                    <Textarea
                      label="CSV text paste karo"
                      rows={5}
                      value={sCsvText}
                      onChange={(e) => setSCsvText(e.target.value)}
                      placeholder={
                        "name,country,lead_time_days\n" +
                        "Alpha Traders,PK,7\nBeta Wholesale,CN,14"
                      }
                    />
                    <div className="flex flex-wrap gap-2">
                      <Button
                        variant="ghost"
                        disabled={busy || !sCsvText.trim()}
                        onClick={() => doImport("suppliers", true)}
                      >
                        Dry run (check only)
                      </Button>
                      <Button
                        disabled={busy || !sCsvText.trim()}
                        onClick={() => doImport("suppliers", false)}
                      >
                        Import suppliers
                      </Button>
                    </div>
                    <p className="text-xs text-jx-muted">
                      Imported suppliers hamesha `not_verified` rehte hain —
                      CSV se koi verification claim nahi hota.
                    </p>
                  </div>
                ) : null}
              </div>
            ) : null}
          </Card>
        </div>
      ) : null}

      {tab === "Orders" ? (
        <div className="space-y-4">
          <Card>
            <h3 className="mb-3 font-bold">Orders</h3>
            {orders.length === 0 ? (
              <EmptyState
                title="Koi order nahi"
                hint="Manual order banao ya Shopify connect karo."
              />
            ) : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs uppercase text-jx-muted">
                    <th className="py-1">Number</th>
                    <th>Product</th>
                    <th>Qty</th>
                    <th>Sell</th>
                    <th>Status</th>
                    <th>Tracking</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {orders.map((o) => (
                    <tr key={o.id} className="border-t border-white/5">
                      <td className="py-2">{o.order_number}</td>
                      <td className="max-w-[200px] truncate">
                        {o.product_title}
                      </td>
                      <td>{o.qty}</td>
                      <td>{fmtMoney(o.selling_price_usd)}</td>
                      <td>
                        <Badge status={o.status} />
                        {o.fulfillment_confirmed ? (
                          <span className="ml-1 text-xs text-zinc-300">
                            confirmed
                          </span>
                        ) : null}
                      </td>
                      <td className="text-xs text-jx-muted">
                        {o.tracking_number ?? "—"}
                      </td>
                      <td className="text-right">
                        {canManage &&
                        ["pending", "ordered_from_supplier", "shipped"].includes(
                          o.status,
                        ) ? (
                          <Button
                            variant="ghost"
                            disabled={busy}
                            onClick={() => advanceOrder(o)}
                          >
                            → next
                          </Button>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <p className="mt-2 text-xs text-jx-muted">
              Fulfillment sirf confirm karke mark hoti hai; refund pehle
              refund_requested se guzarta hai (audit trail).
            </p>
            {canManage ? (
              <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3 lg:grid-cols-6">
                <Input
                  label="Order #"
                  value={oNumber}
                  onChange={(e) => setONumber(e.target.value)}
                  placeholder="DO-1001"
                />
                <Input
                  label="Product"
                  value={oTitle}
                  onChange={(e) => setOTitle(e.target.value)}
                />
                <Input
                  label="Qty"
                  type="number"
                  value={oQty}
                  onChange={(e) => setOQty(e.target.value)}
                />
                <Input
                  label="Cost $"
                  type="number"
                  value={oCost}
                  onChange={(e) => setOCost(e.target.value)}
                />
                <Input
                  label="Price $"
                  type="number"
                  value={oPrice}
                  onChange={(e) => setOPrice(e.target.value)}
                />
                <div className="flex items-end">
                  <Button
                    disabled={busy || !oNumber.trim() || !oTitle.trim()}
                    onClick={saveOrder}
                  >
                    + Order
                  </Button>
                </div>
              </div>
            ) : null}
          </Card>
        </div>
      ) : null}

      {tab === "Shopify" ? (
        <div className="space-y-4">
          <Card>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-bold">Shopify store</h3>
              <Badge
                status={status?.shopify.configured ? "connected" : "not_configured"}
                label={status?.shopify.status ?? "…"}
              />
            </div>
            {status?.shopify.configured ? (
              <p className="mt-2 text-sm text-jx-muted">
                Connected: {status.shopify.store_domain}
              </p>
            ) : (
              <div className="mt-2 rounded-lg border border-zinc-500/30 bg-zinc-500/5 p-3 text-sm text-zinc-200">
                {status?.shopify.hint}
              </div>
            )}
            <div className="mt-4 flex flex-wrap gap-2">
              <Button
                variant="ghost"
                disabled={busy}
                onClick={() => shopifyCall("/dropship/shopify/products")}
              >
                Products
              </Button>
              <Button
                variant="ghost"
                disabled={busy}
                onClick={() => shopifyCall("/dropship/shopify/orders")}
              >
                Orders
              </Button>
              <Button
                variant="ghost"
                disabled={busy}
                onClick={() => shopifyCall("/dropship/shopify/inventory")}
              >
                Inventory
              </Button>
              <Button
                variant="ghost"
                disabled={busy}
                onClick={() => shopifyCall("/dropship/shopify/sales-report")}
              >
                Sales report
              </Button>
            </div>
            {shopifyData ? (
              <pre className="mt-4 max-h-80 overflow-auto rounded-lg border border-white/10 bg-black/30 p-3 text-xs text-jx-muted">
                {JSON.stringify(shopifyData, null, 2)}
              </pre>
            ) : null}
            <p className="mt-3 text-xs text-jx-muted">
              Keys: backend/.env me SHOPIFY_STORE_DOMAIN + SHOPIFY_ADMIN_TOKEN
              → restart. Tab tak sab kuch honestly not_configured — koi fake
              orders/numbers nahi.
            </p>
          </Card>
          <Card>
            <h3 className="mb-2 font-bold">Budget note</h3>
            <p className="text-sm text-jx-muted">{status?.budget_note}</p>
          </Card>
        </div>
      ) : null}

      <p className="text-xs text-jx-muted">
        {orders.length
          ? `Last activity: ${fmtDateTime(orders[0].created_at)}`
          : "Koi order activity nahi abhi."}
      </p>
    </div>
  );
}

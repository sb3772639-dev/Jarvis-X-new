"use client";

/** Inventory — products, low-stock alerts, stock movements. */
import { useState } from "react";
import { DataTable, useCreateDone, type Column } from "@/components/DataTable";
import { Badge, Button, Input, Modal, Select } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtMoney } from "@/lib/format";

type Product = {
  id: string;
  sku: string;
  name: string;
  description: string | null;
  unit_price: number;
  currency: string;
  quantity: number;
  reorder_level: number;
  low_stock: boolean;
};

/** Create-product form; closes the modal via DataTable's create context. */
function ProductForm({ onCreated }: { onCreated: () => void }) {
  const done = useCreateDone();
  const [form, setForm] = useState({
    sku: "", name: "", quantity: 0, reorder_level: 0, unit_price: 0,
  });
  const [err, setErr] = useState("");

  return (
    <form
      className="space-y-4"
      onSubmit={async (e) => {
        e.preventDefault();
        setErr("");
        try {
          await api("/inventory/products", {
            method: "POST",
            json: {
              ...form,
              quantity: Number(form.quantity),
              reorder_level: Number(form.reorder_level),
              unit_price: Number(form.unit_price),
            },
          });
          onCreated();
          done();
        } catch (ex) {
          setErr(ex instanceof ApiError ? ex.message : "Create failed");
        }
      }}
    >
      {err && <div className="text-sm text-zinc-300">{err}</div>}
      <Input label="SKU" required value={form.sku}
        onChange={(e) => setForm({ ...form, sku: e.target.value })} />
      <Input label="Name" required value={form.name}
        onChange={(e) => setForm({ ...form, name: e.target.value })} />
      <div className="grid grid-cols-3 gap-3">
        <Input label="Qty" type="number" min={0} value={form.quantity}
          onChange={(e) => setForm({ ...form, quantity: Number(e.target.value) })} />
        <Input label="Reorder at" type="number" min={0} value={form.reorder_level}
          onChange={(e) => setForm({ ...form, reorder_level: Number(e.target.value) })} />
        <Input label="Unit price" type="number" min={0} step="0.01" value={form.unit_price}
          onChange={(e) => setForm({ ...form, unit_price: Number(e.target.value) })} />
      </div>
      <div className="flex justify-end">
        <Button type="submit">Create product</Button>
      </div>
    </form>
  );
}

export default function InventoryPage() {
  const { can } = useAuth();
  const canManage = can("inventory.manage");
  const [refresh, setRefresh] = useState(0);
  const [adjust, setAdjust] = useState<Product | null>(null);
  const [delta, setDelta] = useState(1);
  const [reason, setReason] = useState("manual");
  const [err, setErr] = useState("");

  const columns: Column<Product>[] = [
    { key: "sku", header: "SKU", render: (r) => (
      <span className="font-mono text-xs text-jx-muted">{r.sku}</span>
    )},
    { key: "name", header: "Product", render: (r) => (
      <div>
        <div className="font-medium text-white">{r.name}</div>
        {r.description ? (
          <div className="line-clamp-1 text-xs text-jx-muted">{r.description}</div>
        ) : null}
      </div>
    )},
    { key: "price", header: "Price", render: (r) => (
      <span className="text-sm text-jx-muted">{fmtMoney(r.unit_price, r.currency)}</span>
    )},
    { key: "qty", header: "Stock", render: (r) => (
      <span className={`font-semibold ${r.low_stock ? "text-zinc-300" : "text-white"}`}>
        {r.quantity}
        <span className="ml-1 text-xs font-normal text-jx-muted">
          / min {r.reorder_level}
        </span>
      </span>
    )},
    { key: "flag", header: "", render: (r) =>
      r.low_stock ? <Badge status="pending" label="low stock" /> : null
    },
  ];

  async function applyAdjust() {
    if (!adjust) return;
    setErr("");
    try {
      await api("/inventory/movements", {
        method: "POST",
        json: {
          product_id: adjust.id,
          delta: Number(delta),
          reason,
        },
      });
      setAdjust(null);
      setDelta(1);
      setRefresh((n) => n + 1);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Adjustment failed");
    }
  }

  return (
    <div>
      <DataTable<Product>
        title="Inventory"
        subtitle="Products and live stock levels with reorder alerts"
        endpoint="/inventory/products"
        refreshKey={refresh}
        columns={columns}
        searchField="name"
        canCreate={canManage}
        createLabel="+ New product"
        emptyTitle="No products yet"
        emptyHint="Add products to track stock; movements keep a full audit trail."
        createForm={<ProductForm onCreated={() => setRefresh((n) => n + 1)} />}
        rowActions={(r) =>
          canManage ? (
            <button
              className="text-xs text-zinc-400 hover:text-zinc-300"
              onClick={() => {
                setAdjust(r);
                setDelta(r.quantity <= r.reorder_level ? 10 : 1);
                setErr("");
              }}
            >
              Adjust stock
            </button>
          ) : null
        }
      />

      <Modal
        open={Boolean(adjust)}
        title={`Adjust stock — ${adjust?.name ?? ""}`}
        onClose={() => setAdjust(null)}
      >
        <div className="space-y-4">
          <p className="text-sm text-jx-muted">
            Current quantity:{" "}
            <strong className="text-white">{adjust?.quantity}</strong>
          </p>
          {err && <div className="text-sm text-zinc-300">{err}</div>}
          <Input
            label="Change by (+ in / − out)"
            type="number"
            value={delta}
            onChange={(e) => setDelta(Number(e.target.value))}
          />
          <Select label="Reason" value={reason} onChange={(e) => setReason(e.target.value)}>
            {["manual", "sale", "purchase", "adjustment", "return"].map((r) => (
              <option key={r} value={r}>{r}</option>
            ))}
          </Select>
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setAdjust(null)}>Cancel</Button>
            <Button onClick={() => void applyAdjust()}>Apply movement</Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

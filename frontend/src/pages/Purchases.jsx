import { useEffect, useState } from "react";
import { AlertTriangle, FileDown, Plus, Trash2 } from "lucide-react";
import ProductPicker from "../components/ProductPicker";
import {
  Alert, Badge, Button, Card, Field, Input, Modal, PageHeader, Pager, Select, StatusBadge, Table, Tabs, Textarea, toast, useApi,
} from "../components/ui";
import { api, download, listAll } from "../lib/api";
import { useAuth } from "../lib/auth";
import { date, dateTime, money, num, qty } from "../lib/format";

const FILTERS = [
  { value: "", label: "All orders" },
  { value: "pending", label: "Awaiting delivery" },
  { value: "overdue", label: "Overdue" },
  { value: "draft", label: "Drafts" },
  { value: "received", label: "Received" },
  { value: "closed", label: "Closed short" },
  { value: "cancelled", label: "Cancelled" },
];

export default function Purchases() {
  const { can } = useAuth();
  const [filter, setFilter] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const params = { page, search, ...(filter === "pending" ? { pending: 1 } : filter === "overdue" ? { overdue: 1 } : filter ? { status: filter } : {}) };
  const { data, loading, reload } = useApi("/purchase-orders/", params);
  const summary = useApi("/purchase-orders/summary/");
  const [creating, setCreating] = useState(false);
  const [viewing, setViewing] = useState(null);
  const refreshAll = () => { reload(); summary.reload(); };
  const s = summary.data;
  const pick = (f) => { setFilter(f); setPage(1); };

  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title="Purchases" subtitle="Order from suppliers, receive stock, track what you owe."
        actions={can("purchases.manage") && <Button onClick={() => setCreating(true)}><Plus className="h-4 w-4" />New purchase order</Button>} />

      {s && (
        <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-5">
          {[
            ["pending", "Awaiting delivery", s.ordered + s.partial, `${money(s.pending_value)} on order`],
            ["overdue", "Overdue", s.overdue, "Past expected date", s.overdue > 0],
            ["draft", "Drafts", s.draft, "Not sent yet"],
            [null, "Part received", s.partial, "Some goods still to come"],
            [null, "Owed to suppliers", money(s.unpaid), "Received, not yet paid"],
          ].map(([f, label, value, hint, alert]) => (
            <button key={label} disabled={!f} onClick={() => f && pick(filter === f ? "" : f)}
              className={`rounded-xl border bg-white p-4 text-left transition ${filter === f && f ? "border-brand-600 ring-1 ring-brand-600" : "border-slate-200"} ${f ? "hover:border-slate-400" : "cursor-default"}`}>
              <div className="text-xs text-slate-500">{label}</div>
              <div className={`mt-1 text-xl font-semibold tabular-nums ${alert ? "text-rose-600" : ""}`}>{value}</div>
              <div className="mt-0.5 text-xs text-slate-400">{hint}</div>
            </button>
          ))}
        </div>
      )}

      <Card bodyClass="p-0">
        <div className="flex flex-wrap gap-2 border-b border-slate-100 p-3">
          <Select value={filter} onChange={(e) => pick(e.target.value)} className="max-w-[220px]" options={FILTERS} />
          <Input value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} placeholder="Search PO, supplier or invoice no." className="max-w-xs" />
        </div>
        <Table loading={loading} rows={data?.results} onRowClick={setViewing} empty="No purchase orders match." columns={[
          { key: "number", label: "PO" }, { key: "created_at", label: "Date", render: (r) => date(r.created_at) },
          { key: "supplier_name", label: "Supplier" }, { key: "branch_name", label: "Branch" },
          { key: "expected_date", label: "Expected", render: (r) => r.expected_date
            ? <span className={r.is_overdue ? "font-medium text-rose-600" : ""}>{date(r.expected_date)}{r.is_overdue && " · overdue"}</span> : "—" },
          { key: "status", label: "Status", render: (r) => <StatusBadge status={r.status} /> },
          { key: "total_ordered", label: "Ordered", align: "right", render: (r) => money(r.total_ordered) },
          { key: "total_received", label: "Received", align: "right", render: (r) => money(r.total_received) },
          { key: "balance", label: "Unpaid", align: "right", render: (r) => Number(r.balance) > 0 ? <span className="text-rose-600">{money(r.balance)}</span> : "—" },
        ]} />
        <Pager data={data} page={page} setPage={setPage} />
      </Card>
      {creating && <POForm onClose={() => setCreating(false)} onSaved={(po) => { setCreating(false); refreshAll(); setViewing(po); }} />}
      {viewing && <PODetail order={viewing} onClose={() => { setViewing(null); refreshAll(); }} />}
    </div>
  );
}

function POForm({ onClose, onSaved }) {
  const [suppliers, setSuppliers] = useState([]);
  const [f, setF] = useState({ supplier: "", expected_date: "", notes: "" });
  const [items, setItems] = useState([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { listAll("/suppliers/", { is_active: true }).then(setSuppliers); }, []);

  // Suggest the supplier's last price for this product when we have one.
  const add = async (p) => {
    let cost = p.cost_price;
    if (f.supplier) {
      try {
        const cat = await api(`/suppliers/${f.supplier}/catalog/`);
        const hit = (cat.results || cat).find((x) => x.product === p.id);
        if (hit?.last_cost) cost = hit.last_cost;
      } catch { /* fall back to product cost */ }
    }
    setItems((xs) => [...xs, { product: p, unit: "", quantity: 1, unit_cost: cost }]);
  };
  const setItem = (i, patch) => setItems(items.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const total = items.reduce((s, i) => s + Number(i.quantity || 0) * Number(i.unit_cost || 0), 0);
  const save = async (submit) => {
    setBusy(true);
    setError("");
    try {
      let po = await api("/purchase-orders/", { method: "POST", body: { ...f, expected_date: f.expected_date || null,
        items: items.map((i) => ({ product: i.product.id, unit: i.unit || null, quantity: i.quantity, unit_cost: i.unit_cost })) } });
      if (submit) po = await api(`/purchase-orders/${po.id}/submit/`, { method: "POST" });
      toast(submit ? `Order ${po.number} submitted` : `Draft ${po.number} saved`);
      onSaved(po);
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  };
  return (
    <Modal open onClose={onClose} title="New purchase order" size="lg"
      footer={<><Button variant="secondary" loading={busy} onClick={() => save(false)}>Save draft</Button><Button loading={busy} onClick={() => save(true)}>Submit order</Button></>}>
      <div className="space-y-3">
        <Alert>{error}</Alert>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Supplier"><Select value={f.supplier} onChange={(e) => setF({ ...f, supplier: e.target.value })} placeholder="Choose supplier" options={suppliers.map((s) => ({ value: s.id, label: s.name }))} /></Field>
          <Field label="Expected delivery"><Input type="date" value={f.expected_date} onChange={(e) => setF({ ...f, expected_date: e.target.value })} /></Field>
        </div>
        <ProductPicker onPick={add} placeholder="Add product to order…" />
        {items.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="text-left text-sm text-slate-600"><th className="py-1">Product</th><th>Unit</th><th>Qty</th><th>Cost / unit</th><th className="text-right">Total</th><th /></tr></thead>
              <tbody>
                {items.map((i, idx) => (
                  <tr key={idx} className="border-t border-slate-100">
                    <td className="py-1.5">{i.product.name}</td>
                    <td><Select value={i.unit} className="w-32" onChange={(e) => {
                      const u = i.product.units.find((x) => x.id === Number(e.target.value));
                      setItem(idx, { unit: e.target.value, unit_cost: (Number(i.product.cost_price) * (u ? Number(u.factor) : 1)).toFixed(2) });
                    }} options={[{ value: "", label: i.product.unit_abbr }, ...i.product.units.map((u) => ({ value: u.id, label: `${u.name} (${qty(u.factor)})` }))]} /></td>
                    <td><Input type="number" className="w-24" value={i.quantity} onChange={(e) => setItem(idx, { quantity: e.target.value })} /></td>
                    <td><Input type="number" className="w-28" value={i.unit_cost} onChange={(e) => setItem(idx, { unit_cost: e.target.value })} /></td>
                    <td className="tabular text-right">{num(Number(i.quantity) * Number(i.unit_cost))}</td>
                    <td><button onClick={() => setItems(items.filter((_, j) => j !== idx))} className="px-2 text-rose-500" aria-label="Remove line"><Trash2 className="h-4 w-4" /></button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="text-right text-base font-semibold">Total: {money(total)}</div>
        <Field label="Notes for the supplier"><Textarea value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} rows={2} /></Field>
      </div>
    </Modal>
  );
}

function PODetail({ order, onClose }) {
  const { can, business } = useAuth();
  const [po, setPo] = useState(order);
  const [tab, setTab] = useState("items");
  const [mode, setMode] = useState(null); // receive | return | close | pay
  const [lines, setLines] = useState({});
  const [extra, setExtra] = useState({});
  const [busy, setBusy] = useState(false);
  const receipts = useApi(`/purchase-orders/${po.id}/receipts/`);
  const refresh = async () => { setPo(await api(`/purchase-orders/${po.id}/`)); receipts.reload(); };
  useEffect(() => { refresh(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const run = async (fn, ok) => {
    setBusy(true);
    try { await fn(); if (ok) toast(ok); setMode(null); await refresh(); } catch (err) { toast(err.message, "red"); } finally { setBusy(false); }
  };
  const act = (path, body, ok) => run(() => api(`/purchase-orders/${po.id}/${path}/`, { method: "POST", body }), ok);

  const startReceive = () => {
    setLines(Object.fromEntries(po.items.map((i) => [i.id, { quantity: i.pending_quantity, unit_cost: i.unit_cost, batch_number: "", expiry_date: "" }])));
    setExtra({ supplier_invoice_number: "", supplier_invoice_date: "", additional_costs: "", note: "", payment_amount: "", payment_method: "cash", payment_reference: "" });
    setMode("receive");
  };
  const setLine = (id, patch) => setLines({ ...lines, [id]: { ...lines[id], ...patch } });

  const receiveValue = po.items.reduce((s, i) => s + Number(lines[i.id]?.quantity || 0) * Number(lines[i.id]?.unit_cost || 0), 0) + Number(extra.additional_costs || 0);
  const submitReceive = () => act("receive", {
    ...extra, additional_costs: extra.additional_costs || 0, supplier_invoice_date: extra.supplier_invoice_date || null, payment_amount: extra.payment_amount || 0,
    lines: po.items.map((i) => ({ item: i.id, quantity: lines[i.id]?.quantity || 0, unit_cost: lines[i.id]?.unit_cost || null,
      batch_number: lines[i.id]?.batch_number || "", expiry_date: lines[i.id]?.expiry_date || null,
      serials: (lines[i.id]?.serials || "").split(/\s+/).filter(Boolean) })),
  }, "Stock received and inventory updated");
  const submitReturn = () => act("return", { reason: extra.reason,
    lines: Object.entries(lines).filter(([, l]) => Number(l.quantity) > 0).map(([item, l]) => ({ item, quantity: l.quantity })) }, "Goods returned to supplier");
  const submitPay = () => run(() => api(`/suppliers/${po.supplier}/pay/`, { method: "POST",
    body: { amount: extra.amount, method: extra.method, reference: extra.reference, purchase_order: po.id } }), "Payment recorded");

  const manage = can("purchases.manage");
  const canPay = can("payments.manage");
  const open = ["ordered", "partial"].includes(po.status);
  const shortItems = po.items.filter((i) => Number(i.received_quantity) < Number(i.quantity));

  const footer = !mode && <>
    {manage && ["draft", "ordered"].includes(po.status) && <Button variant="ghost" className="mr-auto" onClick={() => window.confirm("Cancel this order?") && act("cancel", undefined, "Order cancelled")}>Cancel order</Button>}
    {manage && po.status === "partial" && <Button variant="ghost" className="mr-auto" onClick={() => { setExtra({ reason: "" }); setMode("close"); }}>Close short</Button>}
    <Button variant="secondary" onClick={() => download(`/documents/purchase-order/${po.id}/`, {}, `${po.number}.pdf`)}><FileDown className="h-4 w-4" />PDF</Button>
    {canPay && Number(po.balance) > 0 && <Button variant="secondary" onClick={() => { setExtra({ amount: po.balance, method: "mpesa", reference: "" }); setMode("pay"); }}>Pay supplier</Button>}
    {manage && po.status === "draft" && <Button variant="secondary" onClick={() => act("submit", undefined, "Order submitted")}>Submit to supplier</Button>}
    {manage && ["partial", "received", "closed"].includes(po.status) && <Button variant="secondary" onClick={() => { setLines({}); setExtra({ reason: "" }); setMode("return"); }}>Return goods</Button>}
    {manage && ["draft", "ordered", "partial"].includes(po.status) && <Button onClick={startReceive}>Receive stock</Button>}
  </>;

  return (
    <Modal open onClose={onClose} title={`${po.number} · ${po.supplier_name}`} size="xl" footer={footer}>
      <div className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-1 text-sm">
        <StatusBadge status={po.status} />
        {po.is_overdue && <Badge color="red">overdue since {date(po.expected_date)}</Badge>}
        <span>Ordered <b className="tabular">{money(po.total_ordered)}</b></span>
        <span>Received <b className="tabular">{money(po.total_received)}</b></span>
        {Number(po.returned_total) > 0 && <span>Returned <b className="tabular">{money(po.returned_total)}</b></span>}
        <span>Paid <b className="tabular">{money(po.amount_paid)}</b></span>
        <span className={Number(po.balance) > 0 ? "font-semibold text-rose-600" : "font-semibold"}>Balance {money(po.balance)}</span>
      </div>
      {po.closed_reason && <Alert tone="amber">Closed short: {po.closed_reason}</Alert>}

      {!mode && <Tabs value={tab} onChange={setTab} tabs={[{ value: "items", label: "Ordered vs received" }, { value: "deliveries", label: `Deliveries (${receipts.data?.length ?? 0})` }]} />}

      {(mode || tab === "items") && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="border-b text-left text-sm text-slate-600">
              <th className="py-1.5">Product</th><th className="text-right">Ordered</th><th className="text-right">Received</th><th className="text-right">Outstanding</th><th className="text-right">Returned</th><th className="text-right">Order cost</th>
              {mode === "receive" && <><th className="pl-3">Receive now</th><th>Invoice cost</th><th>Batch</th><th>Expiry</th></>}
              {mode === "return" && <th className="pl-3">Return qty</th>}
            </tr></thead>
            <tbody>
              {po.items.map((i) => {
                const outstanding = Math.max(0, Number(i.quantity) - Number(i.received_quantity));
                const now = Number(lines[i.id]?.quantity || 0);
                const priceChanged = mode === "receive" && lines[i.id]?.unit_cost !== undefined && Number(lines[i.id].unit_cost) !== Number(i.unit_cost);
                return (
                  <tr key={i.id} className="border-b border-slate-100">
                    <td className="py-2">{i.product_name} <span className="text-xs text-slate-400">({i.unit_name})</span></td>
                    <td className="tabular text-right">{qty(i.quantity)}</td>
                    <td className={`tabular text-right ${outstanding > 0 ? "text-amber-700" : "text-emerald-700"}`}>{qty(i.received_quantity)}</td>
                    <td className="tabular text-right">{outstanding > 0 ? qty(outstanding) : "—"}</td>
                    <td className="tabular text-right">{Number(i.returned_quantity) ? qty(i.returned_quantity) : "—"}</td>
                    <td className="tabular text-right">{num(i.unit_cost)}</td>
                    {mode === "receive" && <>
                      <td className="pl-3">
                        <Input type="number" className="w-24" value={lines[i.id]?.quantity ?? ""} onChange={(e) => setLine(i.id, { quantity: e.target.value })} />
                        {now > 0 && now < outstanding && <div className="text-xs text-amber-700">short {qty(outstanding - now)}</div>}
                        {now > outstanding && <div className="text-xs text-rose-600">over by {qty(now - outstanding)}</div>}
                      </td>
                      <td>
                        <Input type="number" className="w-28" value={lines[i.id]?.unit_cost ?? ""} onChange={(e) => setLine(i.id, { unit_cost: e.target.value })} />
                        {priceChanged && <div className="text-xs text-amber-700">ordered at {num(i.unit_cost)}</div>}
                      </td>
                      {i.track_serials ? (
                        <td colSpan={2}>
                          <Textarea rows={2} className="w-60 font-mono text-xs" placeholder="Serial / IMEI, one per line" value={lines[i.id]?.serials || ""}
                            onChange={(e) => setLine(i.id, { serials: e.target.value })} />
                          <div className="text-xs text-slate-500">{(lines[i.id]?.serials || "").split(/\s+/).filter(Boolean).length} of {qty(Number(lines[i.id]?.quantity || 0) * Number(i.factor || 1))}</div>
                        </td>
                      ) : <>
                        <td><Input className="w-24" value={lines[i.id]?.batch_number || ""} onChange={(e) => setLine(i.id, { batch_number: e.target.value })} /></td>
                        <td><Input type="date" className="w-36" value={lines[i.id]?.expiry_date || ""} onChange={(e) => setLine(i.id, { expiry_date: e.target.value })} /></td>
                      </>}
                    </>}
                    {mode === "return" && <td className="pl-3"><Input type="number" className="w-24" value={lines[i.id]?.quantity ?? ""} onChange={(e) => setLine(i.id, { quantity: e.target.value })} /></td>}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {!mode && tab === "deliveries" && (
        <div className="space-y-3">
          {(receipts.data || []).length === 0 && <p className="py-6 text-center text-sm text-slate-500">Nothing received yet. Use Receive stock when the goods arrive.</p>}
          {(receipts.data || []).map((g) => (
            <div key={g.id} className="rounded-lg border border-slate-200 p-3">
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
                <b>{g.number}</b><span className="text-slate-500">{dateTime(g.created_at)} · {g.received_by_name}</span>
                {g.supplier_invoice_number && <span>Invoice {g.supplier_invoice_number}{g.supplier_invoice_date && ` of ${date(g.supplier_invoice_date)}`}</span>}
                {Number(g.additional_costs) > 0 && <span>Transport/extra {money(g.additional_costs)}</span>}
                <span className="ml-auto font-semibold tabular">{money(g.total)}</span>
              </div>
              <ul className="mt-2 text-sm text-slate-600">
                {g.items.map((it, k) => (
                  <li key={k} className="flex justify-between gap-3 border-t border-slate-100 py-1">
                    <span>{it.product_name} · {qty(it.quantity)} {it.unit_name}{it.batch_number && ` · batch ${it.batch_number}`}{it.expiry_date && ` · exp ${date(it.expiry_date)}`}</span>
                    <span className="tabular">@ {num(it.unit_cost)}{Number(it.unit_cost) !== Number(it.ordered_cost) && <span className="ml-1 text-amber-700">(ordered {num(it.ordered_cost)})</span>}</span>
                  </li>
                ))}
              </ul>
              {g.note && <p className="mt-1 text-xs text-slate-500">{g.note}</p>}
            </div>
          ))}
        </div>
      )}

      {mode === "receive" && (
        <div className="mt-4 space-y-3 rounded-lg bg-slate-50 p-3">
          <div className="grid gap-3 sm:grid-cols-4">
            <Field label="Supplier invoice no."><Input value={extra.supplier_invoice_number} onChange={(e) => setExtra({ ...extra, supplier_invoice_number: e.target.value })} /></Field>
            <Field label="Invoice date"><Input type="date" value={extra.supplier_invoice_date} onChange={(e) => setExtra({ ...extra, supplier_invoice_date: e.target.value })} /></Field>
            <Field label="Transport / extra costs" hint="Spread into product cost"><Input type="number" value={extra.additional_costs} onChange={(e) => setExtra({ ...extra, additional_costs: e.target.value })} /></Field>
            <Field label="Note"><Input value={extra.note} onChange={(e) => setExtra({ ...extra, note: e.target.value })} placeholder="e.g. 2 cartons dented" /></Field>
          </div>
          {canPay && (
            <div className="grid gap-3 sm:grid-cols-4">
              <Field label="Pay now (optional)" hint="Leave blank to owe the supplier"><Input type="number" value={extra.payment_amount} onChange={(e) => setExtra({ ...extra, payment_amount: e.target.value })} placeholder={receiveValue.toFixed(2)} /></Field>
              <Field label="Paid by"><Select value={extra.payment_method} onChange={(e) => setExtra({ ...extra, payment_method: e.target.value })} options={[["cash", "Cash"], ["mpesa", "M-Pesa"], ["bank", "Bank transfer"], ["cheque", "Cheque"]].map(([value, label]) => ({ value, label }))} /></Field>
              <Field label="Reference"><Input value={extra.payment_reference} onChange={(e) => setExtra({ ...extra, payment_reference: e.target.value })} placeholder="M-Pesa code / cheque no." /></Field>
            </div>
          )}
          {shortItems.some((i) => Number(lines[i.id]?.quantity || 0) < Number(i.quantity) - Number(i.received_quantity)) && (
            <p className="flex items-center gap-2 text-sm text-amber-800"><AlertTriangle className="h-4 w-4" />Some lines are short. The order stays open for the rest; close it short later if it will not come.</p>
          )}
          <div className="flex flex-wrap items-center justify-end gap-3">
            <span className="mr-auto text-sm">This delivery: <b className="tabular">{money(receiveValue)}</b>{business?.vat_registered ? "" : ""}</span>
            <Button variant="secondary" onClick={() => setMode(null)}>Back</Button>
            <Button loading={busy} onClick={submitReceive}>Confirm receipt</Button>
          </div>
        </div>
      )}
      {mode === "return" && (
        <div className="mt-4 flex flex-wrap items-end gap-3">
          <Field label="Reason" className="flex-1"><Input value={extra.reason} onChange={(e) => setExtra({ ...extra, reason: e.target.value })} placeholder="Damaged, expired, wrong item…" /></Field>
          <Button variant="secondary" onClick={() => setMode(null)}>Back</Button><Button variant="danger" loading={busy} onClick={submitReturn} disabled={!extra.reason}>Return to supplier</Button>
        </div>
      )}
      {mode === "close" && (
        <div className="mt-4 space-y-3">
          <p className="text-sm text-slate-600">Closing stops expecting the outstanding quantities. What was received stays in stock and on the supplier's balance.</p>
          <div className="flex flex-wrap items-end gap-3">
            <Field label="Why will the rest not come?" className="flex-1"><Input value={extra.reason} onChange={(e) => setExtra({ ...extra, reason: e.target.value })} autoFocus /></Field>
            <Button variant="secondary" onClick={() => setMode(null)}>Back</Button>
            <Button loading={busy} disabled={!extra.reason} onClick={() => act("close", { reason: extra.reason }, "Order closed")}>Close order</Button>
          </div>
        </div>
      )}
      {mode === "pay" && (
        <div className="mt-4 flex flex-wrap items-end gap-3">
          <Field label="Amount"><Input type="number" value={extra.amount} onChange={(e) => setExtra({ ...extra, amount: e.target.value })} autoFocus /></Field>
          <Field label="Method"><Select value={extra.method} onChange={(e) => setExtra({ ...extra, method: e.target.value })} options={[["cash", "Cash"], ["mpesa", "M-Pesa"], ["bank", "Bank transfer"], ["cheque", "Cheque"]].map(([value, label]) => ({ value, label }))} /></Field>
          <Field label="Reference" className="flex-1"><Input value={extra.reference} onChange={(e) => setExtra({ ...extra, reference: e.target.value })} /></Field>
          <Button variant="secondary" onClick={() => setMode(null)}>Back</Button>
          <Button loading={busy} disabled={!(Number(extra.amount) > 0)} onClick={submitPay}>Record payment</Button>
        </div>
      )}
      {po.notes && <p className="mt-3 text-sm text-slate-500">{po.notes}</p>}
    </Modal>
  );
}

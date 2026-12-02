import { useEffect, useMemo, useState } from "react";
import { CheckCircle2, FileDown, Plus, Trash2, Truck } from "lucide-react";
import ProductPicker from "../components/ProductPicker";
import {
  Alert, Button, Card, Field, Input, Modal, PageHeader, Pager, Select, StatusBadge, Table, Tabs, Textarea, toast, useApi,
} from "../components/ui";
import { api, download, listAll } from "../lib/api";
import { useAuth } from "../lib/auth";
import { date, dateTime, money, num, PAYMENT_LABELS, qty } from "../lib/format";

const FILTERS = [
  { value: "open", label: "To deliver" },
  { value: "draft", label: "Drafts" },
  { value: "fulfilled", label: "Fully delivered" },
  { value: "closed", label: "Closed short" },
  { value: "cancelled", label: "Cancelled" },
  { value: "", label: "All orders" },
];

export default function Orders() {
  const { can } = useAuth();
  const [tab, setTab] = useState("orders");
  const [filter, setFilter] = useState("open");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const params = { page, search, ...(filter === "open" ? { open: 1 } : filter ? { status: filter } : {}) };
  const { data, loading, reload } = useApi(tab === "orders" ? "/sales-orders/" : null, params);
  const [editing, setEditing] = useState(null);
  const [viewing, setViewing] = useState(null);

  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title="Wholesale orders" subtitle="Take orders, send proformas, deliver in parts and invoice each delivery."
        actions={can("orders.manage") && <Button onClick={() => setEditing({})}><Plus className="h-4 w-4" />New order</Button>} />
      <Tabs value={tab} onChange={setTab} tabs={[{ value: "orders", label: "Orders" }, { value: "deliveries", label: "Deliveries" }]} />
      {tab === "orders" ? (
        <Card bodyClass="p-0">
          <div className="flex flex-wrap gap-2 border-b border-slate-100 p-3">
            <Select value={filter} onChange={(e) => { setFilter(e.target.value); setPage(1); }} className="max-w-[200px]" options={FILTERS} />
            <Input value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} placeholder="Order no., customer or LPO" className="max-w-xs" />
          </div>
          <Table loading={loading} rows={data?.results} onRowClick={setViewing} empty="No orders here. Create one with New order, or convert a quotation from Sales." columns={[
            { key: "number", label: "Order" }, { key: "created_at", label: "Date", render: (r) => date(r.created_at) },
            { key: "customer_name", label: "Customer" }, { key: "customer_reference", label: "LPO" },
            { key: "delivery_date", label: "Deliver by", render: (r) => r.delivery_date ? date(r.delivery_date) : "—" },
            { key: "status", label: "Status", render: (r) => <StatusBadge status={r.status === "partial" ? "partial" : r.status} /> },
            { key: "total", label: "Order value", align: "right", render: (r) => money(r.total) },
            { key: "outstanding_total", label: "To deliver", align: "right", render: (r) => ["confirmed", "partial"].includes(r.status) ? money(r.outstanding_total) : "—" },
          ]} />
          <Pager data={data} page={page} setPage={setPage} />
        </Card>
      ) : <DeliveriesList />}
      {editing && <OrderForm order={editing} onClose={() => setEditing(null)} onSaved={(o) => { setEditing(null); reload(); setViewing(o); }} />}
      {viewing && <OrderDetail order={viewing} onClose={() => { setViewing(null); reload(); }} onEdit={(o) => { setViewing(null); setEditing(o); }} />}
    </div>
  );
}

function OrderForm({ order, onClose, onSaved }) {
  const [customers, setCustomers] = useState([]);
  const [f, setF] = useState({
    customer: order.customer || "", customer_reference: order.customer_reference || "", delivery_date: order.delivery_date || "",
    delivery_address: order.delivery_address || "", payment_terms_days: order.payment_terms_days ?? "", notes: order.notes || "",
  });
  const [items, setItems] = useState(() => (order.items || []).map((i) => ({
    product: { id: i.product, name: i.product_name, unit_abbr: i.unit_abbr, units: i.unit ? [{ id: i.unit, name: i.unit_name, factor: i.factor }] : [] },
    unit: i.unit || "", quantity: Number(i.quantity), unit_price: "", discount: "",
  })));
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { listAll("/customers/", { is_active: true }).then(setCustomers).catch(() => {}); }, []);

  const body = useMemo(() => ({
    ...f, delivery_date: f.delivery_date || null, payment_terms_days: f.payment_terms_days === "" ? null : Number(f.payment_terms_days),
    items: items.map((i) => ({ product: i.product.id, unit: i.unit || null, quantity: i.quantity || 0,
      unit_price: i.unit_price === "" ? null : i.unit_price, discount: i.discount || 0 })),
  }), [f, items]);

  useEffect(() => {
    if (!f.customer || !items.length || items.some((i) => !(Number(i.quantity) > 0))) { setPreview(null); return; }
    const t = setTimeout(() => {
      api("/sales-orders/preview/", { method: "POST", body }).then((p) => { setPreview(p); setError(""); }).catch((e) => setError(e.message));
    }, 250);
    return () => clearTimeout(t);
  }, [body, f.customer, items]);

  const setItem = (i, patch) => setItems(items.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const save = async () => {
    setBusy(true);
    setError("");
    try {
      const o = order.id ? await api(`/sales-orders/${order.id}/edit/`, { method: "PUT", body }) : await api("/sales-orders/", { method: "POST", body });
      toast(order.id ? "Order updated" : `Order ${o.number} saved as draft`);
      onSaved(o);
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  };
  const cust = customers.find((c) => String(c.id) === String(f.customer));

  return (
    <Modal open onClose={onClose} title={order.id ? `Edit ${order.number}` : "New wholesale order"} size="xl"
      footer={<Button loading={busy} onClick={save} disabled={!f.customer || !items.length}>Save draft</Button>}>
      <div className="space-y-3">
        <Alert>{error}</Alert>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Customer"><Select value={f.customer} onChange={(e) => {
            const c = customers.find((x) => String(x.id) === e.target.value);
            setF({ ...f, customer: e.target.value, delivery_address: f.delivery_address || c?.address || "", payment_terms_days: c ? c.payment_terms_days : "" });
          }} placeholder="Choose customer" options={customers.map((c) => ({ value: c.id, label: `${c.name}${c.category !== "retail" ? ` · ${c.category}` : ""}` }))} /></Field>
          <Field label="Customer's LPO / order no."><Input value={f.customer_reference} onChange={(e) => setF({ ...f, customer_reference: e.target.value })} /></Field>
          <Field label="Deliver by"><Input type="date" value={f.delivery_date} onChange={(e) => setF({ ...f, delivery_date: e.target.value })} /></Field>
          <Field label="Delivery address" className="sm:col-span-2"><Input value={f.delivery_address} onChange={(e) => setF({ ...f, delivery_address: e.target.value })} /></Field>
          <Field label="Payment terms (days)" hint="0 = pay on delivery"><Input type="number" min="0" value={f.payment_terms_days} onChange={(e) => setF({ ...f, payment_terms_days: e.target.value })} /></Field>
        </div>
        {cust && Number(cust.credit_limit) > 0 && (
          <p className="text-xs text-slate-500">{cust.name} owes {money(cust.balance)} of a {money(cust.credit_limit)} credit limit. Deliveries on credit must stay within it.</p>
        )}
        <ProductPicker onPick={(p) => setItems([...items, { product: p, unit: "", quantity: 1, unit_price: "", discount: "" }])} placeholder="Add product to the order…" />
        {items.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="text-left text-sm text-slate-600">
                <th className="py-1">Product</th><th>Unit</th><th>Qty</th><th>Price</th><th>Discount</th><th className="text-right">Amount</th><th />
              </tr></thead>
              <tbody>
                {items.map((i, idx) => {
                  const pl = preview?.lines?.[idx];
                  return (
                    <tr key={idx} className="border-t border-slate-100 align-top">
                      <td className="py-2">{i.product.name}{pl && <div className="text-xs text-slate-500">{pl.rule} price</div>}</td>
                      <td className="py-1"><Select value={i.unit} className="w-32" onChange={(e) => setItem(idx, { unit: e.target.value })}
                        options={[{ value: "", label: i.product.unit_abbr || "unit" }, ...(i.product.units || []).map((u) => ({ value: u.id, label: `${u.name} (${qty(u.factor)})` }))]} /></td>
                      <td className="py-1"><Input type="number" className="w-24" value={i.quantity} onChange={(e) => setItem(idx, { quantity: e.target.value })} /></td>
                      <td className="py-1"><Input type="number" className="w-28" value={i.unit_price} placeholder={pl ? num(pl.unit_price) : "auto"} onChange={(e) => setItem(idx, { unit_price: e.target.value })} /></td>
                      <td className="py-1"><Input type="number" className="w-24" value={i.discount} placeholder="0" onChange={(e) => setItem(idx, { discount: e.target.value })} /></td>
                      <td className="tabular py-2 text-right">{pl ? num(pl.line_total) : "—"}</td>
                      <td className="py-1"><button onClick={() => setItems(items.filter((_, j) => j !== idx))} className="px-2 py-2 text-rose-500" aria-label="Remove line"><Trash2 className="h-4 w-4" /></button></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {preview && (
          <div className="ml-auto max-w-xs space-y-1 text-sm">
            <div className="flex justify-between"><span>Subtotal</span><span className="tabular">{money(preview.totals.subtotal)}</span></div>
            {Number(preview.totals.discount_total) > 0 && <div className="flex justify-between"><span>Discounts</span><span className="tabular">−{money(preview.totals.discount_total)}</span></div>}
            {Number(preview.totals.tax_total) > 0 && <div className="flex justify-between"><span>VAT</span><span className="tabular">{money(preview.totals.tax_total)}</span></div>}
            <div className="flex justify-between border-t pt-1 text-base font-semibold"><span>Total</span><span className="tabular">{money(preview.totals.total)}</span></div>
          </div>
        )}
        <Field label="Notes (shown on the proforma)"><Textarea rows={2} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} /></Field>
      </div>
    </Modal>
  );
}

function OrderDetail({ order, onClose, onEdit }) {
  const { can, business } = useAuth();
  const [o, setO] = useState(order);
  const [tab, setTab] = useState("items");
  const [mode, setMode] = useState(null); // dispatch | close | cancel
  const [lines, setLines] = useState({});
  const [extra, setExtra] = useState({});
  const [busy, setBusy] = useState(false);
  const deliveries = useApi(`/sales-orders/${o.id}/deliveries/`);
  const avail = useApi(["confirmed", "partial"].includes(o.status) ? `/sales-orders/${o.id}/availability/` : null);
  const refresh = async () => { setO(await api(`/sales-orders/${o.id}/`)); deliveries.reload(); avail.reload?.(); };
  useEffect(() => { refresh(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const act = async (path, body, ok) => {
    setBusy(true);
    try { await api(`/sales-orders/${o.id}/${path}/`, { method: "POST", body }); toast(ok); setMode(null); await refresh(); }
    catch (err) { toast(err.message, "red"); } finally { setBusy(false); }
  };
  const startDispatch = () => {
    setLines(Object.fromEntries(o.items.map((i) => {
      const a = avail.data?.[i.id];
      const can = a ? Math.min(Number(i.outstanding_quantity), Math.max(0, Math.floor(Number(a.on_hand) * 1000) / 1000)) : Number(i.outstanding_quantity);
      return [i.id, can];
    })));
    setExtra({ driver: "", vehicle: "", notes: "", pay_method: "", pay_amount: "", pay_reference: "" });
    setMode("dispatch");
  };
  const dispatchValue = o.items.reduce((s, i) => s + (Number(lines[i.id] || 0) / Number(i.quantity)) * Number(i.line_total), 0);
  const dispatch = () => act("dispatch", {
    lines: Object.entries(lines).map(([item, quantity]) => ({ item, quantity: quantity || 0 })),
    driver: extra.driver, vehicle: extra.vehicle, notes: extra.notes,
    payments: extra.pay_method && Number(extra.pay_amount) > 0 ? [{ method: extra.pay_method, amount: extra.pay_amount, reference: extra.pay_reference }] : [],
  }, "Delivery dispatched and invoiced");

  const manage = can("orders.manage");
  const open = ["confirmed", "partial"].includes(o.status);
  const footer = !mode && <>
    {manage && ["draft", "confirmed"].includes(o.status) && <Button variant="ghost" className="mr-auto" onClick={() => { setExtra({ reason: "" }); setMode("cancel"); }}>Cancel order</Button>}
    {manage && o.status === "partial" && <Button variant="ghost" className="mr-auto" onClick={() => { setExtra({ reason: "" }); setMode("close"); }}>Close short</Button>}
    <Button variant="secondary" onClick={() => download(`/documents/proforma/${o.id}/`, {}, `proforma_${o.number}.pdf`)}><FileDown className="h-4 w-4" />Proforma</Button>
    {manage && o.status === "draft" && <Button variant="secondary" onClick={() => onEdit(o)}>Edit</Button>}
    {manage && o.status === "draft" && <Button loading={busy} onClick={() => act("confirm", undefined, "Order confirmed")}><CheckCircle2 className="h-4 w-4" />Confirm order</Button>}
    {can("orders.dispatch") && open && <Button onClick={startDispatch}><Truck className="h-4 w-4" />Dispatch delivery</Button>}
  </>;

  return (
    <Modal open onClose={onClose} title={`${o.number} · ${o.customer_name}`} size="xl" footer={footer}>
      <div className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-1 text-sm">
        <StatusBadge status={o.status} />
        {o.customer_reference && <span>LPO {o.customer_reference}</span>}
        {o.delivery_date && <span>Deliver by {date(o.delivery_date)}</span>}
        <span>Terms {o.payment_terms_days ? `${o.payment_terms_days} days` : "pay on delivery"}</span>
        <span>Order <b className="tabular">{money(o.total)}</b></span>
        <span>Delivered <b className="tabular">{money(o.delivered_total)}</b></span>
        {open && <span className="font-semibold">To deliver {money(o.outstanding_total)}</span>}
      </div>
      {o.closed_reason && <Alert tone="amber">{o.status === "cancelled" ? "Cancelled" : "Closed short"}: {o.closed_reason}</Alert>}
      {!mode && <Tabs value={tab} onChange={setTab} tabs={[{ value: "items", label: "Ordered vs delivered" }, { value: "deliveries", label: `Deliveries (${deliveries.data?.length ?? 0})` }]} />}

      {(mode === "dispatch" || (!mode && tab === "items")) && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="border-b text-left text-sm text-slate-600">
              <th className="py-1.5">Product</th><th className="text-right">Price</th><th className="text-right">Ordered</th><th className="text-right">Delivered</th><th className="text-right">Outstanding</th>
              {open && <th className="text-right">In stock</th>}
              {mode === "dispatch" && <th className="pl-3">Deliver now</th>}
            </tr></thead>
            <tbody>
              {o.items.map((i) => {
                const a = avail.data?.[i.id];
                const short = a && Number(a.short) > 0;
                return (
                  <tr key={i.id} className="border-b border-slate-100">
                    <td className="py-2">{i.product_name} <span className="text-xs text-slate-400">({i.unit_name})</span></td>
                    <td className="tabular text-right">{num(i.unit_price)}</td>
                    <td className="tabular text-right">{qty(i.quantity)}</td>
                    <td className="tabular text-right">{qty(i.delivered_quantity)}</td>
                    <td className={`tabular text-right ${Number(i.outstanding_quantity) > 0 ? "text-amber-700" : "text-emerald-700"}`}>{Number(i.outstanding_quantity) > 0 ? qty(i.outstanding_quantity) : "done"}</td>
                    {open && <td className={`tabular text-right ${short ? "text-rose-600" : ""}`}>{a ? qty(a.on_hand) : "…"}{short && <div className="text-xs">short {qty(a.short)}</div>}</td>}
                    {mode === "dispatch" && <td className="pl-3"><Input type="number" className="w-24" value={lines[i.id] ?? ""} disabled={Number(i.outstanding_quantity) <= 0}
                      onChange={(e) => setLines({ ...lines, [i.id]: e.target.value })} /></td>}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {!mode && tab === "deliveries" && <DeliveryCards rows={deliveries.data} onChanged={refresh} />}

      {mode === "dispatch" && (
        <div className="mt-4 space-y-3 rounded-lg bg-slate-50 p-3">
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Driver"><Input value={extra.driver} onChange={(e) => setExtra({ ...extra, driver: e.target.value })} /></Field>
            <Field label="Vehicle"><Input value={extra.vehicle} onChange={(e) => setExtra({ ...extra, vehicle: e.target.value.toUpperCase() })} placeholder="KDA 123A" /></Field>
            <Field label="Note"><Input value={extra.notes} onChange={(e) => setExtra({ ...extra, notes: e.target.value })} /></Field>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Paid on delivery (optional)"><Select value={extra.pay_method} onChange={(e) => setExtra({ ...extra, pay_method: e.target.value, pay_amount: e.target.value ? dispatchValue.toFixed(2) : "" })}
              placeholder="Nothing now: on account" options={(business?.payment_methods || ["cash", "mpesa"]).filter((m) => m !== "credit").map((m) => ({ value: m, label: PAYMENT_LABELS[m] || m }))} /></Field>
            {extra.pay_method && <Field label="Amount"><Input type="number" value={extra.pay_amount} onChange={(e) => setExtra({ ...extra, pay_amount: e.target.value })} /></Field>}
            {extra.pay_method && extra.pay_method !== "cash" && <Field label={extra.pay_method === "mpesa" ? "M-Pesa code" : "Reference"}><Input value={extra.pay_reference} onChange={(e) => setExtra({ ...extra, pay_reference: e.target.value.toUpperCase() })} /></Field>}
          </div>
          <div className="flex flex-wrap items-center justify-end gap-3">
            <span className="mr-auto text-sm">This delivery will be invoiced at <b className="tabular">{money(dispatchValue)}</b>{o.payment_terms_days ? `, due in ${o.payment_terms_days} days` : ""}.</span>
            <Button variant="secondary" onClick={() => setMode(null)}>Back</Button>
            <Button loading={busy} onClick={dispatch} disabled={!(dispatchValue > 0)}>Dispatch and invoice</Button>
          </div>
        </div>
      )}
      {(mode === "close" || mode === "cancel") && (
        <div className="mt-4 flex flex-wrap items-end gap-3">
          <Field label={mode === "close" ? "Why will the rest not be delivered?" : "Reason for cancelling"} className="flex-1"><Input value={extra.reason} onChange={(e) => setExtra({ ...extra, reason: e.target.value })} autoFocus /></Field>
          <Button variant="secondary" onClick={() => setMode(null)}>Back</Button>
          <Button variant="danger" loading={busy} disabled={mode === "close" && !extra.reason} onClick={() => act(mode, { reason: extra.reason }, mode === "close" ? "Order closed" : "Order cancelled")}>
            {mode === "close" ? "Close order" : "Cancel order"}
          </Button>
        </div>
      )}
      {o.notes && <p className="mt-3 text-sm text-slate-500">{o.notes}</p>}
    </Modal>
  );
}

function DeliveryCards({ rows, onChanged }) {
  const { can } = useAuth();
  const [signing, setSigning] = useState(null);
  const [name, setName] = useState("");
  if (!rows) return null;
  if (!rows.length) return <p className="py-6 text-center text-sm text-slate-500">Nothing delivered yet. Use Dispatch delivery when goods leave the store.</p>;
  const markDelivered = async (d) => {
    try { await api(`/deliveries/${d.id}/delivered/`, { method: "POST", body: { received_by_name: name } }); toast("Marked as delivered"); setSigning(null); onChanged?.(); }
    catch (err) { toast(err.message, "red"); }
  };
  return (
    <div className="space-y-3">
      {rows.map((d) => (
        <div key={d.id} className="rounded-lg border border-slate-200 p-3">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
            <b>{d.number}</b><StatusBadge status={d.status} />
            <span className="text-slate-500">{dateTime(d.dispatched_at)} · {d.dispatched_by_name}</span>
            {(d.driver || d.vehicle) && <span>{[d.driver, d.vehicle].filter(Boolean).join(" · ")}</span>}
            <span>Invoice {d.invoice_number} · {money(d.invoice_total)}{Number(d.invoice_balance) > 0 && <span className="text-rose-600"> ({money(d.invoice_balance)} unpaid)</span>}</span>
          </div>
          <ul className="mt-2 text-sm text-slate-600">
            {d.items.map((it) => <li key={it.id}>{it.product_name} · {qty(it.quantity)} {it.unit_name}</li>)}
          </ul>
          {d.status === "delivered" && <p className="mt-1 text-xs text-slate-500">Delivered {dateTime(d.delivered_at)}{d.received_by_name && `, signed by ${d.received_by_name}`}</p>}
          <div className="mt-2 flex flex-wrap gap-2">
            <Button size="sm" variant="secondary" onClick={() => download(`/documents/delivery-note/${d.id}/`, {}, `${d.number}.pdf`)}><FileDown className="h-4 w-4" />Delivery note</Button>
            <Button size="sm" variant="secondary" onClick={() => download(`/documents/invoice/${d.invoice}/`, {}, `${d.invoice_number}.pdf`)}><FileDown className="h-4 w-4" />Invoice</Button>
            {can("orders.dispatch") && d.status === "dispatched" && (signing === d.id ? (
              <span className="flex items-center gap-2">
                <Input className="w-56" placeholder="Who signed for it?" value={name} onChange={(e) => setName(e.target.value)} autoFocus />
                <Button size="sm" onClick={() => markDelivered(d)}>Confirm delivered</Button>
              </span>
            ) : <Button size="sm" onClick={() => { setSigning(d.id); setName(""); }}>Mark delivered</Button>)}
          </div>
        </div>
      ))}
    </div>
  );
}

function DeliveriesList() {
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const { data, loading, reload } = useApi("/deliveries/", { page, status });
  const [open, setOpen] = useState(null);
  return (
    <Card bodyClass="p-0">
      <div className="border-b border-slate-100 p-3">
        <Select value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }} className="max-w-[200px]"
          options={[{ value: "", label: "All deliveries" }, { value: "dispatched", label: "On the road" }, { value: "delivered", label: "Delivered" }]} />
      </div>
      <Table loading={loading} rows={data?.results} onRowClick={setOpen} empty="No deliveries yet." columns={[
        { key: "number", label: "Delivery" }, { key: "dispatched_at", label: "Dispatched", render: (r) => dateTime(r.dispatched_at) },
        { key: "order_number", label: "Order" }, { key: "customer_name", label: "Customer" },
        { key: "driver", label: "Driver / vehicle", render: (r) => [r.driver, r.vehicle].filter(Boolean).join(" · ") || "—" },
        { key: "status", label: "Status", render: (r) => <StatusBadge status={r.status} /> },
        { key: "invoice_number", label: "Invoice" },
        { key: "invoice_total", label: "Value", align: "right", render: (r) => money(r.invoice_total) },
      ]} />
      <Pager data={data} page={page} setPage={setPage} />
      {open && (
        <Modal open onClose={() => setOpen(null)} title={`${open.number} · ${open.customer_name}`} size="lg">
          <DeliveryCards rows={[open]} onChanged={async () => { reload(); setOpen(await api(`/deliveries/${open.id}/`)); }} />
        </Modal>
      )}
    </Card>
  );
}

export function ConvertQuotationButton({ sale, onDone }) {
  const [busy, setBusy] = useState(false);
  if (sale.status !== "quotation" || !sale.customer) return null;
  return (
    <Button variant="secondary" loading={busy} onClick={async () => {
      setBusy(true);
      try { const o = await api("/sales-orders/from-quotation/", { method: "POST", body: { quotation: sale.id } }); toast(`Order ${o.number} created from ${sale.number}`); onDone?.(o); }
      catch (err) { toast(err.message, "red"); } finally { setBusy(false); }
    }}>Convert to order</Button>
  );
}


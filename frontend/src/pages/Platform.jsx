import { useState } from "react";
import { LogOut } from "lucide-react";
import { Alert, Badge, Button, Card, Field, Input, Modal, Select, Table, Tabs, toast, useApi } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { date, dateTime, money } from "../lib/format";

const STATUS_COLOR = { trial: "blue", active: "green", past_due: "amber", expired: "red", suspended: "red" };

/** Ciron's own console: every shop, subscriptions, payments to Ciron and website enquiries. */
export default function Platform() {
  const { user, logout } = useAuth();
  const [tab, setTab] = useState("shops");
  const stats = useApi("/platform/stats/");
  const s = stats.data;
  return (
    <div className="min-h-full bg-slate-100">
      <header className="flex h-14 items-center gap-3 bg-slate-900 px-4 text-white">
        <img src="/brand/ciron-logo-horizontal-reversed.svg" alt="Ciron" className="h-6" />
        <span className="rounded bg-white/10 px-2 py-0.5 text-xs">Platform console</span>
        <span className="ml-auto text-sm text-slate-300">{user?.username}</span>
        <button onClick={logout} className="rounded p-2 hover:bg-white/10" aria-label="Sign out"><LogOut className="h-4 w-4" /></button>
      </header>
      <div className="mx-auto max-w-7xl p-4 sm:p-6">
        {s && (
          <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-6">
            {[["Shops", s.businesses], ["New in 30 days", s.signups_30d], ["Paying", (s.by_status.active || 0) + (s.by_status.past_due || 0)],
              ["On trial", s.by_status.trial || 0], ["Monthly recurring", money(s.mrr)], ["Open enquiries", s.open_enquiries]].map(([l, v]) => (
              <div key={l} className="rounded-xl border border-slate-200 bg-white p-4"><div className="text-xs text-slate-500">{l}</div><div className="mt-1 text-xl font-semibold tabular-nums">{v}</div></div>
            ))}
          </div>
        )}
        <Tabs value={tab} onChange={setTab} tabs={[{ value: "shops", label: "Shops" }, { value: "payments", label: "Payments" }, { value: "enquiries", label: "Website enquiries" }]} />
        {tab === "shops" && <Shops onChanged={stats.reload} />}
        {tab === "payments" && <Payments />}
        {tab === "enquiries" && <Enquiries onChanged={stats.reload} />}
      </div>
    </div>
  );
}

function Shops({ onChanged }) {
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const { data, loading, reload } = useApi("/platform/businesses/", { search, status });
  const [open, setOpen] = useState(null);
  return (
    <Card bodyClass="p-0">
      <div className="flex flex-wrap gap-2 border-b border-slate-100 p-3">
        <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Shop name, address, phone or email" className="max-w-xs" />
        <Select value={status} onChange={(e) => setStatus(e.target.value)} className="max-w-[180px]"
          options={[{ value: "", label: "Any status" }, ...Object.keys(STATUS_COLOR).map((s) => ({ value: s, label: s.replace("_", " ") }))]} />
      </div>
      <Table loading={loading} rows={data?.results} onRowClick={setOpen} columns={[
        { key: "name", label: "Shop", render: (r) => <div><div className="font-medium">{r.name}</div><div className="font-mono text-xs text-slate-400">{r.subdomain}</div></div> },
        { key: "phone", label: "Contact", render: (r) => <div className="text-xs">{r.phone}<div className="text-slate-400">{r.email}</div></div> },
        { key: "plan", label: "Plan" },
        { key: "status", label: "Status", render: (r) => <Badge color={STATUS_COLOR[r.status] || "slate"}>{r.status.replace("_", " ")}</Badge> },
        { key: "until", label: "Trial / paid until", render: (r) => date(r.paid_until || r.trial_ends) },
        { key: "users", label: "Staff", align: "right" },
        { key: "last_sale", label: "Last sale", render: (r) => r.last_sale ? dateTime(r.last_sale) : "never" },
        { key: "created_at", label: "Joined", render: (r) => date(r.created_at) },
      ]} />
      {open && <ShopActions shop={open} plans={data.plans} onClose={() => setOpen(null)} onDone={() => { reload(); onChanged(); setOpen(null); }} />}
    </Card>
  );
}

function ShopActions({ shop, plans, onClose, onDone }) {
  const [f, setF] = useState({ amount: "", method: "mpesa", reference: "", months: "", plan: shop.plan_code || "", days: "7", reason: "" });
  const [error, setError] = useState("");
  const run = async (op, body) => {
    setError("");
    try { await api(`/platform/businesses/${shop.id}/${op}/`, { method: "POST", body }); toast("Done"); onDone(); }
    catch (err) { setError(err.message); }
  };
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  return (
    <Modal open onClose={onClose} title={`${shop.name} · ${shop.subdomain}`} size="lg">
      <div className="space-y-5">
        <Alert>{error}</Alert>
        <section>
          <h3 className="mb-2 text-sm font-semibold">Record a payment</h3>
          <div className="grid gap-2 sm:grid-cols-5">
            <Field label="Amount (KSh)"><Input type="number" value={f.amount} onChange={set("amount")} /></Field>
            <Field label="Method"><Select value={f.method} onChange={set("method")} options={["mpesa", "bank", "card", "cash", "waiver"].map((m) => ({ value: m, label: m }))} /></Field>
            <Field label="Reference"><Input value={f.reference} onChange={set("reference")} /></Field>
            <Field label="Months" hint="Blank = from amount"><Input type="number" value={f.months} onChange={set("months")} /></Field>
            <Field label="Plan"><Select value={f.plan} onChange={set("plan")} options={plans.map((p) => ({ value: p.code, label: p.name }))} /></Field>
          </div>
          <Button className="mt-2" onClick={() => run("record-payment", { amount: f.amount, method: f.method, reference: f.reference, months: f.months || undefined, plan: f.plan })} disabled={!f.amount}>Record payment</Button>
        </section>
        <section className="flex flex-wrap items-end gap-2">
          <Field label="Change plan"><Select value={f.plan} onChange={set("plan")} options={plans.map((p) => ({ value: p.code, label: p.name }))} /></Field>
          <Button variant="secondary" onClick={() => run("set-plan", { plan: f.plan })}>Set plan</Button>
          <Field label="Extend trial (days)"><Input type="number" value={f.days} onChange={set("days")} className="w-24" /></Field>
          <Button variant="secondary" onClick={() => run("extend-trial", { days: f.days })}>Extend trial</Button>
        </section>
        <section className="flex flex-wrap items-end gap-2 border-t border-slate-100 pt-4">
          {shop.status === "suspended" ? <Button onClick={() => run("activate", {})}>Re-activate shop</Button> : <>
            <Field label="Suspend reason" className="flex-1"><Input value={f.reason} onChange={set("reason")} /></Field>
            <Button variant="danger" disabled={!f.reason} onClick={() => run("suspend", { reason: f.reason })}>Suspend shop</Button>
          </>}
        </section>
      </div>
    </Modal>
  );
}

function Payments() {
  const { data, loading } = useApi("/platform/payments/");
  return (
    <Card bodyClass="p-0">
      <Table loading={loading} rows={data} empty="No payments yet." columns={[
        { key: "created_at", label: "Date", render: (r) => dateTime(r.created_at) }, { key: "business_name", label: "Shop" },
        { key: "plan_name", label: "Plan" }, { key: "method", label: "Method" },
        { key: "reference", label: "Reference", render: (r) => <span className="font-mono">{r.reference || "—"}</span> },
        { key: "period", label: "Covers", render: (r) => `${date(r.period_start)} – ${date(r.period_end)}` },
        { key: "amount", label: "Amount", align: "right", render: (r) => money(r.amount) },
      ]} />
    </Card>
  );
}

function Enquiries({ onChanged }) {
  const [openOnly, setOpenOnly] = useState(true);
  const { data, loading, reload } = useApi("/platform/enquiries/", { open: openOnly ? 1 : "" });
  const mark = async (m) => { await api("/platform/enquiries/", { method: "POST", body: { id: m.id, handled: !m.handled } }); reload(); onChanged(); };
  return (
    <Card bodyClass="p-0" actions={<label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={openOnly} onChange={(e) => setOpenOnly(e.target.checked)} />Open only</label>}>
      <Table loading={loading} rows={data} empty="No enquiries." columns={[
        { key: "created_at", label: "When", render: (r) => dateTime(r.created_at) },
        { key: "name", label: "From", render: (r) => <div><div className="font-medium">{r.name}</div><div className="text-xs text-slate-500">{r.business_name}</div></div> },
        { key: "contact", label: "Contact", render: (r) => <div className="text-xs">{r.phone}<div>{r.email}</div></div> },
        { key: "topic", label: "Topic" },
        { key: "message", label: "Message", className: "max-w-md whitespace-pre-line text-sm text-slate-600" },
        { key: "handled", label: "", render: (r) => <Button size="sm" variant="secondary" onClick={() => mark(r)}>{r.handled ? "Reopen" : "Mark handled"}</Button> },
      ]} />
    </Card>
  );
}

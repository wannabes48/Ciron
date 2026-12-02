import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Plus } from "lucide-react";
import { Alert, Badge, Button, Card, Checkbox, Field, Input, Modal, PageHeader, Select, Table, Tabs, Textarea, toast, useApi } from "../components/ui";
import { api, download } from "../lib/api";
import { useAuth } from "../lib/auth";
import { PAYMENT_LABELS } from "../lib/format";

export default function Settings() {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") || "business";
  const setTab = (t) => setParams({ tab: t });
  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader title="Settings" subtitle="Configure Ciron for your business." />
      <Tabs value={tab} onChange={setTab} tabs={[{ value: "business", label: "Business profile" }, { value: "tax", label: "Tax & sales" }, { value: "receipt", label: "Receipts" }, { value: "branches", label: "Branches" }, { value: "mpesa", label: "M-Pesa" }, { value: "etims", label: "KRA eTIMS" }, { value: "alerts", label: "Alerts" }, { value: "billing", label: "Billing" }, { value: "data", label: "Backup" }]} />
      {tab === "branches" ? <Branches /> : tab === "mpesa" ? <MpesaSettings /> : tab === "etims" ? <EtimsSettings />
        : tab === "alerts" ? <AlertSettings /> : tab === "billing" ? <BillingSettings /> : tab === "data" ? <BackupSettings /> : <BusinessForm section={tab} />}
    </div>
  );
}

function BusinessForm({ section }) {
  const { setBusiness } = useAuth();
  const { data } = useApi("/settings/");
  const [f, setF] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (data) setF({ ...data, enabled_payment_methods: data.payment_methods }); }, [data]);
  if (!f) return null;
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const save = async () => {
    setBusy(true);
    setError("");
    const body = { ...f };
    delete body.logo;
    try {
      const saved = await api("/settings/", { method: "PATCH", body });
      setBusiness(saved);
      toast("Settings saved");
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  };
  const uploadLogo = async (file) => {
    const fd = new FormData();
    fd.append("logo", file);
    try { setBusiness(await api("/settings/", { method: "PATCH", body: fd })); toast("Logo updated"); } catch (err) { toast(err.message, "red"); }
  };
  const togglePM = (m) => setF({ ...f, enabled_payment_methods: f.enabled_payment_methods.includes(m) ? f.enabled_payment_methods.filter((x) => x !== m) : [...f.enabled_payment_methods, m] });

  return (
    <Card>
      <div className="space-y-4">
        <Alert>{error}</Alert>
        {section === "business" && (
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Business name"><Input value={f.name} onChange={set("name")} /></Field>
            <Field label="Shop address" hint="Contact support to change"><Input value={`${f.subdomain}.ciron`} disabled /></Field>
            <Field label="Phone"><Input value={f.phone} onChange={set("phone")} /></Field>
            <Field label="Email"><Input value={f.email} onChange={set("email")} /></Field>
            <Field label="Physical address / location" className="sm:col-span-2"><Input value={f.address} onChange={set("address")} /></Field>
            <Field label="KRA PIN"><Input value={f.kra_pin} onChange={set("kra_pin")} placeholder="P051234567X" /></Field>
            <Field label="Currency"><Input value={f.currency} disabled /></Field>
            <Field label="Logo">
              <div className="flex items-center gap-3">{f.logo && <img src={f.logo} alt="" className="h-12 w-12 rounded object-contain" />}
                <input type="file" accept="image/*" onChange={(e) => e.target.files[0] && uploadLogo(e.target.files[0])} className="text-sm" /></div>
            </Field>
          </div>
        )}
        {section === "tax" && (
          <div className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-2 pt-5">
                <Checkbox label="Registered for VAT" checked={f.vat_registered} onChange={set("vat_registered")} />
                <Checkbox label="Selling prices include VAT" checked={f.prices_include_vat} onChange={set("prices_include_vat")} />
              </div>
              <Field label="VAT rate (%)"><Input type="number" value={f.vat_rate} onChange={set("vat_rate")} disabled={!f.vat_registered} /></Field>
            </div>
            <Checkbox label="Allow selling when stock shows zero (negative stock)" checked={f.allow_negative_stock} onChange={set("allow_negative_stock")} />
            <Field label="Loyalty points earned per KSh 100 spent" hint="0 turns loyalty off"><Input type="number" value={f.loyalty_points_per_100} onChange={set("loyalty_points_per_100")} className="max-w-[200px]" /></Field>
            <div>
              <div className="mb-2 text-xs font-medium text-slate-600">Accepted payment methods</div>
              <div className="flex flex-wrap gap-4">
                {["cash", "mpesa", "card", "bank", "cheque"].map((m) => <Checkbox key={m} label={PAYMENT_LABELS[m]} checked={f.enabled_payment_methods.includes(m)} onChange={() => togglePM(m)} />)}
              </div>
            </div>
          </div>
        )}
        {section === "receipt" && (
          <div className="grid gap-3">
            <Field label="Receipt header (shown under business details)"><Textarea value={f.receipt_header} onChange={set("receipt_header")} /></Field>
            <Field label="Receipt footer"><Textarea value={f.receipt_footer} onChange={set("receipt_footer")} placeholder="Thank you! Goods once sold are not returnable after 7 days." /></Field>
          </div>
        )}
        <div className="flex justify-end"><Button onClick={save} loading={busy}>Save changes</Button></div>
      </div>
    </Card>
  );
}

function Branches() {
  const { refresh } = useAuth();
  const { data, loading, reload } = useApi("/branches/");
  const [editing, setEditing] = useState(null);
  const save = async () => {
    try {
      await api(editing.id ? `/branches/${editing.id}/` : "/branches/", { method: editing.id ? "PATCH" : "POST", body: editing });
      setEditing(null);
      reload();
      refresh();
    } catch (err) { toast(err.message, "red"); }
  };
  return (
    <Card bodyClass="p-0" title="Branches & warehouses" actions={<Button size="sm" onClick={() => setEditing({ name: "", code: "", location: "", phone: "", is_warehouse: false, is_active: true })}><Plus className="h-4 w-4" />Add branch</Button>}>
      <Table loading={loading} rows={data?.results} onRowClick={setEditing} columns={[
        { key: "name", label: "Name", render: (r) => <>{r.name} {r.is_main && <Badge color="green">main</Badge>} {r.is_warehouse && <Badge>warehouse</Badge>}</> },
        { key: "code", label: "Code" }, { key: "location", label: "Location" }, { key: "phone", label: "Phone" },
        { key: "is_active", label: "Status", render: (r) => r.is_active ? "Active" : "Closed" },
      ]} />
      {editing && (
        <Modal open onClose={() => setEditing(null)} title={editing.id ? "Edit branch" : "New branch"} size="sm" footer={<Button onClick={save}>Save</Button>}>
          <div className="space-y-3">
            <Field label="Name"><Input value={editing.name} onChange={(e) => setEditing({ ...editing, name: e.target.value })} autoFocus /></Field>
            <Field label="Code"><Input value={editing.code} onChange={(e) => setEditing({ ...editing, code: e.target.value })} /></Field>
            <Field label="Location"><Input value={editing.location} onChange={(e) => setEditing({ ...editing, location: e.target.value })} /></Field>
            <Field label="Phone"><Input value={editing.phone} onChange={(e) => setEditing({ ...editing, phone: e.target.value })} /></Field>
            <Checkbox label="This is a warehouse" checked={editing.is_warehouse} onChange={(e) => setEditing({ ...editing, is_warehouse: e.target.checked })} />
            <Checkbox label="Active" checked={editing.is_active} onChange={(e) => setEditing({ ...editing, is_active: e.target.checked })} />
          </div>
        </Modal>
      )}
    </Card>
  );
}

function MpesaSettings() {
  const { refresh } = useAuth();
  const { data, reload } = useApi("/mpesa/config/");
  const [f, setF] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  useEffect(() => { if (data) setF({ ...data, consumer_key: "", consumer_secret: "", passkey: "" }); }, [data]);
  if (!f) return null;
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const save = async () => {
    setBusy("save"); setError("");
    try { await api("/mpesa/config/", { method: "PUT", body: f }); toast("M-Pesa settings saved"); reload(); refresh(); }
    catch (err) { setError(err.message); } finally { setBusy(""); }
  };
  const run = async (op) => {
    setBusy(op); setError("");
    try { const r = await api(`/mpesa/config/${op}/`, { method: "POST" }); toast(r.message || "Done"); reload(); }
    catch (err) { setError(err.message); } finally { setBusy(""); }
  };
  const secret = (k, has, label, hint) => (
    <Field label={label} hint={has ? "Saved. Leave blank to keep it." : hint}>
      <Input type="password" value={f[k]} onChange={set(k)} placeholder={has ? "••••••••" : ""} autoComplete="off" />
    </Field>
  );
  return (
    <Card>
      <div className="space-y-4">
        <p className="text-sm text-slate-600">
          Connect your own Safaricom Daraja app so the till can send payment prompts to customers' phones and see payments made to your
          paybill or till. Money goes straight to your M-Pesa account; Ciron only records it. Get the keys at developer.safaricom.co.ke
          (Go Live gives you the production keys and passkey).
        </p>
        <Alert>{error}</Alert>
        {!data.public_base_url_set && <Alert tone="amber">The server's public address (PUBLIC_BASE_URL) is not set, so Safaricom cannot send payment confirmations yet.</Alert>}
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Environment"><Select value={f.environment} onChange={set("environment")} options={[{ value: "sandbox", label: "Sandbox (testing)" }, { value: "production", label: "Live" }]} /></Field>
          <Field label="Account type"><Select value={f.shortcode_type} onChange={set("shortcode_type")} options={[{ value: "paybill", label: "Paybill" }, { value: "till", label: "Buy Goods till" }]} /></Field>
          <Field label={f.shortcode_type === "till" ? "Store number (head office shortcode)" : "Paybill number"}><Input value={f.shortcode} onChange={set("shortcode")} inputMode="numeric" /></Field>
          {f.shortcode_type === "till" && <Field label="Till number customers pay to"><Input value={f.till_number} onChange={set("till_number")} inputMode="numeric" /></Field>}
          {secret("consumer_key", data.has_consumer_key, "Consumer key")}
          {secret("consumer_secret", data.has_consumer_secret, "Consumer secret")}
          {secret("passkey", data.has_passkey, "Lipa na M-Pesa passkey", "Needed for payment prompts")}
        </div>
        <div className="flex flex-wrap gap-6">
          <Checkbox label="Send payment prompts from the till (STK push)" checked={f.stk_enabled} onChange={set("stk_enabled")} />
          <Checkbox label="Record payments made directly to the paybill or till" checked={f.c2b_enabled} onChange={set("c2b_enabled")} />
        </div>
        {data.callback_urls && (
          <div className="rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
            <div className="mb-1 font-medium text-slate-700">Confirmation address registered with Safaricom</div>
            <code className="break-all">{data.callback_urls.confirmation}</code>
            <div className="mt-1">{data.c2b_registered_at ? `Registered ${new Date(data.c2b_registered_at).toLocaleString("en-KE")}` : "Not registered yet."}</div>
          </div>
        )}
        <div className="flex flex-wrap justify-end gap-2">
          {data.configured && <Button variant="secondary" loading={busy === "test"} onClick={() => run("test")}>Test connection</Button>}
          {data.configured && f.c2b_enabled && <Button variant="secondary" loading={busy === "register-c2b"} onClick={() => run("register-c2b")}>Register paybill/till address</Button>}
          <Button loading={busy === "save"} onClick={save}>Save</Button>
        </div>
      </div>
    </Card>
  );
}

function EtimsSettings() {
  const { data, reload } = useApi("/etims/config/");
  const [f, setF] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const records = useApi("/etims/invoices/", { status: "failed", page_size: 10 });
  useEffect(() => { if (data) setF(data); }, [data]);
  if (!f) return null;
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const call = async (key, fn, ok) => {
    setBusy(key); setError("");
    try { await fn(); toast(ok); reload(); records.reload(); } catch (err) { setError(err.message); } finally { setBusy(""); }
  };
  return (
    <Card>
      <div className="space-y-4">
        <p className="text-sm text-slate-600">
          Ciron sends every completed sale to KRA through eTIMS (OSCU) and prints the signed invoice number and QR code on the receipt.
          Returns are sent as credit notes. Register for eTIMS on the KRA portal first; KRA gives you a device serial number for each branch.
        </p>
        <Alert>{error}</Alert>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="KRA PIN"><Input value={f.tin} onChange={set("tin")} placeholder="P051234567X" /></Field>
          <Field label="Environment"><Select value={f.environment} onChange={set("environment")} options={[{ value: "sandbox", label: "KRA sandbox (testing)" }, { value: "production", label: "Live" }]} /></Field>
          <Field label="Branch ID" hint="00 for the head office"><Input value={f.bhf_id} onChange={set("bhf_id")} /></Field>
          <Field label="Device serial number"><Input value={f.device_serial} onChange={set("device_serial")} /></Field>
          <Field label="Default item classification (UNSPSC)" hint="Used for products without their own code"><Input value={f.default_item_class} onChange={set("default_item_class")} /></Field>
          <div className="flex items-end"><Checkbox label="Send every sale to KRA" checked={f.enabled} disabled={!data.initialized} onChange={set("enabled")} /></div>
        </div>
        <div className="flex flex-wrap items-center gap-3 rounded-lg bg-slate-50 p-3 text-sm">
          {data.initialized ? <Badge color="green">Device initialised</Badge> : <Badge color="amber">Not initialised</Badge>}
          {data.sdc_id && <span>CU {data.sdc_id}</span>}
          <span>Signed {data.counts.success} · waiting {data.counts.pending} · failed {data.counts.failed}</span>
        </div>
        {records.data?.results?.length > 0 && (
          <div className="rounded-lg border border-rose-200 p-3 text-sm">
            <div className="mb-1 font-medium text-rose-700">Rejected by KRA</div>
            {records.data.results.map((r) => <div key={r.id}>{r.sale_number}{r.return_number && ` (credit note ${r.return_number})`}: {r.error}</div>)}
          </div>
        )}
        <div className="flex flex-wrap justify-end gap-2">
          {(data.counts.pending > 0 || data.counts.failed > 0) && <Button variant="secondary" loading={busy === "all"} onClick={() => call("all", () => api("/etims/invoices/send_all/", { method: "POST" }), "Sent to KRA")}>Send waiting invoices now</Button>}
          <Button variant="secondary" loading={busy === "init"} onClick={() => call("init", async () => { await api("/etims/config/", { method: "PUT", body: f }); await api("/etims/config/", { method: "POST" }); }, "Device initialised with KRA")}>Initialise device</Button>
          <Button loading={busy === "save"} onClick={() => call("save", () => api("/etims/config/", { method: "PUT", body: f }), "eTIMS settings saved")}>Save</Button>
        </div>
      </div>
    </Card>
  );
}

function AlertSettings() {
  const { data, reload } = useApi("/notifications/settings/");
  const log = useApi("/messages/", { page_size: 15 });
  const [f, setF] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  useEffect(() => { if (data) setF({ ...data, sms_api_key: "", whatsapp_token: "" }); }, [data]);
  if (!f) return null;
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const save = async () => {
    setBusy("save"); setError("");
    try { await api("/notifications/settings/", { method: "PUT", body: f }); toast("Alert settings saved"); reload(); }
    catch (err) { setError(err.message); } finally { setBusy(""); }
  };
  const test = async () => {
    setBusy("test"); setError("");
    try {
      await api("/notifications/settings/", { method: "PUT", body: f });
      const r = await api("/notifications/settings/", { method: "POST" });
      const failed = r.messages.filter((m) => m.status === "failed");
      toast(r.messages.length === 0 ? "Test shown in the app. Turn on a channel to receive it elsewhere." : failed.length ? `${failed.length} channel(s) failed: ${failed[0].error}` : "Test alert sent", failed.length ? "red" : undefined);
      log.reload();
    } catch (err) { setError(err.message); } finally { setBusy(""); }
  };
  return (
    <div className="space-y-4">
      <Card title="What to tell you about">
        <div className="space-y-3">
          <Alert>{error}</Alert>
          <div className="grid gap-3 sm:grid-cols-2">
            <Checkbox label="Low and out-of-stock products (each morning)" checked={f.low_stock} onChange={set("low_stock")} />
            <div className="flex items-center gap-2"><Checkbox label="Batches expiring within" checked={f.expiry} onChange={set("expiry")} />
              <Input type="number" className="w-20" value={f.expiry_days} onChange={set("expiry_days")} /> days</div>
            <Checkbox label="Overdue customer debts (Monday mornings)" checked={f.overdue_debts} onChange={set("overdue_debts")} />
            <div className="flex items-center gap-2"><Checkbox label="Daily sales summary at" checked={f.daily_summary} onChange={set("daily_summary")} />
              <Input type="number" min="0" max="23" className="w-20" value={f.summary_hour} onChange={set("summary_hour")} />:00</div>
            <div className="flex items-center gap-2 sm:col-span-2"><Checkbox label="SMS customers whose credit is overdue, every" checked={f.customer_reminders} onChange={set("customer_reminders")} />
              <Input type="number" min="1" className="w-20" value={f.reminder_every_days} onChange={set("reminder_every_days")} /> days</div>
          </div>
        </div>
      </Card>
      <Card title="Where to send them">
        <div className="space-y-3">
          <p className="text-sm text-slate-600">Alerts always appear under the bell in Ciron. Add your email or phone to get them outside the app too.</p>
          <div className="flex flex-wrap gap-6">
            <Checkbox label="Email" checked={f.email_enabled} onChange={set("email_enabled")} />
            <Checkbox label="SMS" checked={f.sms_enabled} onChange={set("sms_enabled")} />
            <Checkbox label="WhatsApp" checked={f.whatsapp_enabled} onChange={set("whatsapp_enabled")} />
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Email addresses" hint="Separate with commas"><Input value={f.recipient_emails} onChange={set("recipient_emails")} /></Field>
            <Field label="Phone numbers (SMS / WhatsApp)" hint="Separate with commas"><Input value={f.recipient_phones} onChange={set("recipient_phones")} placeholder="0712 345 678" /></Field>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Africa's Talking username" hint="Use 'sandbox' for testing"><Input value={f.sms_username} onChange={set("sms_username")} /></Field>
            <Field label="Africa's Talking API key" hint={data.has_sms_api_key ? "Saved. Leave blank to keep it." : ""}><Input type="password" value={f.sms_api_key} onChange={set("sms_api_key")} autoComplete="off" /></Field>
            <Field label="Sender ID" hint="Optional, approved by Safaricom"><Input value={f.sms_sender_id} onChange={set("sms_sender_id")} /></Field>
            <Field label="WhatsApp phone number ID" hint="From Meta WhatsApp Business"><Input value={f.whatsapp_phone_number_id} onChange={set("whatsapp_phone_number_id")} /></Field>
            <Field label="WhatsApp access token" hint={data.has_whatsapp_token ? "Saved. Leave blank to keep it." : ""}><Input type="password" value={f.whatsapp_token} onChange={set("whatsapp_token")} autoComplete="off" /></Field>
          </div>
          <div className="flex justify-end gap-2">
            <Button variant="secondary" loading={busy === "test"} onClick={test}>Send a test alert</Button>
            <Button loading={busy === "save"} onClick={save}>Save</Button>
          </div>
        </div>
      </Card>
      <Card title="Recent messages" bodyClass="p-0">
        <Table loading={log.loading} rows={log.data?.results} empty="No messages sent yet." columns={[
          { key: "created_at", label: "When", render: (r) => new Date(r.created_at).toLocaleString("en-KE") },
          { key: "channel", label: "Channel" }, { key: "to", label: "To" },
          { key: "body", label: "Message", className: "max-w-sm truncate text-slate-500" },
          { key: "status", label: "Status", render: (r) => <Badge color={r.status === "sent" ? "green" : r.status === "failed" ? "red" : "slate"}>{r.status}</Badge> },
          { key: "error", label: "", className: "max-w-xs truncate text-xs text-rose-600" },
        ]} />
      </Card>
    </div>
  );
}

function BackupSettings() {
  const { user } = useAuth();
  const [busy, setBusy] = useState("");
  const [file, setFile] = useState(null);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const owner = ["owner", "super_admin"].includes(user?.role);
  const exportNow = async () => {
    setBusy("export"); setError("");
    try { await download("/backup/", {}, `ciron_backup_${new Date().toISOString().slice(0, 10)}.zip`); toast("Backup downloaded"); }
    catch (err) { setError(err.message); } finally { setBusy(""); }
  };
  const restore = async () => {
    if (!file || !window.confirm("Restore this backup into this shop? This only works in a new shop with no products or sales.")) return;
    setBusy("restore"); setError("");
    const fd = new FormData();
    fd.append("file", file);
    try { const r = await api("/backup/", { method: "POST", body: fd }); setResult(r.restored); toast("Backup restored"); }
    catch (err) { setError(err.message); } finally { setBusy(""); }
  };
  if (!owner) return <Card><p className="text-sm text-slate-600">Only the shop owner can download or restore backups.</p></Card>;
  return (
    <div className="space-y-4">
      <Card title="Download a backup">
        <p className="text-sm text-slate-600">
          One ZIP file with everything in this shop: products, stock, customers, suppliers, sales, orders, purchases, expenses, staff
          and uploaded pictures. Keep it somewhere safe; it contains your staff's (encrypted) passwords. M-Pesa, eTIMS and SMS keys are
          not included. The server also keeps its own nightly copies.
        </p>
        <Alert>{error}</Alert>
        <div className="mt-3 flex justify-end"><Button loading={busy === "export"} onClick={exportNow}>Download backup</Button></div>
      </Card>
      <Card title="Restore a backup">
        <p className="text-sm text-slate-600">
          To move a shop or recover it, create a new shop, sign in as its owner and restore the file here. Restoring is refused in a shop
          that already has products, customers or sales, so it can never overwrite live data.
        </p>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <input type="file" accept=".zip" onChange={(e) => setFile(e.target.files[0] || null)} className="text-sm" />
          <Button variant="secondary" loading={busy === "restore"} disabled={!file} onClick={restore}>Restore</Button>
        </div>
        {result && <p className="mt-3 text-sm text-emerald-700">Restored {Object.values(result).reduce((a, b) => a + b, 0)} records. Sign out and back in to see everything.</p>}
      </Card>
    </div>
  );
}

function BillingSettings() {
  const { user, refresh } = useAuth();
  const { data, reload } = useApi("/billing/");
  const [cycle, setCycle] = useState(null);
  const [busy, setBusy] = useState("");
  if (!data) return null;
  const owner = ["owner", "super_admin"].includes(user?.role);
  const activeCycle = cycle || data.billing_cycle;
  const choose = async (plan) => {
    setBusy(plan);
    try { await api("/billing/", { method: "POST", body: { plan, billing_cycle: activeCycle } }); toast("Plan updated"); reload(); refresh(); }
    catch (err) { toast(err.message, "red"); } finally { setBusy(""); }
  };
  const fmt = (n) => `KSh ${Number(n).toLocaleString("en-KE")}`;
  const limit = (n) => (Number(n) === 0 ? "Unlimited" : n);
  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-start gap-6">
          <div>
            <div className="text-xs text-slate-500">Current plan</div>
            <div className="text-xl font-semibold">{data.plan.name} <StatusBadgeLike status={data.status} label={data.status_display} /></div>
            <div className="mt-1 text-sm text-slate-600">
              {data.status === "trial" ? `Free trial: ${data.days_left} days left (${data.trial_ends}). Everything is unlocked during the trial.`
                : data.paid_until ? `Paid until ${data.paid_until}.` : "Not paid yet."}
            </div>
          </div>
          <div className="grid flex-1 grid-cols-3 gap-3 text-sm">
            {[["Branches", data.usage.branches, data.plan.max_branches], ["Staff", data.usage.users, data.plan.max_users], ["Products", data.usage.products, data.plan.max_products]].map(([l, used, max]) => (
              <div key={l} className="rounded-lg bg-slate-50 p-3"><div className="text-xs text-slate-500">{l}</div><div className="font-semibold tabular-nums">{used} <span className="font-normal text-slate-400">of {limit(max)}</span></div></div>
            ))}
          </div>
        </div>
      </Card>
      <Card title="How to pay">
        {data.pay_to.paybill ? (
          <div className="grid gap-3 text-sm sm:grid-cols-3">
            <div className="rounded-lg bg-slate-50 p-3"><div className="text-xs text-slate-500">M-Pesa Paybill</div><div className="font-mono text-lg font-semibold">{data.pay_to.paybill}</div></div>
            <div className="rounded-lg bg-slate-50 p-3"><div className="text-xs text-slate-500">Account number</div><div className="font-mono text-lg font-semibold">{data.pay_to.account}</div></div>
            <div className="rounded-lg bg-slate-50 p-3"><div className="text-xs text-slate-500">Amount ({activeCycle})</div><div className="text-lg font-semibold tabular-nums">{fmt(activeCycle === "yearly" ? data.plan.yearly_price : data.plan.monthly_price)}</div></div>
            <p className="text-slate-600 sm:col-span-3">Your plan is extended automatically within a minute of paying. Pay for several months at once by sending a multiple of the monthly price.</p>
          </div>
        ) : <p className="text-sm text-slate-600">Contact Ciron to pay by M-Pesa or bank transfer; your plan is extended as soon as the payment is recorded.</p>}
      </Card>
      <Card title="Plans" actions={
        <div className="inline-flex rounded-lg border border-slate-200 p-0.5 text-sm">
          {["monthly", "yearly"].map((c) => <button key={c} onClick={() => setCycle(c)} className={`rounded-md px-3 py-1 capitalize ${activeCycle === c ? "bg-slate-900 text-white" : ""}`}>{c}{c === "yearly" ? " (2 months free)" : ""}</button>)}
        </div>}>
        <div className="grid gap-3 md:grid-cols-3">
          {data.plans.map((p) => (
            <div key={p.code} className={`rounded-xl border p-4 ${p.code === data.plan.code ? "border-brand-600 ring-1 ring-brand-600" : "border-slate-200"}`}>
              <div className="font-semibold">{p.name}</div>
              <div className="mt-1 text-2xl font-semibold tabular-nums">{fmt(activeCycle === "yearly" ? p.yearly_price : p.monthly_price)}<span className="text-sm font-normal text-slate-500">/{activeCycle === "yearly" ? "year" : "month"}</span></div>
              <ul className="mt-2 space-y-1 text-sm text-slate-600">
                <li>{limit(p.max_branches)} branch{Number(p.max_branches) === 1 ? "" : "es"} · {limit(p.max_users)} staff · {limit(p.max_products)} products</li>
                {p.features.map((f) => <li key={f}>{data.features[f]}</li>)}
              </ul>
              {owner && (p.code !== data.plan.code || activeCycle !== data.billing_cycle) && (
                <Button className="mt-3 w-full" variant="secondary" loading={busy === p.code} onClick={() => choose(p.code)}>Switch to {p.name}</Button>
              )}
            </div>
          ))}
        </div>
      </Card>
      <Card title="Payments to Ciron" bodyClass="p-0">
        <Table rows={data.payments} empty="No payments yet." columns={[
          { key: "created_at", label: "Date", render: (r) => new Date(r.created_at).toLocaleDateString("en-KE") },
          { key: "plan_name", label: "Plan" }, { key: "months", label: "Months", align: "right" },
          { key: "period", label: "Covers", render: (r) => `${r.period_start} to ${r.period_end}` },
          { key: "reference", label: "Reference", render: (r) => <span className="font-mono">{r.reference || "—"}</span> },
          { key: "amount", label: "Amount", align: "right", render: (r) => fmt(r.amount) },
        ]} />
      </Card>
    </div>
  );
}

function StatusBadgeLike({ status, label }) {
  const color = { trial: "blue", active: "green", past_due: "amber", expired: "red", suspended: "red" }[status] || "slate";
  return <Badge color={color}>{label}</Badge>;
}

import { useEffect, useRef, useState } from "react";
import { CheckCircle2, LoaderCircle, Search, Send, XCircle } from "lucide-react";
import { api } from "../lib/api";
import { dateTime, money } from "../lib/format";
import { Button, Input, cx } from "./ui";

/**
 * M-Pesa payment line: send a payment prompt (STK push) to the customer's phone and wait for the result,
 * pick a payment that came in to the paybill/till, or type the code from the SMS.
 * `line` = {amount, reference, phone}; `onChange(patch)` updates it.
 */
export default function MpesaPay({ line, onChange, stkEnabled, defaultPhone = "", reference }) {
  const [phone, setPhone] = useState(line.phone || defaultPhone || "");
  const [tx, setTx] = useState(null);
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);
  const [finding, setFinding] = useState(false);
  const [incoming, setIncoming] = useState(null);
  const poll = useRef(null);
  const started = useRef(0);

  useEffect(() => () => clearInterval(poll.current), []);

  const stopPolling = () => { clearInterval(poll.current); poll.current = null; };

  const send = async () => {
    setError("");
    setSending(true);
    try {
      const t = await api("/mpesa/transactions/stk/", { method: "POST", body: { phone, amount: line.amount, reference } });
      setTx(t);
      onChange({ phone });
      started.current = Date.now();
      stopPolling();
      poll.current = setInterval(async () => {
        try {
          const u = await api(`/mpesa/transactions/${t.id}/`);
          setTx(u);
          if (u.status === "success") {
            stopPolling();
            onChange({ reference: u.receipt_number, amount: Number(u.amount).toFixed(2), phone });
          } else if (u.status !== "pending" || Date.now() - started.current > 120000) {
            stopPolling();
          }
        } catch { /* keep polling; a blip in connection is fine */ }
      }, 2500);
    } catch (err) {
      setError(err.message);
    } finally {
      setSending(false);
    }
  };

  const find = async () => {
    setFinding(true);
    setError("");
    try {
      const since = new Date(Date.now() - 24 * 3600 * 1000).toISOString();
      const r = await api("/mpesa/transactions/", { params: { unclaimed: 1, created_at__gte: since, page_size: 20 } });
      setIncoming(r.results || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setFinding(false);
    }
  };

  const waiting = tx?.status === "pending";
  const timedOut = waiting && !poll.current;

  return (
    <div className="mt-2 space-y-2 pl-7">
      {stkEnabled && (
        <div className="flex gap-2">
          <Input placeholder="Customer phone 07…" value={phone} onChange={(e) => setPhone(e.target.value)} inputMode="tel" className="flex-1" />
          <Button variant="secondary" onClick={send} loading={sending} disabled={!phone || waiting || !(Number(line.amount) >= 1)}>
            <Send className="h-4 w-4" />{tx ? "Send again" : "Send prompt"}
          </Button>
        </div>
      )}
      {tx && (
        <div role="status" className={cx("flex items-center gap-2 rounded-md px-3 py-2 text-sm",
          tx.status === "success" ? "bg-emerald-50 text-emerald-800" : tx.status === "pending" ? "bg-sky-50 text-sky-800" : "bg-rose-50 text-rose-700")}>
          {tx.status === "success" ? <CheckCircle2 className="h-4 w-4" /> : tx.status === "pending" ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <XCircle className="h-4 w-4" />}
          {tx.status === "success" ? `Paid ${money(tx.amount)} · ${tx.receipt_number}`
            : tx.status === "pending" ? (timedOut ? "No answer yet. Ask the customer to check their phone, or find the payment below." : "Waiting for the customer to enter their M-Pesa PIN…")
              : tx.status === "cancelled" ? "The customer cancelled the prompt." : `Not paid: ${tx.result_desc || "the request failed"}.`}
        </div>
      )}
      <div className="flex gap-2">
        <Input placeholder="M-Pesa code e.g. SKD1XYZ9" value={line.reference} onChange={(e) => onChange({ reference: e.target.value.toUpperCase() })}
          className="flex-1 font-mono uppercase" />
        <Button variant="ghost" onClick={find} loading={finding} title="Payments received on your paybill or till"><Search className="h-4 w-4" />Find payment</Button>
      </div>
      {error && <p className="text-sm text-rose-600">{error}</p>}
      {incoming && (
        <div className="max-h-48 overflow-y-auto rounded-md border border-slate-200">
          {incoming.length === 0 ? <p className="p-3 text-sm text-slate-500">No unclaimed M-Pesa payments in the last 24 hours.</p>
            : incoming.map((t) => (
              <button key={t.id} onClick={() => { onChange({ reference: t.receipt_number, amount: Number(t.amount).toFixed(2), phone: t.phone }); setIncoming(null); }}
                className={cx("flex w-full items-center justify-between gap-3 border-b border-slate-100 px-3 py-2 text-left text-sm last:border-0 hover:bg-slate-50",
                  Number(t.amount) === Number(line.amount) && "bg-emerald-50/60")}>
                <span><span className="font-mono font-medium">{t.receipt_number}</span> · {t.payer_name || t.phone}<span className="block text-xs text-slate-500">{dateTime(t.transaction_time || t.created_at)}</span></span>
                <span className="font-semibold tabular-nums">{money(t.amount)}</span>
              </button>
            ))}
        </div>
      )}
    </div>
  );
}

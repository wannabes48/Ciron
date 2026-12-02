import { useState } from "react";
import { Download } from "lucide-react";
import { Badge, Button, Card, Select, Table, useApi } from "./ui";
import { download } from "../lib/api";
import { date, money, num } from "../lib/format";

const METRICS = [
  ["sales", "Sales"], ["gross_profit", "Gross profit"], ["net_profit", "Net profit"], ["transactions", "Number of sales"],
  ["average_sale", "Average sale"], ["stock_value", "Stock value"],
];
const pct = (v) => (v === null || v === undefined ? "—" : `${v}%`);

// One horizontal bar per branch for the chosen measure. Single series → one hue, value printed beside the bar.
export function BranchBars({ rows, metric, money: isMoney = true }) {
  const max = Math.max(1, ...rows.map((r) => Math.abs(Number(r[metric]) || 0)));
  return (
    <div className="space-y-2.5">
      {rows.map((r) => {
        const v = Number(r[metric]) || 0;
        const label = isMoney ? money(v) : num(v).replace(/\.00$/, "");
        return (
          <div key={r.branch} className="grid grid-cols-[minmax(0,9rem)_1fr_auto] items-center gap-3 text-sm" title={`${r.name}: ${label}`}>
            <span className="truncate text-slate-700">{r.name}</span>
            <div className="h-2.5 rounded-full bg-slate-100">
              {v > 0 && <div className="h-2.5 rounded-full bg-brand-600" style={{ width: `${Math.max(1.5, (v / max) * 100)}%` }} />}
            </div>
            <span className={`tabular w-28 text-right ${v < 0 ? "text-rose-600" : "text-slate-900"}`}>{label}</span>
          </div>
        );
      })}
    </div>
  );
}

export default function BranchComparison({ params }) {
  const [metric, setMetric] = useState("sales");
  const { data, loading } = useApi("/reports/branches/", { from: params.from, to: params.to });
  const t = data?.totals;
  const tiles = t ? [
    ["Sales, all branches", money(t.sales), t.growth === null ? "no sales in the previous period" : `${t.growth > 0 ? "+" : ""}${t.growth}% vs previous ${daysBetween(data.from, data.to)} days`],
    ["Gross profit", money(t.gross_profit), `${pct(t.margin)} margin`],
    ["Expenses", money(t.expenses), `${t.branches} branch${t.branches === 1 ? "" : "es"}`],
    ["Net profit", money(t.net_profit), `${t.transactions} sales · avg ${money(t.average_sale)}`],
  ] : [];
  const isMoney = metric !== "transactions";

  return (
    <div className="space-y-4">
      {t && (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {tiles.map(([label, value, sub]) => (
            <Card key={label} bodyClass="p-4">
              <div className="text-xs text-slate-500">{label}</div>
              <div className={`tabular mt-1 text-xl font-semibold ${label === "Net profit" && Number(t.net_profit) < 0 ? "text-rose-600" : ""}`}>{value}</div>
              <div className="mt-0.5 text-xs text-slate-500">{sub}</div>
            </Card>
          ))}
        </div>
      )}

      {data?.rows?.length > 0 && (
        <Card title="Compare branches" actions={<Select value={metric} onChange={(e) => setMetric(e.target.value)} className="w-48"
          options={METRICS.map(([value, label]) => ({ value, label }))} />}>
          <BranchBars rows={[...data.rows].sort((a, b) => Number(b[metric]) - Number(a[metric]))} metric={metric} money={isMoney} />
        </Card>
      )}

      <Card bodyClass="p-0" title={data ? `Branch performance · ${date(data.from)} – ${date(data.to)}` : "Branch performance"}
        actions={<Button size="sm" variant="secondary" onClick={() => download("/reports/branches/", { from: params.from, to: params.to, export: "csv" }, "branch_comparison.csv")}><Download className="h-4 w-4" />Excel / CSV</Button>}>
        <Table loading={loading} rows={data?.rows} rowKey="branch" empty="No branches to compare." columns={[
          { key: "name", label: "Branch", render: (r) => <span className="font-medium">{r.name} {r.is_warehouse && <Badge>warehouse</Badge>} {!r.is_active && <Badge color="red">closed</Badge>}</span> },
          { key: "sales", label: "Sales", align: "right", render: (r) => num(r.sales) },
          { key: "share", label: "Share", align: "right", render: (r) => pct(r.share) },
          { key: "growth", label: "Growth", align: "right", render: (r) => r.growth === null ? "—" : <span className={r.growth < 0 ? "text-rose-600" : "text-emerald-700"}>{r.growth > 0 ? "▲" : r.growth < 0 ? "▼" : ""} {Math.abs(r.growth)}%</span> },
          { key: "transactions", label: "Sales #", align: "right" },
          { key: "average_sale", label: "Avg sale", align: "right", render: (r) => num(r.average_sale) },
          { key: "gross_profit", label: "Gross profit", align: "right", render: (r) => num(r.gross_profit) },
          { key: "margin", label: "Margin", align: "right", render: (r) => pct(r.margin) },
          { key: "expenses", label: "Expenses", align: "right", render: (r) => num(r.expenses) },
          { key: "net_profit", label: "Net profit", align: "right", render: (r) => <span className={`font-medium ${Number(r.net_profit) < 0 ? "text-rose-600" : ""}`}>{num(r.net_profit)}</span> },
          { key: "stock_value", label: "Stock (cost)", align: "right", render: (r) => num(r.stock_value) },
          { key: "low_stock", label: "Low stock", align: "right", render: (r) => r.low_stock ? <span className="text-amber-700">{r.low_stock}</span> : 0 },
          { key: "transfers", label: "Transfers in / out", align: "right", render: (r) => `${r.transfers_in} / ${r.transfers_out}` },
          { key: "staff", label: "Staff", align: "right" },
        ]} />
        {t && (
          <div className="flex flex-wrap justify-end gap-x-6 gap-y-1 border-t border-slate-100 px-4 py-3 text-sm">
            <span>All branches: <b className="tabular">{money(t.sales)}</b> sales</span>
            <span><b className="tabular">{money(t.gross_profit)}</b> gross profit</span>
            <span><b className="tabular">{money(t.net_profit)}</b> net profit</span>
            <span><b className="tabular">{money(t.stock_value)}</b> stock at cost</span>
          </div>
        )}
      </Card>
      <p className="text-xs text-slate-500">Growth compares sales with the same number of days just before this period. Staff counts employees assigned to, or defaulting to, each branch. Expenses count only when approved.</p>
    </div>
  );
}

function daysBetween(from, to) {
  return Math.round((new Date(to) - new Date(from)) / 864e5) + 1;
}

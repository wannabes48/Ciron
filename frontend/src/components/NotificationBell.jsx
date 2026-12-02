import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Bell } from "lucide-react";
import { api } from "../lib/api";
import { dateTime } from "../lib/format";
import { cx } from "./ui";

const LEVEL_DOT = { danger: "bg-rose-500", warning: "bg-amber-500", success: "bg-emerald-500", info: "bg-sky-500" };

/** Header bell: unread alerts (low stock, expiry, debts, daily summary, recurring bills). Refreshes every minute
 *  and immediately when the live channel pushes a notification. */
export default function NotificationBell() {
  const [items, setItems] = useState([]);
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  const load = () => api("/notifications/", { params: { page_size: 20 } }).then((r) => setItems(r.results || [])).catch(() => {});

  useEffect(() => {
    load();
    const t = setInterval(load, 60000);
    const onLive = (e) => { if (e.detail?.type === "notification") load(); };
    window.addEventListener("ciron:live", onLive);
    const close = (e) => box.current && !box.current.contains(e.target) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => { clearInterval(t); window.removeEventListener("ciron:live", onLive); document.removeEventListener("mousedown", close); };
  }, []);

  const unread = items.filter((n) => !n.is_read).length;
  const markAll = async () => { await api("/notifications/mark_all_read/", { method: "POST" }).catch(() => {}); load(); };
  const markOne = (n) => !n.is_read && api(`/notifications/${n.id}/`, { method: "PATCH", body: { is_read: true } }).then(load).catch(() => {});

  return (
    <div ref={box} className="relative">
      <button onClick={() => setOpen(!open)} className="relative grid h-10 w-10 place-items-center rounded-lg hover:bg-slate-100"
        aria-label={unread ? `${unread} unread notifications` : "Notifications"} aria-expanded={open}>
        <Bell className="h-5 w-5 text-slate-600" />
        {unread > 0 && <span className="absolute right-1.5 top-1.5 grid h-4 min-w-4 place-items-center rounded-full bg-[#EB6505] px-1 text-[10px] font-semibold text-white">{unread > 9 ? "9+" : unread}</span>}
      </button>
      {open && (
        <div className="absolute right-0 z-40 mt-2 w-[min(92vw,380px)] overflow-hidden rounded-xl border border-slate-200 bg-white shadow-lg">
          <div className="flex items-center justify-between border-b border-slate-100 px-4 py-2.5">
            <span className="text-sm font-semibold">Notifications</span>
            {unread > 0 && <button onClick={markAll} className="text-xs font-medium text-brand-700 hover:underline">Mark all as read</button>}
          </div>
          <ul className="max-h-[60vh] overflow-y-auto">
            {items.length === 0 && <li className="p-6 text-center text-sm text-slate-500">Nothing new. Alerts about stock, expiry and money owed appear here.</li>}
            {items.map((n) => (
              <li key={n.id} className={cx("border-b border-slate-100 last:border-0", !n.is_read && "bg-sky-50/40")}>
                <Link to={n.link || "/"} onClick={() => { markOne(n); setOpen(false); }} className="flex gap-3 px-4 py-3 hover:bg-slate-50">
                  <span className={cx("mt-1.5 h-2 w-2 shrink-0 rounded-full", LEVEL_DOT[n.level] || "bg-slate-400")} aria-hidden="true" />
                  <span className="min-w-0">
                    <span className="block text-sm font-medium">{n.title}</span>
                    {n.message && <span className="line-clamp-3 block whitespace-pre-line text-xs text-slate-500">{n.message}</span>}
                    <span className="mt-0.5 block text-[11px] text-slate-400">{dateTime(n.created_at)}</span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

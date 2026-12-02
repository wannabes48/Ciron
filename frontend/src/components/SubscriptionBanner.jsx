import { Link } from "react-router-dom";
import { useAuth } from "../lib/auth";

/** Shown at the top of the back office when the trial is ending, payment is late, or the shop is read-only. */
export default function SubscriptionBanner() {
  const { business, can } = useAuth();
  const s = business?.subscription;
  if (!s) return null;
  let text = null;
  let tone = "bg-sky-50 text-sky-900";
  if (s.status === "trial" && s.days_left <= 5) text = `Your free trial ends in ${s.days_left} day${s.days_left === 1 ? "" : "s"}. Choose a plan to keep selling without interruption.`;
  if (s.status === "past_due") { text = "Your Ciron payment is overdue. Pay now to avoid the shop becoming read-only."; tone = "bg-amber-50 text-amber-900"; }
  if (s.status === "expired") { text = "Your subscription has ended. You can look at everything and download a backup, but new sales are paused until you pay."; tone = "bg-rose-50 text-rose-800"; }
  if (s.status === "suspended") { text = "This shop is suspended. Contact Ciron support."; tone = "bg-rose-50 text-rose-800"; }
  if (!text) return null;
  return (
    <div role="status" className={`flex flex-wrap items-center gap-3 px-4 py-2 text-sm ${tone}`}>
      <span>{text}</span>
      {can("settings.manage") && <Link to="/settings?tab=billing" className="font-medium underline">Go to billing</Link>}
    </div>
  );
}

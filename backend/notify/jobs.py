"""Scheduled jobs. `python manage.py run_jobs --loop` runs them every minute in a worker process.

Each per-business job is idempotent for its period (JobMark), so running the loop on two machines or
restarting it never sends the same alert twice.
"""
import calendar
import logging
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import F, Sum
from django.utils import timezone

from core.models import Business

from .channels import alert, message_customer, settings_for
from .models import JobMark

log = logging.getLogger(__name__)


def once(business, key):
    """True the first time a key is seen for a business; False afterwards."""
    try:
        with transaction.atomic():
            JobMark.objects.create(business=business, key=key)
        return True
    except IntegrityError:
        return False


def ksh(v):
    return f"KSh {Decimal(v or 0):,.0f}"


# --- alerts -------------------------------------------------------------------------------------------------

def low_stock(business, today):
    from inventory.models import StockLevel

    rows = list(StockLevel.objects.filter(business=business, product__is_active=True, product__track_stock=True,
                                          product__reorder_level__gt=0, quantity__lte=F("product__reorder_level"))
                .select_related("product", "branch").order_by("quantity")[:50])
    if not rows or not once(business, f"low_stock:{today}"):
        return 0
    out = [r for r in rows if r.quantity <= 0]
    lines = [f"{r.product.name} ({r.branch.name}): {r.quantity.normalize():f} left" for r in rows[:12]]
    title = f"{len(rows)} products low on stock" + (f", {len(out)} out of stock" if out else "")
    alert(business, kind="low_stock", level="warning", title=title, message="\n".join(lines), link="/inventory?tab=reorder",
          sms_text=f"{business.name}: {title}. Reorder list is ready in Ciron.")
    return 1


def expiry(business, today, days):
    from inventory.models import StockBatch

    batches = list(StockBatch.objects.filter(business=business, quantity_remaining__gt=0, expiry_date__isnull=False,
                                             expiry_date__lte=today + timedelta(days=days))
                   .select_related("product", "branch").order_by("expiry_date")[:50])
    if not batches or not once(business, f"expiry:{today}"):
        return 0
    expired = [b for b in batches if b.expiry_date < today]
    lines = [f"{b.product.name} batch {b.batch_number or '—'}: {b.quantity_remaining.normalize():f} "
             f"{'expired' if b.expiry_date < today else 'expires'} {b.expiry_date:%d %b}" for b in batches[:12]]
    title = f"{len(batches)} batches expire within {days} days" + (f" ({len(expired)} already expired)" if expired else "")
    alert(business, kind="expiry", level="danger" if expired else "warning", title=title, message="\n".join(lines),
          link="/inventory?tab=expiry")
    return 1


def overdue_debts(business, today, cfg):
    from sales.models import Sale

    overdue = (Sale.objects.filter(business=business, status="completed", balance__gt=0, due_date__lt=today)
               .select_related("customer"))
    total = overdue.aggregate(t=Sum("balance"))["t"]
    sent = 0
    if total and today.weekday() == 0 and once(business, f"overdue_owner:{today}"):  # owners hear about it on Mondays
        customers = {}
        for s in overdue:
            customers[s.customer.name] = customers.get(s.customer.name, 0) + s.balance
        top = sorted(customers.items(), key=lambda x: -x[1])[:10]
        alert(business, kind="overdue_debts", level="warning", title=f"Customers owe {ksh(total)} past due",
              message="\n".join(f"{n}: {ksh(v)}" for n, v in top), link="/customers?tab=debtors")
        sent += 1
    if cfg.customer_reminders and cfg.sms_enabled:
        period = (today - timedelta(days=today.toordinal() % max(cfg.reminder_every_days, 1))).isoformat()
        seen = set()
        for s in overdue:
            c = s.customer
            if c.pk in seen or not c.phone:
                continue
            seen.add(c.pk)
            if not once(business, f"remind:{c.pk}:{period}"):
                continue
            owed = Sale.objects.filter(customer=c, status="completed", balance__gt=0).aggregate(t=Sum("balance"))["t"]
            message_customer(business, c, kind="debt_reminder",
                             body=f"Dear {c.name.split()[0]}, your balance with {business.name} is {ksh(owed)}, now past due. "
                                  f"Kindly pay at your earliest convenience. Thank you.")
            sent += 1
    return sent


def daily_summary(business, now, cfg):
    if now.hour < cfg.summary_hour:
        return 0
    today = now.date()
    if not once(business, f"daily_summary:{today}"):
        return 0
    from expenses.models import Expense
    from sales.models import Payment, Sale, SaleItem

    start = timezone.make_aware(datetime.combine(today, time.min))
    sales = Sale.objects.filter(business=business, status="completed", completed_at__gte=start)
    agg = sales.aggregate(total=Sum("total"), cost=Sum("cost_total"), tax=Sum("tax_total"))
    count = sales.count()
    pays = dict(Payment.objects.filter(business=business, created_at__gte=start, status="confirmed")
                .values_list("method").annotate(t=Sum("amount")))
    exp = Expense.objects.filter(business=business, date=today, status="approved").aggregate(t=Sum("amount"))["t"] or 0
    top = (SaleItem.objects.filter(sale__in=sales).values("product_name").annotate(t=Sum("line_total")).order_by("-t")[:3])
    gross = (agg["total"] or 0) - (agg["tax"] or 0) - (agg["cost"] or 0)
    lines = [f"Sales: {ksh(agg['total'])} from {count} sales", f"Gross profit: {ksh(gross)}", f"Expenses: {ksh(exp)}",
             "Payments: " + (", ".join(f"{k.title() if k != 'mpesa' else 'M-Pesa'} {ksh(v)}" for k, v in pays.items()) or "none")]
    if top:
        lines.append("Best sellers: " + ", ".join(t["product_name"] for t in top))
    alert(business, kind="daily_summary", level="success", title=f"Today: {ksh(agg['total'])} sales", message="\n".join(lines),
          link="/", sms_text=f"{business.name} {today:%d %b}: sales {ksh(agg['total'])}, profit {ksh(gross)}, expenses {ksh(exp)}.")
    return 1


# --- recurring expenses --------------------------------------------------------------------------------------

def _advance(d, recurrence):
    if recurrence == "weekly":
        return d + timedelta(days=7)
    if recurrence == "monthly":
        y, m = (d.year + (d.month // 12), d.month % 12 + 1)
        return d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))
    if recurrence == "yearly":
        y = d.year + 1
        return d.replace(year=y, day=min(d.day, calendar.monthrange(y, d.month)[1]))
    return None


def recurring_expenses(business, today):
    from expenses.models import Expense

    made = 0
    for tmpl in Expense.objects.filter(business=business, recurrence__in=["weekly", "monthly", "yearly"], recurring_parent__isnull=True)\
            .exclude(status="rejected"):
        if tmpl.next_due is None:
            tmpl.next_due = _advance(tmpl.date, tmpl.recurrence)
            tmpl.save(update_fields=["next_due"])
        while tmpl.next_due and tmpl.next_due <= today:
            due = tmpl.next_due
            if once(business, f"recurring:{tmpl.pk}:{due}"):
                Expense.objects.create(business=business, branch=tmpl.branch, category=tmpl.category, description=tmpl.description,
                                       amount=tmpl.amount, date=due, payment_method=tmpl.payment_method, recurrence="",
                                       status="pending", recorded_by=tmpl.recorded_by, recurring_parent=tmpl)
                alert(business, kind="recurring_expense", title=f"{tmpl.description} is due: {ksh(tmpl.amount)}",
                      message="A recurring expense was added for approval. Approve it once it is paid.", link="/expenses",
                      owner_channels=False)
                made += 1
            tmpl.next_due = _advance(due, tmpl.recurrence)
            tmpl.save(update_fields=["next_due"])
    return made


# --- runner -------------------------------------------------------------------------------------------------

def run_for_business(business, now=None):
    now = timezone.localtime(now or timezone.now())
    today = now.date()
    cfg = settings_for(business)
    done = {}
    jobs = [
        ("recurring_expenses", lambda: recurring_expenses(business, today)),
        ("low_stock", lambda: cfg.low_stock and now.hour >= 7 and low_stock(business, today)),
        ("expiry", lambda: cfg.expiry and now.hour >= 7 and expiry(business, today, cfg.expiry_days)),
        ("overdue_debts", lambda: cfg.overdue_debts and now.hour >= 9 and overdue_debts(business, today, cfg)),
        ("daily_summary", lambda: cfg.daily_summary and daily_summary(business, now, cfg)),
    ]
    for name, fn in jobs:
        try:
            done[name] = fn() or 0
        except Exception:  # noqa: BLE001 - one failing job must not stop the others
            log.exception("Job %s failed for business %s", name, business.pk)
            done[name] = "error"
    return done


def expire_stale_stk():
    """STK prompts unanswered for 15 minutes: ask Safaricom, else mark failed so the till stops waiting."""
    from mpesa.models import MpesaTransaction
    from mpesa.services import stk_query

    cutoff = timezone.now() - timedelta(minutes=15)
    n = 0
    for tx in MpesaTransaction.objects.filter(kind="stk", status="pending", created_at__lt=cutoff)[:100]:
        stk_query(tx)
        tx.refresh_from_db()
        if tx.status == "pending":
            tx.status, tx.result_desc = "failed", "No response from the customer"
            tx.save(update_fields=["status", "result_desc"])
        n += 1
    return n


def run_all(now=None):
    from etims.services import process_due

    summary = {"etims": process_due(), "stale_stk": expire_stale_stk(), "businesses": 0}
    for b in Business.objects.filter(is_active=True):
        run_for_business(b, now)
        summary["businesses"] += 1
    return summary

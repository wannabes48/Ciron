import calendar
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from core.models import AuditLog

from .models import FEATURES, TRIAL_DAYS, Plan, Subscription, SubscriptionPayment


def add_months(d, n):
    m = d.month - 1 + n
    y = d.year + m // 12
    m = m % 12 + 1
    return d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))


def default_plan():
    return Plan.objects.filter(code="growth").first() or Plan.objects.order_by("sort").first()


def start_trial(business):
    plan = default_plan()
    if plan is None:
        return None
    sub, _ = Subscription.objects.get_or_create(
        business=business, defaults={"plan": plan, "trial_ends": timezone.localdate() + timedelta(days=TRIAL_DAYS)})
    return sub


def subscription_for(business):
    sub = getattr(business, "subscription", None)
    try:
        return sub if sub is not None else start_trial(business)
    except Subscription.DoesNotExist:
        return start_trial(business)


# --- enforcement used by views --------------------------------------------------------------------------------

def require_feature(request, code):
    sub = subscription_for(request.business)
    if sub is not None and not sub.has_feature(code):
        raise PermissionDenied(f"{FEATURES.get(code, code)} is not in the {sub.plan.name} plan. Upgrade in Settings › Billing.")


def check_limit(business, kind):
    """kind: branches | users | products. Raises when creating one more would exceed the plan."""
    sub = subscription_for(business)
    if sub is None or sub.status == "trial":
        return
    limit = {"branches": sub.plan.max_branches, "users": sub.plan.max_users, "products": sub.plan.max_products}[kind]
    if not limit:
        return
    from accounts.models import User
    from catalog.models import Product
    from core.models import Branch

    count = {
        "branches": lambda: Branch.objects.filter(business=business, is_active=True).count(),
        "users": lambda: User.objects.filter(business=business, is_active=True).count(),
        "products": lambda: Product.objects.filter(business=business, is_active=True).count(),
    }[kind]()
    if count >= limit:
        raise ValidationError(f"Your {sub.plan.name} plan allows {limit} {kind}. Upgrade in Settings › Billing to add more.")


# --- payments ---------------------------------------------------------------------------------------------------

def months_for(sub, amount, cycle=None):
    amount = Decimal(amount)
    plan = sub.plan
    if (cycle or sub.billing_cycle) == "yearly" and amount >= plan.yearly_price:
        return 12 * int(amount // plan.yearly_price)
    return int(amount // plan.monthly_price) if plan.monthly_price else 0


@transaction.atomic
def record_payment(business, *, amount, method="mpesa", reference="", months=None, user=None, plan=None, request=None):
    sub = Subscription.objects.select_for_update().get(pk=subscription_for(business).pk)
    if plan is not None and plan != sub.plan:
        sub.plan = plan
    months = months if months is not None else months_for(sub, amount)
    if months < 1:
        raise ValidationError(f"KSh {amount} is less than one month of the {sub.plan.name} plan (KSh {sub.plan.monthly_price}).")
    reference = (reference or "").strip().upper()
    if reference and SubscriptionPayment.objects.filter(method=method, reference=reference).exists():
        raise ValidationError(f"Payment {reference} was already recorded.")
    today = timezone.localdate()
    start = max(today, (sub.paid_until or today) + timedelta(days=1)) if sub.paid_until and sub.paid_until >= today else today
    end = add_months(start, months) - timedelta(days=1)
    pay = SubscriptionPayment.objects.create(business=business, plan=sub.plan, amount=amount, method=method, reference=reference,
                                             months=months, period_start=start, period_end=end, recorded_by=user)
    sub.paid_until = end
    sub.suspended = False
    sub.save()
    AuditLog.log(business, user, "billing.payment", sub, request, amount=amount, months=months, reference=reference)
    return pay

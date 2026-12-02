import os
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import Count, Q, Sum
from django.utils import timezone
from rest_framework import permissions, serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api import HasPermissionCode
from core.models import AuditLog, Business, ContactMessage

from . import services
from .models import FEATURES, Plan, Subscription, SubscriptionPayment


class PlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = Plan
        fields = ["id", "code", "name", "monthly_price", "yearly_price", "max_branches", "max_users", "max_products", "features"]


class PaymentSerializer(serializers.ModelSerializer):
    plan_name = serializers.CharField(source="plan.name", read_only=True)
    business_name = serializers.CharField(source="business.name", read_only=True)

    class Meta:
        model = SubscriptionPayment
        fields = ["id", "business", "business_name", "plan_name", "amount", "method", "reference", "months", "period_start",
                  "period_end", "created_at"]


def subscription_data(sub):
    from accounts.models import User
    from catalog.models import Product
    from core.models import Branch

    b = sub.business
    return {
        "plan": PlanSerializer(sub.plan).data, "status": sub.status, "status_display": dict(Subscription.STATUS)[sub.status],
        "billing_cycle": sub.billing_cycle, "trial_ends": sub.trial_ends, "paid_until": sub.paid_until, "days_left": sub.days_left,
        "writable": sub.writable, "suspended_reason": sub.suspended_reason if sub.suspended else "",
        "usage": {"branches": Branch.objects.filter(business=b, is_active=True).count(),
                  "users": User.objects.filter(business=b, is_active=True).count(),
                  "products": Product.objects.filter(business=b, is_active=True).count()},
        "amount_due": sub.price_for(),
    }


class BillingView(APIView):
    """The shop's own plan and payments. Always reachable, even when the shop is locked for non-payment."""

    permission_classes = [HasPermissionCode]
    allow_when_locked = True

    def get(self, request):
        sub = services.subscription_for(request.business)
        return Response({
            **subscription_data(sub),
            "plans": PlanSerializer(Plan.objects.filter(is_public=True), many=True).data,
            "features": FEATURES,
            "payments": PaymentSerializer(SubscriptionPayment.objects.filter(business=request.business)[:24], many=True).data,
            "pay_to": {"paybill": getattr(settings, "PLATFORM_PAYBILL", ""), "account": request.business.subdomain},
        })

    def post(self, request):
        """Choose a plan and billing cycle: {plan: code, billing_cycle}. Takes effect now; the next payment is at its price."""
        if request.user.role not in ("owner", "super_admin"):
            raise PermissionDenied("Only the shop owner can change the plan.")
        sub = services.subscription_for(request.business)
        plan = Plan.objects.filter(code=request.data.get("plan"), is_public=True).first()
        if plan is None:
            raise ValidationError({"plan": "Choose one of the listed plans."})
        cycle = request.data.get("billing_cycle") or sub.billing_cycle
        if cycle not in ("monthly", "yearly"):
            raise ValidationError({"billing_cycle": "Choose monthly or yearly."})
        sub.plan, sub.billing_cycle = plan, cycle
        sub.save(update_fields=["plan", "billing_cycle", "updated_at"])
        AuditLog.log(request.business, request.user, "billing.plan_changed", sub, request, plan=plan.code, cycle=cycle)
        return self.get(request)


class BillingHookView(APIView):
    """Safaricom C2B confirmation for Ciron's own paybill. Account number = the shop's subdomain."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    def post(self, request, token):
        expected = os.getenv("PLATFORM_BILLING_TOKEN") or getattr(settings, "PLATFORM_BILLING_TOKEN", "")
        if not expected or token != expected:
            return Response({"ResultCode": 1, "ResultDesc": "Unknown"}, status=404)
        body = request.data if isinstance(request.data, dict) else {}
        sub_code = str(body.get("BillRefNumber", "")).strip().lower()
        business = Business.objects.filter(subdomain=sub_code).first()
        if business is not None:
            try:
                services.record_payment(business, amount=Decimal(str(body.get("TransAmount", "0"))), method="mpesa",
                                        reference=str(body.get("TransID", "")))
            except ValidationError:
                pass  # too small or duplicate: visible to the platform team in the payments list
        return Response({"ResultCode": 0, "ResultDesc": "Accepted"})


# --- Platform super-admin console --------------------------------------------------------------------------------

class IsPlatformAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        u = request.user
        return bool(u and u.is_authenticated and u.business_id is None and (u.is_superuser or u.role == "super_admin"))


class PlatformStatsView(APIView):
    permission_classes = [IsPlatformAdmin]

    def get(self, request):
        from sales.models import Sale

        today = timezone.localdate()
        subs = list(Subscription.objects.select_related("plan"))
        by_status = {}
        mrr = Decimal("0")
        for s in subs:
            by_status[s.status] = by_status.get(s.status, 0) + 1
            if s.status in ("active", "past_due"):
                mrr += s.plan.yearly_price / 12 if s.billing_cycle == "yearly" else s.plan.monthly_price
        start = timezone.make_aware(datetime.combine(today, time.min))
        return Response({
            "businesses": Business.objects.count(),
            "signups_30d": Business.objects.filter(created_at__gte=timezone.now() - timedelta(days=30)).count(),
            "by_status": by_status, "mrr": mrr.quantize(Decimal("1")),
            "revenue_30d": SubscriptionPayment.objects.filter(created_at__gte=timezone.now() - timedelta(days=30))
            .aggregate(t=Sum("amount"))["t"] or 0,
            "sales_today": Sale.objects.filter(status="completed", completed_at__gte=start).aggregate(n=Count("id"), t=Sum("total")),
            "open_enquiries": ContactMessage.objects.filter(handled=False).count(),
        })


class PlatformBusinessesView(APIView):
    permission_classes = [IsPlatformAdmin]

    def get(self, request):
        q = request.query_params.get("search", "").strip()
        from django.db.models import OuterRef, Subquery

        from sales.models import Sale

        last = Sale.objects.filter(business=OuterRef("pk"), status="completed").order_by("-completed_at").values("completed_at")[:1]
        qs = Business.objects.select_related("subscription__plan").annotate(
            user_count=Count("users", distinct=True), last_sale=Subquery(last)).order_by("-created_at")
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(subdomain__icontains=q) | Q(phone__icontains=q) | Q(email__icontains=q))
        rows = []
        for b in qs[:500]:
            sub = getattr(b, "subscription", None)
            rows.append({"id": b.id, "name": b.name, "subdomain": b.subdomain, "phone": b.phone, "email": b.email,
                         "created_at": b.created_at, "is_active": b.is_active, "users": b.user_count, "last_sale": b.last_sale,
                         "plan": sub.plan.name if sub else None, "plan_code": sub.plan.code if sub else None,
                         "status": sub.status if sub else "none", "trial_ends": sub.trial_ends if sub else None,
                         "paid_until": sub.paid_until if sub else None})
        status = request.query_params.get("status")
        if status:
            rows = [r for r in rows if r["status"] == status]
        return Response({"results": rows, "plans": PlanSerializer(Plan.objects.all(), many=True).data})


class PlatformBusinessActionView(APIView):
    """POST /platform/businesses/<id>/<action>/ — suspend, activate, extend-trial, record-payment, set-plan."""

    permission_classes = [IsPlatformAdmin]

    def post(self, request, pk, op):
        business = Business.objects.filter(pk=pk).first()
        if business is None:
            raise ValidationError("Shop not found.")
        sub = services.subscription_for(business)
        d = request.data
        if op == "suspend":
            sub.suspended, sub.suspended_reason = True, d.get("reason", "")[:255]
            sub.save()
        elif op == "activate":
            sub.suspended, sub.suspended_reason = False, ""
            sub.save()
            business.is_active = True
            business.save(update_fields=["is_active"])
        elif op == "extend-trial":
            days = int(d.get("days") or 7)
            sub.trial_ends = max(sub.trial_ends or timezone.localdate(), timezone.localdate()) + timedelta(days=days)
            sub.save()
        elif op == "set-plan":
            plan = Plan.objects.filter(code=d.get("plan")).first()
            if plan is None:
                raise ValidationError({"plan": "Unknown plan."})
            sub.plan = plan
            sub.billing_cycle = d.get("billing_cycle") or sub.billing_cycle
            sub.save()
        elif op == "record-payment":
            plan = Plan.objects.filter(code=d.get("plan")).first() if d.get("plan") else None
            services.record_payment(business, amount=Decimal(str(d.get("amount") or 0)), method=d.get("method") or "mpesa",
                                    reference=d.get("reference", ""), months=int(d["months"]) if d.get("months") else None,
                                    user=request.user, plan=plan)
        else:
            raise ValidationError("Unknown action.")
        AuditLog.log(business, request.user, f"platform.{op}", sub, request, **{k: str(v) for k, v in d.items()})
        sub.refresh_from_db()
        return Response(subscription_data(sub))


class PlatformPaymentsView(APIView):
    permission_classes = [IsPlatformAdmin]

    def get(self, request):
        return Response(PaymentSerializer(SubscriptionPayment.objects.select_related("business", "plan")[:300], many=True).data)


class PlatformEnquiriesView(APIView):
    permission_classes = [IsPlatformAdmin]

    def get(self, request):
        qs = ContactMessage.objects.all()
        if request.query_params.get("open"):
            qs = qs.filter(handled=False)
        return Response([{"id": m.id, "name": m.name, "business_name": m.business_name, "phone": m.phone, "email": m.email,
                          "topic": m.get_topic_display(), "message": m.message, "handled": m.handled, "created_at": m.created_at}
                         for m in qs[:300]])

    def post(self, request):
        ContactMessage.objects.filter(pk=request.data.get("id")).update(handled=bool(request.data.get("handled", True)))
        return Response({"ok": True})

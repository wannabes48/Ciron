"""Subscriptions: trial, plan features and limits, read-only after expiry, payments, platform console."""
from datetime import timedelta
from decimal import Decimal as D

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from billing.models import Plan, Subscription
from crm.models import Customer

from .test_flows import Base


class BillingTests(Base):
    def sub(self):
        return Subscription.objects.get(business_id=self.business_id)

    def test_new_shop_gets_trial_with_everything(self):
        r = self.c.get("/api/billing/")
        self.assertEqual((r.data["status"], r.data["plan"]["code"]), ("trial", "growth"))
        self.assertGreaterEqual(r.data["days_left"], 13)
        self.assertEqual(r.data["pay_to"]["account"], "duka")

    def test_starter_plan_limits_and_features(self):
        s = self.sub()
        s.plan, s.paid_until, s.trial_ends = Plan.objects.get(code="starter"), timezone.localdate() + timedelta(days=20), None
        s.save()
        # 1 branch allowed and already used
        self.assertEqual(self.c.post("/api/branches/", {"name": "Town"}, format="json").status_code, 400)
        # credit is not in Starter
        p = self.product()
        cust = Customer.objects.create(business_id=self.business_id, name="Kamau", credit_limit=D("5000"))
        r = self.c.post("/api/sales/checkout/", {"items": [{"product": p["id"], "quantity": 1}], "customer": cust.pk}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("not in the Starter plan", str(r.data))
        # orders are a Wholesale feature
        r = self.c.post("/api/sales-orders/", {"customer": cust.pk, "items": [{"product": p["id"], "quantity": "1"}]}, format="json")
        self.assertEqual(r.status_code, 403)
        # cash sales still work
        self.checkout([{"product": p["id"], "quantity": 1}], [{"method": "cash", "amount": "320"}])

    def test_expired_shop_is_read_only_until_paid(self):
        s = self.sub()
        s.trial_ends = timezone.localdate() - timedelta(days=1)
        s.save()
        self.assertEqual(self.c.get("/api/products/").status_code, 200)
        r = self.c.post("/api/products/", {"name": "x", "unit": self.pcs, "retail_price": "1"}, format="json")
        self.assertEqual(r.status_code, 403)
        self.assertIn("read-only", str(r.data))
        self.assertEqual(self.c.get("/api/backup/").status_code, 200)  # owners can always take their data
        # change plan is allowed while locked, then a paybill payment unlocks the shop
        self.assertEqual(self.c.post("/api/billing/", {"plan": "starter", "billing_cycle": "monthly"}, format="json").status_code, 200)
        with override_settings(PLATFORM_BILLING_TOKEN="tok"):
            hook = APIClient()
            ok = hook.post("/api/hooks/billing/tok/", {"TransID": "RKB1", "TransAmount": "3000", "BillRefNumber": "DUKA"}, format="json")
            self.assertEqual(ok.data["ResultCode"], 0)
            hook.post("/api/hooks/billing/tok/", {"TransID": "RKB1", "TransAmount": "3000", "BillRefNumber": "duka"}, format="json")
            self.assertEqual(hook.post("/api/hooks/billing/bad/", {}, format="json").status_code, 404)
        r = self.c.get("/api/billing/")
        self.assertEqual(r.data["status"], "active")
        self.assertEqual(len(r.data["payments"]), 1)  # duplicate ignored
        self.assertEqual(r.data["payments"][0]["months"], 2)
        r = self.c.post("/api/products/", {"name": "x", "unit": self.pcs, "retail_price": "1"}, format="json")
        self.assertEqual(r.status_code, 201)

    def test_platform_console(self):
        User.objects.create_user(username="root", password="platform-pass-1", business=None, role="super_admin",
                                 is_staff=True, is_superuser=True)
        admin = APIClient()
        tok = admin.post("/api/auth/login/", {"username": "root", "password": "platform-pass-1"}, format="json")
        self.assertEqual(tok.status_code, 200, tok.data)
        admin.credentials(HTTP_AUTHORIZATION=f"Bearer {tok.data['access']}")
        stats = admin.get("/api/platform/stats/").data
        self.assertEqual(stats["businesses"], 1)
        rows = admin.get("/api/platform/businesses/").data["results"]
        self.assertEqual(rows[0]["subdomain"], "duka")
        r = admin.post(f"/api/platform/businesses/{self.business_id}/record-payment/",
                       {"amount": "35000", "method": "bank", "reference": "EFT-9", "months": 12}, format="json")
        self.assertEqual(r.data["status"], "active")
        r = admin.post(f"/api/platform/businesses/{self.business_id}/suspend/", {"reason": "Fraud check"}, format="json")
        self.assertEqual(r.data["status"], "suspended")
        self.assertEqual(self.c.get("/api/products/").status_code, 403)
        self.assertEqual(self.c.get("/api/billing/").status_code, 200)
        admin.post(f"/api/platform/businesses/{self.business_id}/activate/", {}, format="json")
        self.assertEqual(self.c.get("/api/products/").status_code, 200)
        # shop owners cannot use the console
        self.assertEqual(self.c.get("/api/platform/stats/").status_code, 403)

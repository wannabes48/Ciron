"""Wholesale sales orders, partial deliveries and invoicing."""
from decimal import Decimal as D

from crm.models import Customer
from sales.models import Sale

from .test_flows import Base


class SalesOrderTests(Base):
    def setUp(self):
        super().setUp()
        self.p = self.product(name="Sugar 50kg", retail_price="6000", wholesale_price="5500", cost_price="5000",
                              opening_stock="30")
        self.cust = Customer.objects.create(business_id=self.business_id, name="Mlimani Distributors",
                                            category="wholesale", credit_limit=D("200000"), payment_terms_days=30)

    def order(self, quantity="20", **kw):
        r = self.c.post("/api/sales-orders/", {"customer": self.cust.pk, "customer_reference": "LPO-88",
                                               "items": [{"product": self.p["id"], "quantity": quantity}], **kw}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        return r.data

    def test_order_priced_wholesale_then_partial_deliveries_invoice_and_close(self):
        so = self.order()
        self.assertEqual((so["status"], so["total"], so["payment_terms_days"]), ("draft", D("110000.00"), 30))
        self.assertEqual(so["items"][0]["price_rule"], "wholesale")
        # Price list changes after confirmation: the order keeps its agreed price.
        so = self.c.post(f"/api/sales-orders/{so['id']}/confirm/").data
        self.assertEqual(so["status"], "confirmed")
        self.c.patch(f"/api/products/{self.p['id']}/", {"wholesale_price": "5900"}, format="json")
        avail = self.c.get(f"/api/sales-orders/{so['id']}/availability/").data
        self.assertEqual(D(str(avail[str(so["items"][0]["id"])]["on_hand"])), D("30"))

        item = so["items"][0]["id"]
        r = self.c.post(f"/api/sales-orders/{so['id']}/dispatch/", {"lines": [{"item": item, "quantity": "8"}],
                                                                   "driver": "Otieno", "vehicle": "KDA 123A"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        d1 = r.data["delivery"]
        self.assertEqual((r.data["order"]["status"], d1["invoice_total"], d1["invoice_balance"]), ("partial", D("44000.00"), D("44000.00")))
        inv = Sale.objects.get(pk=d1["invoice"])
        self.assertEqual((inv.status, inv.customer_id, inv.items.get().price_rule), ("completed", self.cust.pk, "wholesale"))
        self.assertIsNotNone(inv.due_date)
        self.assertEqual(self.stock(self.p["id"]), D("22"))
        self.assertEqual(Customer.objects.get(pk=self.cust.pk).balance, D("44000.00"))

        # Cannot over-deliver.
        r = self.c.post(f"/api/sales-orders/{so['id']}/dispatch/", {"lines": [{"item": item, "quantity": "13"}]}, format="json")
        self.assertEqual(r.status_code, 400)
        # Second delivery, part-paid by M-Pesa on delivery.
        r = self.c.post(f"/api/sales-orders/{so['id']}/dispatch/", {"lines": [{"item": item, "quantity": "5"}],
                        "payments": [{"method": "mpesa", "amount": "10000", "reference": "SKX1"}]}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(Customer.objects.get(pk=self.cust.pk).balance, D("61500.00"))
        self.assertEqual(r.data["order"]["delivered_total"], D("71500.00"))
        self.assertEqual(r.data["order"]["outstanding_total"], D("38500.00"))

        note = r.data["delivery"]["id"]
        r = self.c.post(f"/api/deliveries/{note}/delivered/", {"received_by_name": "Jane (stores)"}, format="json")
        self.assertEqual((r.data["status"], r.data["received_by_name"]), ("delivered", "Jane (stores)"))
        self.assertEqual(len(self.c.get(f"/api/sales-orders/{so['id']}/deliveries/").data), 2)

        r = self.c.post(f"/api/sales-orders/{so['id']}/close/", {"reason": "Customer cancelled the balance"}, format="json")
        self.assertEqual(r.data["status"], "closed")
        self.assertEqual(self.c.post(f"/api/sales-orders/{so['id']}/dispatch/",
                                     {"lines": [{"item": item, "quantity": "1"}]}, format="json").status_code, 400)

    def test_credit_limit_still_applies_and_draft_rules(self):
        self.cust.credit_limit = D("20000")
        self.cust.save()
        so = self.order(quantity="10")
        # drafts can be edited, confirmed orders cannot
        r = self.c.put(f"/api/sales-orders/{so['id']}/edit/", {"customer": self.cust.pk,
                       "items": [{"product": self.p["id"], "quantity": "6"}]}, format="json")
        self.assertEqual(r.data["total"], D("33000.00"))
        self.c.post(f"/api/sales-orders/{so['id']}/confirm/")
        self.assertEqual(self.c.put(f"/api/sales-orders/{so['id']}/edit/", {"customer": self.cust.pk,
                         "items": [{"product": self.p["id"], "quantity": "1"}]}, format="json").status_code, 400)
        r = self.c.post(f"/api/sales-orders/{so['id']}/dispatch/",
                        {"lines": [{"item": r.data["items"][0]["id"], "quantity": "6"}]}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Credit limit", str(r.data))
        self.assertEqual(self.stock(self.p["id"]), D("30"))  # nothing left the store

    def test_quotation_converts_to_order_at_quoted_price(self):
        q = self.checkout([{"product": self.p["id"], "quantity": 3}], action="quotation", customer=self.cust.pk,
                          sale_type="wholesale")
        self.c.patch(f"/api/products/{self.p['id']}/", {"wholesale_price": "5800"}, format="json")
        r = self.c.post("/api/sales-orders/from-quotation/", {"quotation": q["id"]}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data["total"], r.data["quotation"]), (D("16500.00"), q["id"]))

    def test_cashier_cannot_create_orders(self):
        self.c.post("/api/users/", {"username": "jane", "password": "secret123", "role": "cashier"}, format="json")
        from rest_framework.test import APIClient
        cashier = APIClient()
        tok = cashier.post("/api/auth/login/", {"business": "duka", "username": "jane", "password": "secret123"}, format="json").data
        cashier.credentials(HTTP_AUTHORIZATION=f"Bearer {tok['access']}")
        self.assertEqual(cashier.get("/api/sales-orders/").status_code, 403)

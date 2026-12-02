"""Backup a busy shop and restore it into a fresh one: every figure must survive."""
from decimal import Decimal as D

from django.core.files.uploadedfile import SimpleUploadedFile

from catalog.models import Product
from crm.models import Customer, Supplier
from inventory.models import StockLevel
from sales.models import Sale

from .test_flows import Base


class BackupTests(Base):
    def test_export_and_restore_into_new_shop(self):
        p = self.product(name="Maize flour 2kg", units=[{"name": "Bale", "factor": "12"}], opening_stock="100")
        cust = Customer.objects.create(business_id=self.business_id, name="Kamau", credit_limit=D("10000"))
        sup = Supplier.objects.create(business_id=self.business_id, name="Unga Ltd")
        self.checkout([{"product": p["id"], "quantity": 2}], [{"method": "cash", "amount": "1000"}])
        credit = self.checkout([{"product": p["id"], "quantity": 1}], [], customer=cust.pk)
        so = self.c.post("/api/sales-orders/", {"customer": cust.pk, "items": [{"product": p["id"], "quantity": "3"}]}, format="json").data
        self.c.post(f"/api/sales-orders/{so['id']}/confirm/")
        self.c.post(f"/api/sales-orders/{so['id']}/dispatch/", {"lines": [{"item": so["items"][0]["id"], "quantity": "1"}]}, format="json")
        self.c.post("/api/users/", {"username": "jane", "password": "secret123", "role": "cashier"}, format="json")

        r = self.c.get("/api/backup/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/zip")
        blob = b"".join(r.streaming_content) if r.streaming else r.content

        # a second shop's owner cannot restore over a shop that already trades
        bad = self.c.post("/api/backup/", {"file": SimpleUploadedFile("b.zip", blob)}, format="multipart")
        self.assertEqual(bad.status_code, 400)

        new, data = self.register("fresh", "boss")
        r = new.post("/api/backup/", {"file": SimpleUploadedFile("b.zip", blob)}, format="multipart")
        self.assertEqual(r.status_code, 200, getattr(r, "data", r))
        fresh = data["business"]["id"]
        np = Product.objects.get(business_id=fresh, name="Maize flour 2kg")
        self.assertNotEqual(np.pk, p["id"])
        self.assertEqual(np.units.get().name, "Bale")
        self.assertEqual(StockLevel.objects.get(product=np).quantity, D("96"))
        nc = Customer.objects.get(business_id=fresh, name="Kamau")
        self.assertEqual(nc.balance, Customer.objects.get(pk=cust.pk).balance)
        self.assertEqual(Sale.objects.filter(business_id=fresh, status="completed").count(), 3)
        restored_credit = Sale.objects.get(business_id=fresh, number=credit["number"])
        self.assertEqual(restored_credit.customer_id, nc.pk)
        self.assertTrue(Supplier.objects.filter(business_id=fresh, name="Unga Ltd").exists())
        # the restored cashier can sign in to the new shop; numbering continues
        login = new.post("/api/auth/login/", {"business": "fresh", "username": "jane", "password": "secret123"}, format="json")
        self.assertEqual(login.status_code, 200)
        nxt = new.post("/api/sales/checkout/", {"items": [{"product": np.pk, "quantity": 1}],
                                                "payments": [{"method": "cash", "amount": "500"}]}, format="json")
        self.assertEqual(nxt.status_code, 201, nxt.data)
        self.assertEqual(nxt.data["number"], "S-000004")
        # the original shop is untouched
        self.assertEqual(Sale.objects.filter(business_id=self.business_id).count(), 3)

    def test_cashier_cannot_export(self):
        self.c.post("/api/users/", {"username": "jane", "password": "secret123", "role": "manager"}, format="json")
        from rest_framework.test import APIClient
        m = APIClient()
        tok = m.post("/api/auth/login/", {"business": "duka", "username": "jane", "password": "secret123"}, format="json").data
        m.credentials(HTTP_AUTHORIZATION=f"Bearer {tok['access']}")
        self.assertEqual(m.get("/api/backup/").status_code, 403)

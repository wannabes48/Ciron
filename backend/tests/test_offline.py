"""Offline till support: catalogue download and idempotent re-sent sales."""
from decimal import Decimal as D

from crm.models import Customer
from sales.models import Sale

from .test_flows import Base


class OfflineTests(Base):
    def test_offline_catalog_contents(self):
        p = self.product(units=[{"name": "Carton", "factor": "12", "barcode": "6160000000001"}],
                         price_tiers=[{"min_quantity": "10", "price": "300"}])
        Customer.objects.create(business_id=self.business_id, name="Otieno", category="wholesale")
        r = self.c.get("/api/products/offline_catalog/")
        self.assertEqual(r.status_code, 200)
        prod = next(x for x in r.data["products"] if x["id"] == p["id"])
        self.assertEqual((prod["stock"], prod["units"][0]["barcode"], prod["tiers"][0]["price"]), (D("100"), "6160000000001", D("300.00")))
        self.assertEqual(r.data["customers"][0]["category"], "wholesale")
        self.assertIn("prices_include_vat", r.data["settings"])

    def test_resent_sale_is_not_recorded_twice(self):
        p = self.product()
        body = {"items": [{"product": p["id"], "quantity": 2}], "payments": [{"method": "cash", "amount": "700"}],
                "client_id": "till1-5b1d", "offline_at": "2026-11-22T10:15:00+03:00"}
        first = self.c.post("/api/sales/checkout/", body, format="json")
        self.assertEqual(first.status_code, 201, first.data)
        again = self.c.post("/api/sales/checkout/", body, format="json")
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.data["id"], first.data["id"])
        self.assertEqual(Sale.objects.filter(client_id="till1-5b1d").count(), 1)
        self.assertEqual(self.stock(p["id"]), D("98"))
        self.assertIsNotNone(Sale.objects.get(pk=first.data["id"]).offline_at)

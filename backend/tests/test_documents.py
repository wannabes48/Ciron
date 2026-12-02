"""PDF documents and report exports render and are tenant-scoped."""
from decimal import Decimal as D

from crm.models import Customer, Supplier

from .test_flows import Base


class DocumentTests(Base):
    def test_every_document_renders(self):
        self.c.patch("/api/settings/", {"vat_registered": True, "kra_pin": "P051234567X"}, format="json")
        p = self.product(name="Rice 25kg", wholesale_price="2500", retail_price="2700", opening_stock="50")
        cust = Customer.objects.create(business_id=self.business_id, name="Kamau & Sons <Ltd>", category="wholesale",
                                       credit_limit=D("100000"))
        sale = self.checkout([{"product": p["id"], "quantity": 2}], [{"method": "mpesa", "amount": "1000", "reference": "QWE1"}],
                             customer=cust.pk)
        quote = self.checkout([{"product": p["id"], "quantity": 1}], action="quotation", customer=cust.pk)
        so = self.c.post("/api/sales-orders/", {"customer": cust.pk, "items": [{"product": p["id"], "quantity": "4"}]}, format="json").data
        self.c.post(f"/api/sales-orders/{so['id']}/confirm/")
        dn = self.c.post(f"/api/sales-orders/{so['id']}/dispatch/", {"lines": [{"item": so["items"][0]["id"], "quantity": "1"}]},
                         format="json").data["delivery"]
        sup = Supplier.objects.create(business_id=self.business_id, name="Mwea Millers")
        po = self.c.post("/api/purchase-orders/", {"supplier": sup.pk, "items": [{"product": p["id"], "quantity": "10", "unit_cost": "2000"}]},
                         format="json").data
        for kind, pk in [("invoice", sale["id"]), ("quotation", quote["id"]), ("proforma", so["id"]), ("delivery-note", dn["id"]),
                         ("invoice", dn["invoice"]), ("purchase-order", po["id"]), ("statement", cust.pk)]:
            r = self.c.get(f"/api/documents/{kind}/{pk}/")
            self.assertEqual(r.status_code, 200, (kind, getattr(r, "data", None)))
            self.assertEqual(r["Content-Type"], "application/pdf")
            self.assertTrue(r.content.startswith(b"%PDF"), kind)
        r = self.c.get(f"/api/documents/statement/{cust.pk}/?from=2020-01-01&to=2099-12-31")
        self.assertEqual(r.status_code, 200)
        # other tenants cannot fetch
        other, _ = self.register("other", "boss")
        self.assertEqual(other.get(f"/api/documents/invoice/{sale['id']}/").status_code, 404)

    def test_report_exports(self):
        p = self.product()
        self.checkout([{"product": p["id"], "quantity": 1}], [{"method": "cash", "amount": 500}])
        for fmt, ctype in [("csv", "text/csv"), ("xlsx", "spreadsheetml"), ("pdf", "application/pdf")]:
            r = self.c.get(f"/api/reports/sales/?group=product&export={fmt}")
            self.assertEqual(r.status_code, 200, fmt)
            self.assertIn(ctype, r["Content-Type"])
            r = self.c.get(f"/api/reports/inventory/?type=valuation&export={fmt}")
            self.assertEqual(r.status_code, 200, fmt)
        r = self.c.get("/api/reports/sales/?group=day&export=xlsx")
        self.assertTrue(r.content.startswith(b"PK"))

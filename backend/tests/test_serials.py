"""Serial-tracked products: receive, sell, return, look up."""
from decimal import Decimal as D

from crm.models import Supplier
from inventory.models import SerialNumber

from .test_flows import Base


class SerialTests(Base):
    def test_receive_sell_return_lookup(self):
        p = self.product(name="Tecno Spark 20", retail_price="15000", cost_price="12000", opening_stock="0", track_serials=True)
        sup = Supplier.objects.create(business_id=self.business_id, name="Phone Distributors")
        po = self.c.post("/api/purchase-orders/", {"supplier": sup.pk, "items": [{"product": p["id"], "quantity": "3", "unit_cost": "12000"}]},
                         format="json").data
        item = po["items"][0]["id"]
        self.assertTrue(po["items"][0]["track_serials"])
        r = self.c.post(f"/api/purchase-orders/{po['id']}/receive/", {"lines": [{"item": item, "quantity": "3", "serials": ["IMEI1", "IMEI2"]}]}, format="json")
        self.assertEqual(r.status_code, 400)  # 3 units need 3 serials
        r = self.c.post(f"/api/purchase-orders/{po['id']}/receive/", {"lines": [{"item": item, "quantity": "3", "serials": ["imei1", "IMEI2", "IMEI3"]}]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(SerialNumber.objects.filter(status="in_stock").count(), 3)

        self.checkout([{"product": p["id"], "quantity": 1}], [{"method": "cash", "amount": "15000"}], expect=400)  # no serial
        sale = self.checkout([{"product": p["id"], "quantity": 2, "serials": ["IMEI1", "IMEI2"]}], [{"method": "cash", "amount": "30000"}])
        self.assertEqual(sorted(sale["items"][0]["serials"]), ["IMEI1", "IMEI2"])
        # Already sold serial is refused
        self.checkout([{"product": p["id"], "quantity": 1, "serials": ["IMEI1"]}], [{"method": "cash", "amount": "15000"}], expect=400)
        found = self.c.get("/api/stock/serials/?search=IMEI2").data["results"][0]
        self.assertEqual((found["status"], found["sale_number"]), ("sold", sale["number"]))

        r = self.c.post(f"/api/sales/{sale['id']}/return/", {"items": [{"sale_item": sale["items"][0]["id"], "quantity": "1", "serials": ["IMEI2"]}],
                        "refund_method": "cash", "reason": "Changed mind"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(SerialNumber.objects.get(serial="IMEI2").status, "in_stock")
        self.assertEqual(self.stock(p["id"]), D("2"))

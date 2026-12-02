"""Multi-branch: branch prices, branch-restricted staff, branch comparison report."""
from decimal import Decimal as D

from rest_framework.test import APIClient

from core.models import AuditLog

from .test_flows import Base


class BranchTests(Base):
    def setUp(self):
        super().setUp()
        r = self.c.post("/api/branches/", {"name": "Thika Road", "code": "TRD", "location": "Thika"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.branch2 = r.data["id"]

    def at(self, branch, client=None):
        """Client headers for working at a branch."""
        client = client or self.c
        client.credentials(**{**client._credentials, "HTTP_X_BRANCH": str(branch)})
        return client

    def login(self, username):
        c = APIClient()
        tok = c.post("/api/auth/login/", {"business": "duka", "username": username, "password": "secret123"}, format="json").data
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {tok['access']}")
        return c

    def test_branch_prices_apply_only_at_that_branch(self):
        p = self.product(retail_price="320", wholesale_price="290", min_price="300",
                         units=[{"name": "Carton", "factor": "12"}, {"name": "Dozen", "factor": "12", "retail_price": "3500"}],
                         branch_prices=[{"branch": self.branch2, "retail_price": "350", "min_price": "330"}])
        self.assertEqual(len(p["branch_prices"]), 1)
        carton, dozen = p["units"][0]["id"], p["units"][1]["id"]

        def preview(items, branch):
            r = self.at(branch).post("/api/sales/price_preview/", {"items": items}, format="json")
            self.assertEqual(r.status_code, 200, r.data)
            return r.data["lines"]

        self.assertEqual(preview([{"product": p["id"], "quantity": 1}], self.branch_id)[0]["unit_price"], D("320"))
        lines = preview([{"product": p["id"], "quantity": 1}, {"product": p["id"], "unit": carton, "quantity": 1},
                         {"product": p["id"], "unit": dozen, "quantity": 1}], self.branch2)
        # base and derived packs follow the branch price; a pack with its own fixed price keeps it
        self.assertEqual([l["unit_price"] for l in lines], [D("350"), D("4200"), D("3500")])
        # wholesale price not overridden at the branch -> product's wholesale price
        r = self.at(self.branch2).post("/api/sales/price_preview/", {"items": [{"product": p["id"], "quantity": 1}],
                                                                     "sale_type": "wholesale"}, format="json")
        self.assertEqual(r.data["lines"][0]["unit_price"], D("290"))

        # POS endpoints show the branch's prices; the product endpoint keeps head-office prices
        pos = self.at(self.branch2).get("/api/products/pos_search/", {"q": "Cooking"}).data["results"][0]
        self.assertEqual((D(pos["retail_price"]), D(pos["min_price"])), (D("350"), D("330")))
        prod = self.c.get(f"/api/products/{p['id']}/").data
        self.assertEqual((D(prod["retail_price"]), D(prod["branch_price"]["retail_price"])), (D("320"), D("350")))
        offline = self.at(self.branch2).get("/api/products/offline_catalog/").data["products"][0]
        self.assertEqual(offline["retail_price"], D("350"))

        # checkout at branch 2 charges the branch price
        t = self.c.post("/api/stock/transfers/", {"from_branch": self.branch_id, "to_branch": self.branch2, "items": [
            {"product": p["id"], "quantity": "10"}]}, format="json").data
        self.c.post(f"/api/stock/transfers/{t['id']}/dispatch_goods/")
        self.c.post(f"/api/stock/transfers/{t['id']}/receive/")
        sale = self.at(self.branch2).post("/api/sales/checkout/", {"items": [{"product": p["id"], "quantity": 1}],
                                                                  "payments": [{"method": "cash", "amount": 350}]}, format="json")
        self.assertEqual(sale.status_code, 201, sale.data)
        self.assertEqual(D(sale.data["total"]), D("350"))

        # editing branch prices is audited; an empty override row is dropped
        r = self.c.patch(f"/api/products/{p['id']}/", {"branch_prices": [
            {"branch": self.branch2, "retail_price": "360"}, {"branch": self.branch_id}]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual([D(b["retail_price"]) for b in r.data["branch_prices"]], [D("360")])
        self.assertTrue(AuditLog.objects.filter(action="product.updated", details__has_key="branch_prices").exists())

    def test_branch_price_validation(self):
        p = self.product(retail_price="320")
        bad = self.c.patch(f"/api/products/{p['id']}/", {"branch_prices": [
            {"branch": self.branch2, "retail_price": "200", "min_price": "250"}]}, format="json")
        self.assertEqual(bad.status_code, 400)
        dup = self.c.patch(f"/api/products/{p['id']}/", {"branch_prices": [
            {"branch": self.branch2, "retail_price": "330"}, {"branch": self.branch2, "retail_price": "340"}]}, format="json")
        self.assertEqual(dup.status_code, 400)
        other, data = self.register("other", "boss")
        foreign = self.c.patch(f"/api/products/{p['id']}/", {"branch_prices": [
            {"branch": data["branches"][0]["id"], "retail_price": "330"}]}, format="json")
        self.assertEqual(foreign.status_code, 400)

    def test_default_branch_must_be_assigned(self):
        r = self.c.post("/api/users/", {"username": "jo", "password": "secret123", "role": "cashier",
                                        "branches": [self.branch2], "default_branch": self.branch_id}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("default_branch", r.data)

    def test_restricted_accountant_sees_only_assigned_branches(self):
        p = self.product()
        self.checkout([{"product": p["id"], "quantity": 1}], [{"method": "cash", "amount": 320}])
        r = self.c.post("/api/users/", {"username": "acc", "password": "secret123", "role": "accountant",
                                        "branches": [self.branch2], "default_branch": self.branch2}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        acc = self.login("acc")
        self.assertEqual(acc.get("/api/reports/sales/", {"branch": self.branch_id}).status_code, 403)
        d = acc.get("/api/reports/dashboard/", {"branch": "all"}).data
        self.assertEqual(d["sales"]["today"], D("0.00"))  # the sale was at the main branch
        cmp = acc.get("/api/reports/branches/").data
        self.assertEqual([r["branch"] for r in cmp["rows"]], [self.branch2])
        self.assertEqual(self.c.get("/api/reports/sales/", {"branch": "nope"}).status_code, 400)

    def test_branch_comparison(self):
        p = self.product(retail_price="320", cost_price="250")
        self.checkout([{"product": p["id"], "quantity": 2}], [{"method": "cash", "amount": 640}])
        self.c.post("/api/expenses/", {"category": self.c.get("/api/expense-categories/").data[0]["id"],
                                       "description": "Rent", "amount": "100"}, format="json")
        t = self.c.post("/api/stock/transfers/", {"from_branch": self.branch_id, "to_branch": self.branch2, "items": [
            {"product": p["id"], "quantity": "10"}]}, format="json").data
        self.c.post(f"/api/stock/transfers/{t['id']}/dispatch_goods/")
        self.c.post(f"/api/stock/transfers/{t['id']}/receive/")
        self.at(self.branch2).post("/api/sales/checkout/", {"items": [{"product": p["id"], "quantity": 1}],
                                                           "payments": [{"method": "cash", "amount": 320}]}, format="json")
        self.c.post("/api/users/", {"username": "jo", "password": "secret123", "role": "cashier",
                                    "branches": [self.branch2], "default_branch": self.branch2}, format="json")

        r = self.c.get("/api/reports/branches/")
        self.assertEqual(r.status_code, 200, r.data)
        rows = {row["branch"]: row for row in r.data["rows"]}
        main, thika = rows[self.branch_id], rows[self.branch2]
        self.assertEqual((main["sales"], main["gross_profit"], main["expenses"], main["net_profit"]),
                         (D("640.00"), D("140.00"), D("100.00"), D("40.00")))
        self.assertEqual((thika["sales"], thika["transactions"], thika["transfers_in"], thika["staff"]),
                         (D("320.00"), 1, 1, 1))
        self.assertEqual(main["transfers_out"], 1)
        self.assertEqual(thika["stock_value"], D("2250.00"))  # 9 left x 250
        self.assertEqual((main["share"], thika["share"]), (66.7, 33.3))
        tot = r.data["totals"]
        self.assertEqual((tot["sales"], tot["net_profit"], tot["transactions"]), (D("960.00"), D("110.00"), 2))
        csv = self.c.get("/api/reports/branches/", {"export": "csv"})
        self.assertEqual(csv["Content-Type"], "text/csv")
        self.assertIn(b"All branches", csv.content)

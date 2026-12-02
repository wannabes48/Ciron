"""KRA eTIMS (OSCU) submission with KRA mocked."""
from unittest import mock


from etims.models import EtimsConfig, EtimsInvoice
from etims.services import process_due
from sales.models import Sale

from .test_flows import Base


class FakeResp:
    def __init__(self, data, status=200):
        self._data, self.status_code = data, status

    def json(self):
        return self._data


INIT_OK = {"resultCd": "000", "resultMsg": "ok", "data": {"info": {"cmcKey": "CMC-123", "sdcId": "KRACU0100000001", "mrcNo": "WIS01"}}}
SIGN_OK = {"resultCd": "000", "resultMsg": "ok", "data": {"rcptNo": 41, "intrlData": "ABCD", "rcptSign": "SIGN0001XYZ",
                                                          "totRcptNo": 41, "vsdcRcptPbctDate": "20261122152200", "sdcId": "KRACU0100000001"}}


class EtimsTests(Base):
    def setUp(self):
        super().setUp()
        self.c.patch("/api/settings/", {"vat_registered": True, "kra_pin": "P051234567X"}, format="json")
        self.p = self.product()

    def configure(self, post):
        post.return_value = FakeResp(INIT_OK)
        r = self.c.put("/api/etims/config/", {"tin": "P051234567X", "device_serial": "DVC-1", "enabled": True}, format="json")
        self.assertFalse(r.data["enabled"])  # cannot enable before initialising
        r = self.c.post("/api/etims/config/")
        self.assertTrue(r.data["initialized"], r.data)
        self.assertEqual(post.call_args.kwargs["json"]["dvcSrlNo"], "DVC-1")
        r = self.c.put("/api/etims/config/", {"enabled": True}, format="json")
        self.assertTrue(r.data["enabled"])

    @mock.patch("etims.services.requests.post")
    def test_sale_is_signed_and_return_sent_as_credit_note(self, post):
        self.configure(post)
        with self.captureOnCommitCallbacks(execute=True):
            sale = self.checkout([{"product": self.p["id"], "quantity": 2}], [{"method": "mpesa", "amount": "640", "reference": "QQ1"}])
        rec = EtimsInvoice.objects.get(sale_id=sale["id"])
        self.assertEqual((rec.status, rec.invoice_no), ("pending", 1))

        post.return_value = FakeResp(SIGN_OK)
        self.assertEqual(process_due(), 1)
        rec.refresh_from_db()
        self.assertEqual((rec.status, rec.signature, rec.cu_invoice_number), ("success", "SIGN0001XYZ", "KRACU0100000001/41"))
        self.assertIn("P051234567X00SIGN0001XYZ", rec.qr_url)
        sent = post.call_args.kwargs["json"]
        self.assertEqual(post.call_args.kwargs["headers"]["cmcKey"], "CMC-123")
        self.assertEqual((sent["rcptTyCd"], sent["pmtTyCd"], sent["totAmt"], sent["taxAmtB"]), ("S", "06", 640.0, 88.28))
        self.assertEqual(Sale.objects.get(pk=sale["id"]).etims_invoice_number, "KRACU0100000001/41")
        detail = self.c.get(f"/api/sales/{sale['id']}/").data
        self.assertEqual(detail["etims"]["status"], "success")

        with self.captureOnCommitCallbacks(execute=True):
            r = self.c.post(f"/api/sales/{sale['id']}/return/", {"items": [{"sale_item": detail["items"][0]["id"], "quantity": "1"}],
                            "refund_method": "cash", "reason": "Damaged"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        cn = EtimsInvoice.objects.get(kind="credit_note")
        self.assertEqual(cn.invoice_no, 2)
        process_due()
        sent = post.call_args.kwargs["json"]
        self.assertEqual((sent["rcptTyCd"], sent["orgInvcNo"], sent["totAmt"]), ("R", 1, 320.0))

    @mock.patch("etims.services.requests.post")
    def test_kra_down_retries_with_backoff_then_manual_resend(self, post):
        self.configure(post)
        with self.captureOnCommitCallbacks(execute=True):
            sale = self.checkout([{"product": self.p["id"], "quantity": 1}], [{"method": "cash", "amount": "320"}])
        import requests
        post.side_effect = requests.ConnectionError("timeout")
        process_due()
        rec = EtimsInvoice.objects.get(sale_id=sale["id"])
        self.assertEqual((rec.status, rec.attempts), ("pending", 1))
        self.assertIn("could not be reached", rec.error)
        self.assertEqual(process_due(), 0)  # not due again yet
        post.side_effect = None
        post.return_value = FakeResp(SIGN_OK)
        r = self.c.post(f"/api/etims/invoices/{rec.pk}/send/")
        self.assertEqual(r.data["status"], "success")

    def test_no_records_without_etims(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.checkout([{"product": self.p["id"], "quantity": 1}], [{"method": "cash", "amount": "320"}])
        self.assertFalse(EtimsInvoice.objects.exists())

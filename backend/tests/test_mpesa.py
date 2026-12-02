"""M-Pesa Daraja: STK push, callbacks, C2B, code reuse protection. Safaricom is mocked."""
from decimal import Decimal as D
from unittest import mock

from django.test import override_settings
from rest_framework.test import APIClient

from crm.models import Customer
from mpesa.models import MpesaConfig, MpesaTransaction

from .test_flows import Base


class FakeResp:
    def __init__(self, status, data):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


@override_settings(PUBLIC_BASE_URL="https://api.example.test")
class MpesaTests(Base):
    def setUp(self):
        super().setUp()
        r = self.c.put("/api/mpesa/config/", {"shortcode": "174379", "consumer_key": "ck", "consumer_secret": "cs",
                                              "passkey": "pk", "environment": "sandbox"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(r.data["configured"])
        self.assertNotIn("consumer_secret", r.data)
        self.cfg = MpesaConfig.objects.get(business_id=self.business_id)
        self.p = self.product()

    def test_secrets_are_encrypted_at_rest(self):
        from django.db import connection
        with connection.cursor() as cur:
            cur.execute("SELECT consumer_secret FROM mpesa_mpesaconfig WHERE id=%s", [self.cfg.pk])
            stored = cur.fetchone()[0]
        self.assertNotEqual(stored, "cs")
        self.assertEqual(MpesaConfig.objects.get(pk=self.cfg.pk).consumer_secret, "cs")
        # Blank secret on update keeps the stored value
        self.c.put("/api/mpesa/config/", {"consumer_secret": "", "shortcode": "600000"}, format="json")
        cfg = MpesaConfig.objects.get(pk=self.cfg.pk)
        self.assertEqual((cfg.consumer_secret, cfg.shortcode), ("cs", "600000"))

    @mock.patch("mpesa.services.requests.post")
    @mock.patch("mpesa.services.requests.get")
    def test_stk_push_callback_and_sale(self, get, post):
        get.return_value = FakeResp(200, {"access_token": "tok", "expires_in": "3599"})
        post.return_value = FakeResp(200, {"ResponseCode": "0", "MerchantRequestID": "m1", "CheckoutRequestID": "ws_CO_1",
                                           "CustomerMessage": "Success"})
        r = self.c.post("/api/mpesa/transactions/stk/", {"phone": "0712 345 678", "amount": "319.50"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data["status"], r.data["amount"], r.data["phone"]), ("pending", D("320.00"), "254712345678"))
        sent = post.call_args.kwargs["json"]
        self.assertEqual((sent["Amount"], sent["PartyB"], sent["TransactionType"]), (320, "174379", "CustomerPayBillOnline"))
        self.assertTrue(sent["CallBackURL"].startswith("https://api.example.test/api/hooks/pay/"))

        hook = APIClient()
        url = f"/api/hooks/pay/{self.cfg.callback_token}/stk/"
        body = {"Body": {"stkCallback": {"MerchantRequestID": "m1", "CheckoutRequestID": "ws_CO_1", "ResultCode": 0,
                "ResultDesc": "ok", "CallbackMetadata": {"Item": [{"Name": "Amount", "Value": 320},
                {"Name": "MpesaReceiptNumber", "Value": "SKL4F7H2QX"}, {"Name": "TransactionDate", "Value": 20261122152200},
                {"Name": "PhoneNumber", "Value": 254712345678}]}}}}
        self.assertEqual(hook.post(url, body, format="json").data["ResultCode"], 0)
        self.assertEqual(hook.post(url, body, format="json").status_code, 200)  # Safaricom retry is harmless
        tx = self.c.get(f"/api/mpesa/transactions/{r.data['id']}/").data
        self.assertEqual((tx["status"], tx["receipt_number"], tx["claimed"]), ("success", "SKL4F7H2QX", False))

        # Amount above what was paid is refused
        self.checkout([{"product": self.p["id"], "quantity": 2}], [{"method": "mpesa", "amount": "640", "reference": "skl4f7h2qx"}], expect=400)
        sale = self.checkout([{"product": self.p["id"], "quantity": 1}], [{"method": "mpesa", "amount": "320", "reference": "skl4f7h2qx"}])
        self.assertEqual(sale["payments"][0]["reference"], "SKL4F7H2QX")
        tx = MpesaTransaction.objects.get(receipt_number="SKL4F7H2QX")
        self.assertEqual(tx.payment.sale_id, sale["id"])
        # The same code cannot pay twice
        r = self.c.post("/api/sales/checkout/", {"items": [{"product": self.p["id"], "quantity": 1}],
                        "payments": [{"method": "mpesa", "amount": "320", "reference": "SKL4F7H2QX"}]}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("already used", str(r.data))

    @mock.patch("mpesa.services.requests.post")
    @mock.patch("mpesa.services.requests.get")
    def test_cancelled_prompt(self, get, post):
        get.return_value = FakeResp(200, {"access_token": "tok", "expires_in": "3599"})
        post.return_value = FakeResp(200, {"ResponseCode": "0", "MerchantRequestID": "m2", "CheckoutRequestID": "ws_CO_2"})
        tx = self.c.post("/api/mpesa/transactions/stk/", {"phone": "0712345678", "amount": "50"}, format="json").data
        APIClient().post(f"/api/hooks/pay/{self.cfg.callback_token}/stk/", {"Body": {"stkCallback": {
            "CheckoutRequestID": "ws_CO_2", "ResultCode": 1032, "ResultDesc": "Request cancelled by user"}}}, format="json")
        self.assertEqual(self.c.get(f"/api/mpesa/transactions/{tx['id']}/").data["status"], "cancelled")

    def test_c2b_confirmation_claimed_by_debt_payment(self):
        cust = Customer.objects.create(business_id=self.business_id, name="Otieno", credit_limit=D("5000"))
        self.checkout([{"product": self.p["id"], "quantity": 2}], [], customer=cust.pk)
        hook = APIClient()
        url = f"/api/hooks/pay/{self.cfg.callback_token}/c2b/confirm/"
        body = {"TransactionType": "Pay Bill", "TransID": "RKT1ABC234", "TransTime": "20261122101500", "TransAmount": "500.00",
                "BusinessShortCode": "174379", "BillRefNumber": "Otieno", "MSISDN": "254722000002", "FirstName": "JOHN", "LastName": "OTIENO"}
        self.assertEqual(hook.post(url, body, format="json").data["ResultCode"], 0)
        hook.post(url, body, format="json")  # duplicate delivery
        self.assertEqual(MpesaTransaction.objects.filter(receipt_number="RKT1ABC234").count(), 1)
        unclaimed = self.c.get("/api/mpesa/transactions/?unclaimed=1").data["results"]
        self.assertEqual([t["receipt_number"] for t in unclaimed], ["RKT1ABC234"])
        r = self.c.post(f"/api/customers/{cust.pk}/receive_payment/", {"amount": "500", "method": "mpesa", "reference": "RKT1ABC234"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self.c.get("/api/mpesa/transactions/?unclaimed=1").data["results"], [])
        self.assertEqual(Customer.objects.get(pk=cust.pk).balance, D("140.00"))
        # Unknown token is rejected; validation always accepts
        self.assertEqual(hook.post("/api/hooks/pay/nope/c2b/confirm/", body, format="json").status_code, 404)
        self.assertEqual(hook.post(f"/api/hooks/pay/{self.cfg.callback_token}/c2b/validate/", body, format="json").data["ResultCode"], 0)

    def test_phone_validation_and_cashier_access(self):
        r = self.c.post("/api/mpesa/transactions/stk/", {"phone": "12345", "amount": "50"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.c.post("/api/users/", {"username": "jane", "password": "secret123", "role": "cashier"}, format="json")
        cashier = APIClient()
        tok = cashier.post("/api/auth/login/", {"business": "duka", "username": "jane", "password": "secret123"}, format="json").data
        cashier.credentials(HTTP_AUTHORIZATION=f"Bearer {tok['access']}")
        self.assertEqual(cashier.get("/api/mpesa/transactions/?unclaimed=1").status_code, 200)
        self.assertEqual(cashier.get("/api/mpesa/config/").status_code, 403)

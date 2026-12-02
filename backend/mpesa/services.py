"""Safaricom Daraja: OAuth, STK Push (Lipa na M-Pesa Online), STK query, C2B URL registration and callbacks.

Each shop uses its own Daraja app and shortcode, so payments settle straight into the shop's paybill or
till. Ciron only records and matches them.
"""
import base64
import logging
import re
from datetime import datetime
from decimal import Decimal

import requests
from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from core.live import broadcast

from .models import MpesaConfig, MpesaTransaction

log = logging.getLogger(__name__)
TIMEOUT = 30


class DarajaError(Exception):
    pass


def normalize_phone(phone: str) -> str:
    """0712 345 678 / +254712345678 / 712345678 → 254712345678."""
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("0") and len(digits) == 10:
        digits = "254" + digits[1:]
    elif len(digits) == 9 and digits[0] in "17":
        digits = "254" + digits
    if not re.fullmatch(r"254[17]\d{8}", digits):
        raise ValidationError({"phone": "Enter a Safaricom number like 0712 345 678."})
    return digits


def public_url(path: str) -> str:
    base = getattr(settings, "PUBLIC_BASE_URL", "").rstrip("/")
    if not base:
        raise ValidationError("PUBLIC_BASE_URL is not set, so Safaricom cannot reach Ciron. Set it in the server .env.")
    return f"{base}{path}"


def callback_urls(config: MpesaConfig) -> dict:
    # Safaricom rejects callback URLs containing words like "mpesa" or "safaricom", hence /hooks/pay/.
    t = config.callback_token
    return {
        "stk": public_url(f"/api/hooks/pay/{t}/stk/"),
        "confirmation": public_url(f"/api/hooks/pay/{t}/c2b/confirm/"),
        "validation": public_url(f"/api/hooks/pay/{t}/c2b/validate/"),
    }


# --- HTTP ---------------------------------------------------------------------------------------------

def _post(url, json, token):
    r = requests.post(url, json=json, headers={"Authorization": f"Bearer {token}"}, timeout=TIMEOUT)
    try:
        data = r.json()
    except ValueError:
        raise DarajaError(f"Safaricom returned an unreadable response ({r.status_code}).")
    if r.status_code >= 400:
        raise DarajaError(data.get("errorMessage") or data.get("ResponseDescription") or f"Safaricom error {r.status_code}")
    return data


def access_token(config: MpesaConfig) -> str:
    key = f"daraja-token:{config.pk}:{config.updated_at.timestamp() if config.updated_at else 0}"
    token = cache.get(key)
    if token:
        return token
    if not config.is_configured:
        raise DarajaError("M-Pesa is not set up. Add the Daraja consumer key and secret in Settings.")
    r = requests.get(f"{config.base_url}/oauth/v1/generate", params={"grant_type": "client_credentials"},
                     auth=(config.consumer_key, config.consumer_secret), timeout=TIMEOUT)
    if r.status_code != 200:
        raise DarajaError("Safaricom rejected the consumer key or secret. Check them in Settings.")
    data = r.json()
    token = data["access_token"]
    cache.set(key, token, int(data.get("expires_in", 3599)) - 60)
    return token


def _password(config, ts):
    return base64.b64encode(f"{config.shortcode}{config.passkey}{ts}".encode()).decode()


def _timestamp():
    return timezone.localtime().strftime("%Y%m%d%H%M%S")


# --- STK push -------------------------------------------------------------------------------------------

def stk_push(*, business, branch, user, phone, amount, reference="Ciron", description="Payment"):
    config = getattr(business, "mpesa", None)
    if config is None or not config.stk_enabled:
        raise ValidationError("M-Pesa prompts are not set up for this shop. Enter the code from the customer's SMS instead.")
    if not config.passkey:
        raise ValidationError("Add the Lipa na M-Pesa passkey in Settings to send payment prompts.")
    amount = Decimal(amount)
    if amount < 1:
        raise ValidationError({"amount": "M-Pesa amounts start at KSh 1."})
    phone = normalize_phone(phone)
    whole = int(amount.to_integral_value(rounding="ROUND_CEILING"))
    ts = _timestamp()
    buy_goods = config.shortcode_type == "till"
    payload = {
        "BusinessShortCode": config.shortcode,
        "Password": _password(config, ts),
        "Timestamp": ts,
        "TransactionType": "CustomerBuyGoodsOnline" if buy_goods else "CustomerPayBillOnline",
        "Amount": whole,
        "PartyA": phone,
        "PartyB": (config.till_number or config.shortcode) if buy_goods else config.shortcode,
        "PhoneNumber": phone,
        "CallBackURL": callback_urls(config)["stk"],
        "AccountReference": (reference or "Ciron")[:12],
        "TransactionDesc": (description or "Payment")[:13],
    }
    try:
        data = _post(f"{config.base_url}/mpesa/stkpush/v1/processrequest", payload, access_token(config))
    except (DarajaError, requests.RequestException) as e:
        raise ValidationError(f"The payment prompt was not sent: {e}")
    if str(data.get("ResponseCode")) != "0":
        raise ValidationError(data.get("ResponseDescription") or data.get("CustomerMessage") or "Safaricom did not accept the request.")
    return MpesaTransaction.objects.create(
        business=business, branch=branch, kind="stk", phone=phone, amount=Decimal(whole), account_reference=payload["AccountReference"],
        merchant_request_id=data.get("MerchantRequestID", ""), checkout_request_id=data.get("CheckoutRequestID", ""),
        created_by=user, raw={"request": {k: v for k, v in payload.items() if k != "Password"}, "response": data})


def stk_query(tx: MpesaTransaction):
    """Ask Safaricom for the result when the callback is late (e.g. the server was unreachable)."""
    if tx.status != "pending" or not tx.checkout_request_id:
        return tx
    config = tx.business.mpesa
    ts = _timestamp()
    try:
        data = _post(f"{config.base_url}/mpesa/stkpushquery/v1/query", {
            "BusinessShortCode": config.shortcode, "Password": _password(config, ts), "Timestamp": ts,
            "CheckoutRequestID": tx.checkout_request_id}, access_token(config))
    except (DarajaError, requests.RequestException):
        return tx  # still processing on Safaricom's side; try again later
    code = str(data.get("ResultCode", ""))
    if code == "":
        return tx
    if code != "0":
        _finish_failed(tx, code, data.get("ResultDesc", ""))
    # Success arrives with the receipt number only in the callback; the query just confirms it went through.
    return tx


def _finish_failed(tx, code, desc):
    tx.status = "cancelled" if code == "1032" else "failed"
    tx.result_code = code
    tx.result_desc = desc[:255]
    tx.save(update_fields=["status", "result_code", "result_desc"])
    broadcast(tx.business_id, "mpesa", id=tx.pk, status=tx.status, amount=str(tx.amount))


def _parse_time(v):
    try:
        return timezone.make_aware(datetime.strptime(str(v), "%Y%m%d%H%M%S"))
    except (TypeError, ValueError):
        return timezone.now()


@transaction.atomic
def handle_stk_callback(config: MpesaConfig, body: dict):
    cb = (body.get("Body") or {}).get("stkCallback") or {}
    tx = (MpesaTransaction.objects.select_for_update()
          .filter(business=config.business, checkout_request_id=cb.get("CheckoutRequestID", "")).first())
    if tx is None:
        log.warning("STK callback for unknown CheckoutRequestID %s", cb.get("CheckoutRequestID"))
        return None
    tx.raw = {**tx.raw, "callback": body}
    code = str(cb.get("ResultCode", ""))
    if code != "0":
        tx.save(update_fields=["raw"])
        _finish_failed(tx, code, cb.get("ResultDesc", ""))
        return tx
    meta = {i.get("Name"): i.get("Value") for i in (cb.get("CallbackMetadata") or {}).get("Item", [])}
    tx.status = "success"
    tx.result_code = "0"
    tx.result_desc = (cb.get("ResultDesc") or "")[:255]
    tx.receipt_number = str(meta.get("MpesaReceiptNumber", "")).upper()
    tx.amount = Decimal(str(meta.get("Amount", tx.amount)))
    tx.transaction_time = _parse_time(meta.get("TransactionDate"))
    if meta.get("PhoneNumber"):
        tx.phone = str(meta["PhoneNumber"])
    try:
        with transaction.atomic():
            tx.save()
    except IntegrityError:  # Safaricom retried a callback we already stored
        pass
    broadcast(config.business_id, "mpesa", id=tx.pk, status=tx.status, amount=str(tx.amount), code=tx.receipt_number)
    return tx


# --- C2B (customer pays the paybill/till directly) ---------------------------------------------------------

def register_c2b(config: MpesaConfig):
    urls = callback_urls(config)
    try:
        data = _post(f"{config.base_url}/mpesa/c2b/v1/registerurl", {
            "ShortCode": config.till_number if config.shortcode_type == "till" and config.till_number else config.shortcode,
            "ResponseType": "Completed",
            "ConfirmationURL": urls["confirmation"], "ValidationURL": urls["validation"]}, access_token(config))
    except (DarajaError, requests.RequestException) as e:
        raise ValidationError(f"Registration failed: {e}")
    config.c2b_registered_at = timezone.now()
    config.save(update_fields=["c2b_registered_at"])
    return data


@transaction.atomic
def handle_c2b_confirmation(config: MpesaConfig, body: dict):
    code = str(body.get("TransID", "")).upper()
    if not code:
        return None
    existing = MpesaTransaction.objects.filter(business=config.business, receipt_number=code).first()
    if existing:
        return existing
    name = " ".join(x for x in (body.get("FirstName"), body.get("MiddleName"), body.get("LastName")) if x)
    broadcast(config.business_id, "mpesa", status="success", amount=str(body.get("TransAmount", "")), code=code, payer=name)
    return MpesaTransaction.objects.create(
        business=config.business, kind="c2b", status="success", phone=str(body.get("MSISDN", ""))[:20], payer_name=name[:120],
        amount=Decimal(str(body.get("TransAmount", "0"))), account_reference=str(body.get("BillRefNumber", ""))[:40],
        receipt_number=code, transaction_time=_parse_time(body.get("TransTime")), result_code="0", raw=body)


# --- Matching payments to M-Pesa records ---------------------------------------------------------------------

def check_code_available(business, code, amount=None):
    """Called before a payment with an M-Pesa code is saved. Blocks a code being used twice and, when we
    received the payment ourselves, an amount larger than what was paid."""
    from sales.models import Payment

    code = (code or "").strip().upper()
    used = Payment.objects.filter(business=business, method="mpesa", reference__iexact=code, amount__gt=0).select_related("sale").first()
    if used is not None:
        where = f"sale {used.sale.number}" if used.sale_id else "a debt payment"
        raise ValidationError({"payments": f"M-Pesa code {code} was already used on {where}."})
    tx = MpesaTransaction.objects.filter(business=business, receipt_number=code, status="success").first()
    if tx is not None and amount is not None and Decimal(amount) > tx.amount:
        raise ValidationError({"payments": f"M-Pesa code {code} was for KSh {tx.amount}, less than KSh {Decimal(amount)}."})
    return tx


def link_payment(payment, user=None):
    """After saving an M-Pesa Payment, mark the matching M-Pesa record as claimed."""
    if payment.method != "mpesa" or not payment.reference:
        return None
    updated = (MpesaTransaction.objects.filter(business=payment.business, receipt_number=payment.reference.upper(),
                                               payment__isnull=True)
               .update(payment=payment, claimed_at=timezone.now(), claimed_by=user))
    return updated

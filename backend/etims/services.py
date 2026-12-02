"""KRA eTIMS via the OSCU (Online Sales Control Unit) API.

Flow:
1. The shop registers for eTIMS (OSCU) with KRA and receives a device serial number for its branch.
2. `initialize()` calls selectInitOsdcInfo once and stores the communication key (cmcKey).
3. Every completed sale gets an EtimsInvoice row (status pending) when the transaction commits; the job
   runner (`python manage.py run_jobs`) or "Send now" submits it with saveTrnsSalesOsdc and stores the
   signature, CU invoice number and receipt QR link, retrying with back-off if KRA is unreachable.
4. Returns are sent as credit notes referencing the original invoice.

Item registration (saveItems) is done lazily: items are reported with code derived from the product id and
the product's UNSPSC class (or the business default).
"""
import logging
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

import requests
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import EtimsConfig, EtimsInvoice

log = logging.getLogger(__name__)
TIMEOUT = 30
TWO = Decimal("0.01")
MAX_ATTEMPTS = 12

# Ciron product tax type → KRA tax category. A=exempt, B=16% standard, C=zero-rated, D=non-VAT, E=8%.
TAX_CODE = {"exempt": "A", "standard": "B", "zero": "C"}
PAYMENT_CODE = {"cash": "01", "credit": "02", "mpesa": "06", "card": "05", "bank": "04", "cheque": "03"}


class EtimsError(Exception):
    pass


def _d(v):
    return Decimal(v).quantize(TWO, rounding=ROUND_HALF_UP)


def _call(config, path, payload, with_key=True):
    headers = {"tin": config.tin, "bhfId": config.bhf_id}
    if with_key:
        headers["cmcKey"] = config.cmc_key
    try:
        r = requests.post(f"{config.base_url}/{path}", json=payload, headers=headers, timeout=TIMEOUT)
        data = r.json()
    except requests.RequestException as e:
        raise EtimsError(f"KRA could not be reached: {e}") from e
    except ValueError as e:
        raise EtimsError(f"KRA returned an unreadable response ({r.status_code}).") from e
    if str(data.get("resultCd")) != "000":
        raise EtimsError(f"KRA {data.get('resultCd')}: {data.get('resultMsg') or 'request rejected'}")
    return data


def initialize(config: EtimsConfig):
    """Register this installation with KRA and store the communication key."""
    if not (config.tin and config.device_serial):
        raise ValidationError("Enter the KRA PIN and the device serial number from your eTIMS registration first.")
    try:
        data = _call(config, "selectInitOsdcInfo", {"tin": config.tin, "bhfId": config.bhf_id, "dvcSrlNo": config.device_serial},
                     with_key=False)
    except EtimsError as e:
        raise ValidationError(str(e))
    info = (data.get("data") or {}).get("info") or {}
    config.cmc_key = info.get("cmcKey", "")
    config.sdc_id = info.get("sdcId", "")
    config.mrc_no = info.get("mrcNo", "")
    config.initialized_at = timezone.now()
    config.save()
    if not config.cmc_key:
        raise ValidationError("KRA did not return a communication key. Check the device serial number.")
    return config


# --- Queueing ---------------------------------------------------------------------------------------------

def _next_invoice_no(business):
    return (EtimsInvoice.objects.filter(business=business).aggregate(m=Max("invoice_no"))["m"] or 0) + 1


def queue_sale(sale, sale_return=None):
    """Create the pending eTIMS record. Safe to call for businesses without eTIMS (does nothing)."""
    config = getattr(sale.business, "etims", None)
    try:
        if config is None or not config.enabled:
            return None
    except EtimsConfig.DoesNotExist:
        return None
    for _ in range(3):  # two tills finishing at the same instant may race for the next number
        try:
            with transaction.atomic():
                return EtimsInvoice.objects.create(
                    business=sale.business, sale=sale, sale_return=sale_return,
                    kind="credit_note" if sale_return else "sale", invoice_no=_next_invoice_no(sale.business))
        except IntegrityError:
            continue
    log.error("Could not allocate an eTIMS invoice number for sale %s", sale.pk)
    return None


def queue_on_commit(sale, sale_return=None):
    transaction.on_commit(lambda: queue_sale(sale, sale_return))


# --- Payload ----------------------------------------------------------------------------------------------

def build_payload(record: EtimsInvoice):
    sale = record.sale
    business = sale.business
    config = business.etims
    now = timezone.localtime()
    credit = record.kind == "credit_note"
    if credit:
        ret = record.sale_return
        lines = [(ri.sale_item, ri.quantity) for ri in ret.items.select_related("sale_item__product__unit")]
        original = sale.etims_records.filter(kind="sale", status="success").first()
    else:
        lines = [(i, i.quantity) for i in sale.items.select_related("product__unit")]
        original = None

    taxable = {k: Decimal("0") for k in "ABCDE"}
    tax = {k: Decimal("0") for k in "ABCDE"}
    items = []
    for seq, (it, q) in enumerate(lines, start=1):
        share = Decimal(q) / it.quantity
        code = TAX_CODE.get(it.product.tax_type, "B") if business.vat_registered else "D"
        total = _d(it.line_total * share)
        tax_amt = _d(it.tax_amount * share)
        supply = _d((it.unit_price * Decimal(q)))
        discount = _d((it.discount + it.allocated_sale_discount) * share)
        taxable_amt = total - tax_amt if business.prices_include_vat else total - tax_amt
        taxable[code] += taxable_amt
        tax[code] += tax_amt
        items.append({
            "itemSeq": seq, "itemCd": f"KE1NTXU{it.product_id:07d}", "itemClsCd": config.default_item_class,
            "itemNm": it.product_name[:200], "bcd": it.product.barcode or None, "pkgUnitCd": "NT", "pkg": float(q),
            "qtyUnitCd": "U", "qty": float(q), "prc": float(_d(it.unit_price)), "splyAmt": float(supply),
            "dcRt": float(_d(discount / supply * 100)) if supply else 0.0, "dcAmt": float(discount),
            "isrccCd": None, "isrccNm": None, "isrcRt": None, "isrcAmt": None,
            "taxTyCd": code, "taxblAmt": float(_d(taxable_amt)), "taxAmt": float(tax_amt), "totAmt": float(total),
        })
    method = sale.payments.filter(kind="sale").order_by("-amount").values_list("method", flat=True).first()
    pay = PAYMENT_CODE["credit"] if sale.balance > 0 and not method else PAYMENT_CODE.get(method or "cash", "01")
    rates = {"A": 0, "B": float(business.vat_rate), "C": 0, "D": 0, "E": 8}
    customer = sale.customer
    payload = {
        "tin": config.tin, "bhfId": config.bhf_id,
        "trdInvcNo": (record.sale_return.number if credit else sale.number),
        "invcNo": record.invoice_no, "orgInvcNo": original.invoice_no if original else 0,
        "custTin": (customer.kra_pin or None) if customer else None,
        "custNm": customer.name[:60] if customer else None,
        "salesTyCd": "N", "rcptTyCd": "R" if credit else "S", "pmtTyCd": pay, "salesSttsCd": "02",
        "cfmDt": now.strftime("%Y%m%d%H%M%S"), "salesDt": timezone.localtime(sale.completed_at or now).strftime("%Y%m%d"),
        "stockRlsDt": now.strftime("%Y%m%d%H%M%S"), "cnclReqDt": None, "cnclDt": None,
        "rfdDt": now.strftime("%Y%m%d%H%M%S") if credit else None, "rfdRsnCd": "06" if credit else None,
        "totItemCnt": len(items),
        **{f"taxblAmt{k}": float(_d(taxable[k])) for k in "ABCDE"},
        **{f"taxRt{k}": rates[k] for k in "ABCDE"},
        **{f"taxAmt{k}": float(_d(tax[k])) for k in "ABCDE"},
        "totTaxblAmt": float(_d(sum(taxable.values()))), "totTaxAmt": float(_d(sum(tax.values()))),
        "totAmt": float(_d(sum(Decimal(str(i["totAmt"])) for i in items))),
        "prchrAcptcYn": "N", "remark": None,
        "regrId": str(sale.cashier_id), "regrNm": str(sale.cashier)[:60], "modrId": str(sale.cashier_id), "modrNm": str(sale.cashier)[:60],
        "receipt": {"custTin": (customer.kra_pin or None) if customer else None, "custMblNo": customer.phone if customer else None,
                    "rptNo": record.invoice_no, "trdeNm": business.name[:60], "adrs": business.address[:200],
                    "topMsg": business.name[:60], "btmMsg": (business.receipt_footer or "")[:60], "prchrAcptcYn": "N"},
        "itemList": items,
    }
    return payload


def qr_link(config, signature):
    host = "https://etims.kra.go.ke" if config.environment == "production" else "https://etims-sbx.kra.go.ke"
    return f"{host}/common/link/etims/receipt/indexEtimsReceiptData?Data={config.tin}{config.bhf_id}{signature}"


def submit(record: EtimsInvoice):
    """Send one record to KRA. Returns the record; never raises for KRA failures (they are stored)."""
    record = EtimsInvoice.objects.select_related("sale__business__etims", "sale__customer", "sale__cashier").get(pk=record.pk)
    if record.status == "success":
        return record
    config = record.sale.business.etims
    if not config.ready:
        record.error = "eTIMS is not initialised for this shop."
        record.save(update_fields=["error"])
        return record
    payload = build_payload(record)
    record.request = payload
    record.attempts += 1
    try:
        data = _call(config, "saveTrnsSalesOsdc", payload)
    except EtimsError as e:
        record.error = str(e)[:255]
        record.status = "failed" if record.attempts >= MAX_ATTEMPTS else "pending"
        # back-off: 1, 2, 4, 8 … minutes, capped at 2 hours
        record.next_attempt_at = timezone.now() + timedelta(minutes=min(2 ** (record.attempts - 1), 120))
        record.save()
        return record
    info = data.get("data") or {}
    record.status = "success"
    record.error = ""
    record.response = data
    record.receipt_number = str(info.get("rcptNo", ""))
    record.signature = info.get("rcptSign", "")
    record.internal_data = info.get("intrlData", "")
    record.signed_at = info.get("vsdcRcptPbctDate", "")
    record.cu_invoice_number = f"{info.get('sdcId', config.sdc_id)}/{info.get('rcptNo', '')}"
    record.qr_url = qr_link(config, record.signature) if record.signature else ""
    record.save()
    if record.kind == "sale":
        type(record.sale).objects.filter(pk=record.sale_id).update(etims_invoice_number=record.cu_invoice_number)
    return record


def process_due(limit=100):
    """Submit pending records whose retry time has come. Called by the job runner."""
    done = 0
    for rec in EtimsInvoice.objects.filter(status="pending", next_attempt_at__lte=timezone.now()).order_by("invoice_no")[:limit]:
        submit(rec)
        done += 1
    return done

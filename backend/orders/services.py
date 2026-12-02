from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from catalog.pricing import money
from core.models import AuditLog, Counter
from inventory.models import StockLevel
from sales.services import checkout, price_lines

from .models import DeliveryNote, DeliveryNoteItem, SalesOrder, SalesOrderItem

ZERO = Decimal("0")


def write_items(order, *, user, items, sale_discount=ZERO):
    """(Re)price the order lines with the pricing engine and store them. Draft orders only."""
    lines, totals = price_lines(business=order.business, user=user, customer=order.customer, sale_type=order.sale_type,
                                items=items, sale_discount=sale_discount, branch=order.branch)
    order.items.all().delete()
    for l in lines:
        SalesOrderItem.objects.create(
            business=order.business, order=order, product=l["product"], unit=l["unit"],
            unit_name=l["unit"].name if l["unit"] else l["product"].unit.abbreviation, product_name=l["product"].name,
            quantity=l["quantity"], unit_price=l["unit_price"], price_rule=l["rule"][:12],
            discount=l["discount"] + l["allocated"], tax_rate=l["tax_rate"], tax_amount=l["tax"], line_total=l["line_total"])
    for k, v in totals.items():
        setattr(order, k, v)
    order.save()
    return order


@transaction.atomic
def confirm(order, user, request=None):
    order = SalesOrder.objects.select_for_update().get(pk=order.pk)
    if order.status != "draft":
        raise ValidationError("Only draft orders can be confirmed.")
    if not order.items.exists():
        raise ValidationError("Add products to the order first.")
    customer = order.customer
    if order.payment_terms_days == 0 and customer.payment_terms_days:
        order.payment_terms_days = customer.payment_terms_days
    order.status = "confirmed"
    order.confirmed_by = user
    order.confirmed_at = timezone.now()
    order.save()
    AuditLog.log(order.business, user, "order.confirmed", order, request, total=order.total)
    return order


def availability(order):
    """Stock on hand in the order's branch for each outstanding line, in the line's unit."""
    levels = dict(StockLevel.objects.filter(branch=order.branch, product__in=[i.product_id for i in order.items.all()])
                  .values_list("product_id", "quantity"))
    out = {}
    for i in order.items.all():
        on_hand = levels.get(i.product_id, ZERO)
        out[i.pk] = {"on_hand": on_hand / i.factor, "short": max(i.outstanding_quantity - on_hand / i.factor, ZERO)
                     if i.product.track_stock else ZERO}
    return out


@transaction.atomic
def dispatch(order, *, user, lines, payments=(), driver="", vehicle="", notes="", request=None):
    """Deliver some or all of the outstanding quantities.

    lines: [{"item": SalesOrderItem, "quantity": Decimal}] in the order line's unit.
    Creates the delivery note and its tax invoice (a completed Sale billed at the agreed order prices),
    takes the goods out of stock and puts any unpaid amount on the customer's account.
    """
    order = SalesOrder.objects.select_for_update().get(pk=order.pk)
    if order.status not in SalesOrder.OPEN:
        raise ValidationError("Only confirmed orders can be delivered.")
    picked = []
    for l in lines:
        qty = Decimal(str(l["quantity"]))
        if qty <= 0:
            continue
        item = SalesOrderItem.objects.select_for_update().get(pk=l["item"].pk, order=order)
        if qty > item.outstanding_quantity:
            raise ValidationError({"lines": f"{item.product_name}: only {item.outstanding_quantity.normalize()} "
                                            f"{item.unit_name} still to deliver."})
        picked.append((item, qty))
    if not picked:
        raise ValidationError({"lines": "Enter a quantity for at least one product."})

    cart = []
    for item, qty in picked:
        share = qty / item.quantity
        cart.append({"product": item.product, "unit": item.unit, "quantity": qty, "unit_price": item.unit_price,
                     "discount": money(item.discount * share), "fixed": True, "rule": item.price_rule})
    due = timezone.localdate() + timedelta(days=order.payment_terms_days) if order.payment_terms_days else None
    invoice = checkout(business=order.business, branch=order.branch, user=user, request=request, from_order=True, data={
        "action": "complete", "customer": order.customer, "sale_type": order.sale_type, "items": cart,
        "payments": list(payments), "notes": f"Order {order.number}" + (f" · LPO {order.customer_reference}" if order.customer_reference else ""),
        "due_date": due,
    })

    note = DeliveryNote.objects.create(business=order.business, number=Counter.next(order.business, "DN"), order=order,
                                       invoice=invoice, driver=driver, vehicle=vehicle, notes=notes, dispatched_by=user)
    for item, qty in picked:
        DeliveryNoteItem.objects.create(business=order.business, delivery=note, order_item=item, quantity=qty)
        item.delivered_quantity += qty
        item.save(update_fields=["delivered_quantity"])
    order.delivered_total += invoice.total
    order.status = "fulfilled" if all(i.delivered_quantity >= i.quantity for i in order.items.all()) else "partial"
    order.save(update_fields=["delivered_total", "status"])
    AuditLog.log(order.business, user, "order.dispatched", order, request, delivery=note.number, invoice=invoice.number,
                 total=invoice.total)
    return note


@transaction.atomic
def mark_delivered(note, *, user, received_by_name="", request=None):
    note = DeliveryNote.objects.select_for_update().get(pk=note.pk)
    if note.status == "delivered":
        raise ValidationError("This delivery is already marked delivered.")
    note.status = "delivered"
    note.received_by_name = received_by_name
    note.delivered_at = timezone.now()
    note.save(update_fields=["status", "received_by_name", "delivered_at"])
    AuditLog.log(note.business, user, "order.delivered", note, request, received_by=received_by_name)
    return note


@transaction.atomic
def cancel(order, user, reason="", request=None):
    order = SalesOrder.objects.select_for_update().get(pk=order.pk)
    if order.status not in ("draft", "confirmed"):
        raise ValidationError("Orders with deliveries cannot be cancelled. Close the order short instead.")
    order.status = "cancelled"
    order.closed_reason = reason
    order.save(update_fields=["status", "closed_reason"])
    AuditLog.log(order.business, user, "order.cancelled", order, request, reason=reason)
    return order


@transaction.atomic
def close_short(order, user, reason, request=None):
    order = SalesOrder.objects.select_for_update().get(pk=order.pk)
    if order.status != "partial":
        raise ValidationError("Only partly delivered orders can be closed short.")
    order.status = "closed"
    order.closed_reason = reason
    order.save(update_fields=["status", "closed_reason"])
    AuditLog.log(order.business, user, "order.closed", order, request, reason=reason)
    return order


@transaction.atomic
def from_quotation(quotation, user, request=None):
    """Turn a POS quotation into a draft sales order at the quoted prices."""
    if quotation.status != "quotation":
        raise ValidationError("Only quotations can be converted.")
    if quotation.customer_id is None:
        raise ValidationError("Choose a customer on the quotation first.")
    order = SalesOrder.objects.create(business=quotation.business, number=Counter.next(quotation.business, "SO"),
                                      customer=quotation.customer, branch=quotation.branch, sale_type=quotation.sale_type,
                                      quotation=quotation, created_by=user, notes=quotation.notes)
    items = [{"product": i.product, "unit": i.unit, "quantity": i.quantity, "unit_price": i.unit_price, "fixed": True,
              "rule": i.price_rule, "discount": i.discount + i.allocated_sale_discount} for i in quotation.items.all()]
    write_items(order, user=user, items=items)
    AuditLog.log(order.business, user, "order.created", order, request, quotation=quotation.number)
    return order

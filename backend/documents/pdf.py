"""A4 business documents and tabular report PDFs, rendered with ReportLab.

Every document shares one layout: the shop's letterhead (logo, name, contacts, KRA PIN), the document
title and number, a party block, a line-item table, totals, notes and a footer. Colours follow the
Ciron design system (ink text, Ciron Blue rules, cool grey borders).
"""
import io
from decimal import Decimal

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK = colors.HexColor("#0C111B")
BLUE = colors.HexColor("#2F55CA")
BORDER = colors.HexColor("#D7DDE7")
MUTED = colors.HexColor("#5D626B")
TINT = colors.HexColor("#F1F6FE")

BASE = ParagraphStyle("base", fontName="Helvetica", fontSize=9, leading=12, textColor=INK)
SMALL = ParagraphStyle("small", parent=BASE, fontSize=8, leading=10, textColor=MUTED)
BOLD = ParagraphStyle("bold", parent=BASE, fontName="Helvetica-Bold")
SHOP = ParagraphStyle("shop", parent=BASE, fontName="Helvetica-Bold", fontSize=14, leading=17)
TITLE = ParagraphStyle("title", parent=BASE, fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=BLUE, alignment=TA_RIGHT)
RIGHT = ParagraphStyle("right", parent=BASE, alignment=TA_RIGHT)
RIGHT_SMALL = ParagraphStyle("rsmall", parent=SMALL, alignment=TA_RIGHT)
LABEL = ParagraphStyle("label", parent=SMALL, fontName="Helvetica-Bold", textColor=MUTED)


def ksh(v, blank_zero=False):
    if v is None:
        return ""
    v = Decimal(v)
    if blank_zero and v == 0:
        return ""
    return f"{v:,.2f}"


def qty(v):
    v = Decimal(v).normalize()
    s = f"{v:f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


def date(d):
    if d is None:
        return ""
    if hasattr(d, "hour"):
        d = timezone.localtime(d)
    return d.strftime("%d %b %Y")


def esc(s):
    return (str(s or "")).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _letterhead(business, title, number, meta):
    left = []
    if business.logo:
        try:
            from PIL import Image as PILImage

            pil = PILImage.open(business.logo.path)
            pil.thumbnail((400, 400))  # keep PDFs small: a 16 mm logo never needs more pixels
            if pil.mode not in ("RGB", "RGBA"):
                pil = pil.convert("RGBA")
            logo_buf = io.BytesIO()
            pil.save(logo_buf, format="PNG", optimize=True)
            logo_buf.seek(0)
            img = Image(logo_buf)
            ratio = img.imageWidth / float(img.imageHeight)
            img.drawHeight = 16 * mm
            img.drawWidth = min(16 * mm * ratio, 45 * mm)
            img.hAlign = "LEFT"
            left.append(img)
            left.append(Spacer(1, 2 * mm))
        except Exception:  # missing or unreadable logo file: letterhead without it
            pass
    left.append(Paragraph(esc(business.name), SHOP))
    contact = [esc(x) for x in (business.address, business.phone, business.email) if x]
    if contact:
        left.append(Paragraph(" · ".join(contact), SMALL))
    if business.kra_pin:
        left.append(Paragraph(f"KRA PIN: {esc(business.kra_pin)}", SMALL))

    right = [Paragraph(esc(title), TITLE), Paragraph(f"<b>{esc(number)}</b>", RIGHT)]
    for k, v in meta:
        if v:
            right.append(Paragraph(f"<font color='#5D626B'>{esc(k)}</font>&nbsp;&nbsp;{esc(v)}", RIGHT))
    t = Table([[left, right]], colWidths=["58%", "42%"])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    rule = Table([[""]], colWidths=["100%"], rowHeights=[1.2])
    rule.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), BLUE)]))
    return [t, Spacer(1, 4 * mm), rule, Spacer(1, 5 * mm)]


def _parties(blocks):
    """blocks: [(label, [lines])] laid out side by side."""
    cells = []
    for label, lines in blocks:
        cell = [Paragraph(esc(label).upper(), LABEL)]
        for i, line in enumerate(l for l in lines if l):
            cell.append(Paragraph(f"<b>{esc(line)}</b>" if i == 0 else esc(line), BASE))
        cells.append(cell)
    t = Table([cells], colWidths=[f"{100 / len(cells):.2f}%"] * len(cells))
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    return [t, Spacer(1, 6 * mm)]


def _items_table(header, rows, widths, numeric_cols):
    data = [[Paragraph(f"<b>{esc(h)}</b>", RIGHT_SMALL if i in numeric_cols else SMALL) for i, h in enumerate(header)]]
    for r in rows:
        data.append([Paragraph(esc(c), RIGHT if i in numeric_cols else BASE) for i, c in enumerate(r)])
    t = Table(data, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), TINT),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, BLUE),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return t


def _totals(rows, width=75 * mm):
    """rows: [(label, value, bold)]"""
    data = [[Paragraph(f"<b>{esc(l)}</b>" if b else esc(l), BASE), Paragraph(f"<b>{esc(v)}</b>" if b else esc(v), RIGHT)]
            for l, v, b in rows]
    t = Table(data, colWidths=[width * 0.55, width * 0.45], hAlign="RIGHT")
    style = [("LINEBELOW", (0, 0), (-1, -1), 0.4, BORDER), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    for i, (_, _, b) in enumerate(rows):
        if b:
            style += [("BACKGROUND", (0, i), (-1, i), TINT), ("LINEABOVE", (0, i), (-1, i), 0.8, BLUE)]
    t.setStyle(TableStyle(style))
    return t


def _signatures(labels):
    cells = [[Paragraph("<br/><br/>_______________________________", BASE), ] for _ in labels]
    for c, l in zip(cells, labels):
        c.append(Paragraph(esc(l), SMALL))
    t = Table([cells], colWidths=[f"{100 / len(labels):.2f}%"] * len(labels))
    t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    return t


def _qr(data, size=26 * mm):
    import qrcode

    buf = io.BytesIO()
    qrcode.make(data, box_size=6, border=1).save(buf, format="PNG")
    buf.seek(0)
    img = Image(buf, width=size, height=size)
    img.hAlign = "LEFT"
    return img


def _build(story, business, title, pagesize=A4):
    buf = io.BytesIO()
    footer_text = f"{business.name} · {title} · generated {timezone.localtime().strftime('%d %b %Y %H:%M')} · powered by Ciron"

    def on_page(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(doc.leftMargin, 10 * mm, footer_text)
        canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=pagesize, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm,
                            bottomMargin=18 * mm, title=title, author=business.name)
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()


def _party_lines(c):
    if c is None:
        return ["Walk-in customer"]
    return [c.name, c.phone, getattr(c, "email", ""), getattr(c, "address", ""),
            f"KRA PIN: {c.kra_pin}" if getattr(c, "kra_pin", "") else ""]


# ---------------------------------------------------------------------------------------------------
# Documents

def sale_document(sale):
    """Tax invoice for a completed sale, or a quotation."""
    b = sale.business
    is_quote = sale.status == "quotation"
    title = "Quotation" if is_quote else ("Tax invoice" if b.vat_registered else "Invoice")
    meta = [("Date", date(sale.completed_at or sale.created_at))]
    if is_quote:
        meta.append(("Valid until", date(sale.valid_until)))
    else:
        meta += [("Due", date(sale.due_date) if sale.balance > 0 else ""), ("Served by", str(sale.cashier))]
    if sale.etims_invoice_number:
        meta.append(("eTIMS no.", sale.etims_invoice_number))
    story = _letterhead(b, title, sale.number, meta)
    note = getattr(sale, "delivery_note", None) if not is_quote else None
    blocks = [("Bill to", _party_lines(sale.customer))]
    if note is not None:
        blocks.append(("Delivery", [note.number, f"Order {note.order.number}",
                                    f"Customer LPO {note.order.customer_reference}" if note.order.customer_reference else ""]))
    story += _parties(blocks)

    rows = []
    for i in sale.items.all():
        rows.append([i.product_name, f"{qty(i.quantity)} {i.unit_name}", ksh(i.unit_price),
                     ksh(i.discount + i.allocated_sale_discount, blank_zero=True),
                     f"{qty(i.tax_rate)}%" if i.tax_rate else "—", ksh(i.line_total)])
    story.append(_items_table(["Item", "Qty", "Unit price", "Discount", "VAT", "Amount"], rows,
                              ["38%", "13%", "13%", "12%", "8%", "16%"], {1, 2, 3, 4, 5}))
    story.append(Spacer(1, 4 * mm))
    tot = [("Subtotal", ksh(sale.subtotal), False)]
    if sale.discount_total:
        tot.append(("Discounts", f"-{ksh(sale.discount_total)}", False))
    if sale.tax_total:
        tot.append((f"VAT{' (included)' if b.prices_include_vat else ''}", ksh(sale.tax_total), False))
    tot.append(("Total (KSh)", ksh(sale.total), True))
    if not is_quote:
        tot.append(("Paid", ksh(sale.amount_paid), False))
        if sale.refunded_total:
            tot.append(("Returned", f"-{ksh(sale.refunded_total)}", False))
        tot.append(("Balance due", ksh(sale.balance), sale.balance > 0))
    story.append(KeepTogether(_totals(tot)))

    if not is_quote:
        pays = [f"{p.get_method_display()} {ksh(p.amount)}{' · ' + p.reference if p.reference else ''}"
                for p in sale.payments.filter(kind="sale")]
        if pays:
            story += [Spacer(1, 4 * mm), Paragraph("<b>Payments</b>", SMALL), Paragraph(esc("; ".join(pays)), BASE)]
    if sale.notes:
        story += [Spacer(1, 3 * mm), Paragraph(esc(sale.notes), SMALL)]
    if is_quote:
        story += [Spacer(1, 6 * mm), Paragraph("Prices are valid until the date shown and subject to stock availability.", SMALL)]
    etims = sale.etims_records.filter(kind="sale", status="success").first()
    if etims is not None and etims.qr_url:
        story += [Spacer(1, 5 * mm), Paragraph("<b>KRA eTIMS</b>", SMALL), _qr(etims.qr_url),
                  Paragraph(f"CU invoice no. {esc(etims.cu_invoice_number)} · {esc(etims.signature)}", SMALL)]
    if b.receipt_footer:
        story += [Spacer(1, 6 * mm), Paragraph(esc(b.receipt_footer), SMALL)]
    return _build(story, b, f"{title} {sale.number}")


def proforma_document(order):
    b = order.business
    story = _letterhead(b, "Proforma invoice", order.number, [
        ("Date", date(order.confirmed_at or order.created_at)), ("Customer LPO", order.customer_reference),
        ("Delivery by", date(order.delivery_date)),
        ("Terms", f"{order.payment_terms_days} days" if order.payment_terms_days else "Cash on delivery")])
    story += _parties([("Bill to", _party_lines(order.customer)), ("Deliver to", [order.delivery_address or order.customer.address or "As agreed"])])
    rows = [[i.product_name, f"{qty(i.quantity)} {i.unit_name}", ksh(i.unit_price), ksh(i.discount, blank_zero=True),
             f"{qty(i.tax_rate)}%" if i.tax_rate else "—", ksh(i.line_total)] for i in order.items.all()]
    story.append(_items_table(["Item", "Qty", "Unit price", "Discount", "VAT", "Amount"], rows,
                              ["38%", "13%", "13%", "12%", "8%", "16%"], {1, 2, 3, 4, 5}))
    story.append(Spacer(1, 4 * mm))
    tot = [("Subtotal", ksh(order.subtotal), False)]
    if order.discount_total:
        tot.append(("Discounts", f"-{ksh(order.discount_total)}", False))
    if order.tax_total:
        tot.append((f"VAT{' (included)' if b.prices_include_vat else ''}", ksh(order.tax_total), False))
    tot.append(("Total (KSh)", ksh(order.total), True))
    if order.delivered_total:
        tot += [("Delivered and invoiced", ksh(order.delivered_total), False), ("Still to deliver", ksh(order.outstanding_total), False)]
    story.append(KeepTogether(_totals(tot)))
    story += [Spacer(1, 6 * mm), Paragraph("This proforma is not a tax invoice. A tax invoice is issued with each delivery.", SMALL)]
    if order.notes:
        story += [Spacer(1, 2 * mm), Paragraph(esc(order.notes), SMALL)]
    return _build(story, b, f"Proforma {order.number}")


def delivery_note_document(note):
    b = note.business
    order = note.order
    story = _letterhead(b, "Delivery note", note.number, [
        ("Date", date(note.dispatched_at)), ("Order", order.number), ("Invoice", note.invoice.number),
        ("Customer LPO", order.customer_reference), ("Driver", note.driver), ("Vehicle", note.vehicle)])
    story += _parties([("Customer", _party_lines(order.customer)), ("Deliver to", [order.delivery_address or order.customer.address or "As agreed"])])
    rows = []
    for di in note.items.select_related("order_item"):
        oi = di.order_item
        rows.append([oi.product_name, f"{qty(oi.quantity)} {oi.unit_name}", f"{qty(di.quantity)} {oi.unit_name}",
                     f"{qty(oi.outstanding_quantity)} {oi.unit_name}" if oi.outstanding_quantity else "—", ""])
    story.append(_items_table(["Item", "Ordered", "Delivered now", "Still to come", "Received (tick)"], rows,
                              ["40%", "15%", "17%", "15%", "13%"], {1, 2, 3}))
    if note.notes:
        story += [Spacer(1, 4 * mm), Paragraph(esc(note.notes), SMALL)]
    story += [Spacer(1, 14 * mm), _signatures(["Dispatched by", "Driver", "Received by (name, signature, stamp)"])]
    if note.status == "delivered":
        story += [Spacer(1, 4 * mm), Paragraph(f"Delivered {date(note.delivered_at)}, signed for by {esc(note.received_by_name)}.", SMALL)]
    return _build(story, b, f"Delivery note {note.number}")


def purchase_order_document(po):
    b = po.business
    s = po.supplier
    story = _letterhead(b, "Purchase order", po.number, [
        ("Date", date(po.submitted_at or po.created_at)), ("Deliver by", date(po.expected_date)), ("Status", po.get_status_display())])
    story += _parties([("Supplier", [s.name, s.phone, s.email, s.address, f"KRA PIN: {s.kra_pin}" if s.kra_pin else ""]),
                       ("Deliver to", [po.branch.name, po.branch.location or b.address, po.branch.phone or b.phone])])
    rows = [[i.product.name, i.unit.name if i.unit_id else i.product.unit.abbreviation, qty(i.quantity), ksh(i.unit_cost),
             ksh(i.line_total)] for i in po.items.select_related("product__unit", "unit")]
    story.append(_items_table(["Item", "Unit", "Qty", "Unit cost", "Amount"], rows, ["46%", "14%", "10%", "14%", "16%"], {2, 3, 4}))
    story.append(Spacer(1, 4 * mm))
    story.append(_totals([("Order total (KSh)", ksh(po.total_ordered), True)]))
    if po.notes:
        story += [Spacer(1, 5 * mm), Paragraph("<b>Notes</b>", SMALL), Paragraph(esc(po.notes), BASE)]
    story += [Spacer(1, 14 * mm), _signatures(["Authorised by", "Supplier acknowledgement"])]
    return _build(story, b, f"Purchase order {po.number}")


def statement_document(customer, rows, start=None, end=None):
    b = customer.business
    story = _letterhead(b, "Statement", customer.name, [
        ("Date", date(timezone.localdate())), ("Period", f"{date(start)} – {date(end)}" if start else "All activity"),
        ("Credit limit", ksh(customer.credit_limit) if customer.credit_limit else ""),
        ("Terms", f"{customer.payment_terms_days} days" if customer.payment_terms_days else "")])
    story += _parties([("Customer", _party_lines(customer))])
    data = [[date(r["date"]), r["reference"], r["description"], ksh(r["debit"], True), ksh(r["credit"], True), ksh(r["balance"])]
            for r in rows]
    story.append(_items_table(["Date", "Reference", "Description", "Charges", "Payments", "Balance"], data,
                              ["13%", "15%", "32%", "13%", "13%", "14%"], {3, 4, 5}))
    story.append(Spacer(1, 4 * mm))
    story.append(_totals([("Amount due (KSh)", ksh(customer.balance), True)]))
    story += [Spacer(1, 6 * mm), Paragraph("Please pay by M-Pesa, bank transfer or cash and quote your name as the reference.", SMALL)]
    return _build(story, b, f"Statement {customer.name}")


def table_document(business, title, subtitle, header, rows, numeric_cols=()):
    """Landscape tabular report (used by the report PDF exports)."""
    story = _letterhead(business, title, subtitle, [])
    n = len(header)
    width = (landscape(A4)[0] - 30 * mm) / n
    story.append(_items_table(header, [[c if isinstance(c, str) else (ksh(c) if isinstance(c, Decimal) else str(c)) for c in r]
                                       for r in rows], [width] * n, set(numeric_cols)))
    return _build(story, business, title, pagesize=landscape(A4))

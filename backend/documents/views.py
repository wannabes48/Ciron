from datetime import date

from django.http import Http404, HttpResponse
from rest_framework.views import APIView

from core.api import HasPermissionCode, require
from crm.models import Customer
from orders.models import DeliveryNote, SalesOrder
from purchasing.models import PurchaseOrder
from sales.models import Sale

from . import pdf

# kind -> (model, permission, renderer, filename prefix)
KINDS = {
    "invoice": (Sale, "sales.view", lambda o, r: pdf.sale_document(o), "invoice"),
    "quotation": (Sale, "sales.view", lambda o, r: pdf.sale_document(o), "quotation"),
    "proforma": (SalesOrder, "orders.view", lambda o, r: pdf.proforma_document(o), "proforma"),
    "delivery-note": (DeliveryNote, "orders.view", lambda o, r: pdf.delivery_note_document(o), "delivery"),
    "purchase-order": (PurchaseOrder, "purchases.view", lambda o, r: pdf.purchase_order_document(o), "po"),
    "statement": (Customer, "customers.view", None, "statement"),
}


class DocumentView(APIView):
    """GET /api/documents/<kind>/<id>/ → PDF. Statements accept ?from=&to= (YYYY-MM-DD)."""

    permission_classes = [HasPermissionCode]

    def get(self, request, kind, pk):
        if kind not in KINDS:
            raise Http404
        model, perm, render, prefix = KINDS[kind]
        require(request, perm)
        obj = model.objects.filter(business=request.business, pk=pk).first()
        if obj is None:
            raise Http404
        if model is Sale and obj.status in ("held", "voided"):
            raise Http404
        if kind == "statement":
            from crm.views import customer_statement

            rows = customer_statement(obj)
            start, end = request.query_params.get("from"), request.query_params.get("to")
            if start and end:
                s, e = date.fromisoformat(start), date.fromisoformat(end)
                rows = [r for r in rows if s <= (r["date"].date() if hasattr(r["date"], "date") else r["date"]) <= e]
                content = pdf.statement_document(obj, rows, s, e)
            else:
                content = pdf.statement_document(obj, rows)
            name = obj.name.replace(" ", "_")
        else:
            content = render(obj, request)
            name = getattr(obj, "number", pk)
        resp = HttpResponse(content, content_type="application/pdf")
        disposition = "inline" if request.query_params.get("inline") else "attachment"
        resp["Content-Disposition"] = f'{disposition}; filename="{prefix}_{name}.pdf"'
        return resp

"""Read-only projections. Never expose proof files, private carts or item costs."""
from django.conf import settings
from django.db.models import Q, BooleanField, Case, CharField, F, Value, When
from django.shortcuts import get_object_or_404
from django.urls import reverse

from apps.core.crud import render_list
from apps.core.store_sales import synchronized
from apps.core.tables import Column, choice_filter
from .workspace_reporting import local_dates, related_filter, receipt_link, stock_check
from .models import Payment, InvoiceSeries, PaymentProof, Sale, SaleReturn, SuspendedSale


def sales_page(request, workspace, route, wide, pk=None):
    branch = workspace.branch_id
    business = workspace.business_id
    q = request.GET.get("q", "").strip()[:100]
    subtitle = "All authorized records at this branch" if wide else "Your records at this branch"
    when = Column("Date", "created_at", "datetime")
    sales = Sale.objects.filter(
        store_id=branch, store__business_entity_id=business, warehouse__store_id=branch,
    ).filter(Q(terminal__isnull=True) | Q(terminal__store_id=branch))

    def listing(rows, title, columns, *, detail=None, filters=(), search="Search receipt number", actions=None, **options):
        actions = actions or []
        if detail and synchronized(detail):
            actions.append({"label": "View", "url": detail, "icon": "fa-eye"})
        return render_list(request, rows, title=title, subtitle=subtitle, columns=columns,
                           actions=actions, filters=filters, search_placeholder=search,
                           searchable=bool(search), per_page=25, **options)

    if route in {"sales:sale_list", "sales:sale_detail"}:
        sales = sales.select_related("credit_receivable").annotate(issued_number=Case(
            When(invoice__business_entity_id=business, invoice__series__business_entity_id=business,
                 then=F("invoice__number")), output_field=CharField(),
        ))
        if not wide:
            sales = sales.filter(cashier=request.user)
        if pk:
            sale = get_object_or_404(sales, pk=pk)
            items = sale.items.filter(variant__product__business_entity_id=business).defer("unit_cost")
            invoice = f"Invoice {sale.issued_number}" if sale.issued_number else "No invoice issued"
            subtitle = f"{sale.get_status_display()} · Total {sale.total:,.2f} · {invoice}"
            if hasattr(sale, "credit_receivable"):
                subtitle += " · Credit at checkout (see Accounts Receivable)"
            receipt = receipt_link(request, workspace, sale)
            if not receipt:
                subtitle += " · Receipt access is unavailable for this transaction."
            return listing(items, f"Transaction {sale.number or sale.pk}", [
                Column("SKU", "sku"), Column("Product", "order_label"), Column("Quantity", "quantity", "qty"),
                Column("Unit", "unit"), Column("Price", "unit_price", "money"),
                Column("Line total", "line_total", "money"),
            ], search=None, sales_receipt=receipt,
               sales_posting=stock_check(request, workspace, sale, items))
        filters = [choice_filter(request, "status", "All statuses", Sale.Status.choices),
                   choice_filter(request, "method", "All payment methods", Payment.Method.choices)]
        sales = related_filter(request, sales, filters, "cashier", "All branch cashiers",
                               "cashier", "username", enabled=wide)
        sales = related_filter(request, sales, filters, "terminal", "All terminals", "terminal")
        filters.append(choice_filter(request, "price_type", "All price types", Sale.PriceType.choices))
        if request.GET.get("price_type"):
            sales = sales.filter(price_type=request.GET["price_type"])
        if request.GET.get("method"):
            sales = sales.filter(pk__in=Payment.objects.filter(method=request.GET["method"]).values("sale_id"))
        sales, dates = local_dates(request, sales)
        if q:
            sales = sales.filter(
                Q(number__icontains=q) | Q(issued_number__icontains=q)
                | Q(customer__business_entity_id=business, customer__name__icontains=q)
                | Q(items__variant__product__business_entity_id=business, items__sku__icontains=q)
                | Q(items__variant__product__business_entity_id=business, items__product_name__icontains=q)
            ).distinct()
        status = request.GET.get("status")
        if status:
            sales = sales.filter(status=status)
        return listing(sales.select_related("cashier", "terminal"), "Sales transactions", [
            Column("Receipt", "number"), Column("Invoice", "issued_number"), when, Column("Cashier", "cashier.username"),
            Column("Terminal", "terminal.name"), Column("Price type", "get_price_type_display"),
            Column("Total", "total", "money"), Column("Arrangement", "payment_arrangement"),
            Column("Status", "get_status_display", "status_label"),
        ], detail="sales:sale_detail", filters=filters, search="Receipt, invoice, customer, SKU or product", **dates)

    if route == "sales:hold_list":
        rows = SuspendedSale.objects.filter(store_id=branch, warehouse__store_id=branch,
                                            store__business_entity_id=business).defer("cart")
        if not wide:
            rows = rows.filter(cashier=request.user)
        if q:
            rows = rows.filter(label__icontains=q)
        filters = [choice_filter(request, "price_type", "All price types", Sale.PriceType.choices)]
        rows = related_filter(request, rows, filters, "location", "All locations", "warehouse")
        rows = related_filter(request, rows, filters, "held_by", "All cashiers", "cashier", "username", enabled=wide)
        if request.GET.get("price_type"):
            rows = rows.filter(price_type=request.GET["price_type"])
        rows, dates = local_dates(request, rows)
        from apps.core import store_pos
        actions = []
        if store_pos.visible(request.user, workspace):
            rights = store_pos.held_permissions(request.user, workspace)
            own = Q(cashier=request.user, warehouse__is_default=True, warehouse__is_active=True)
            own &= store_pos.held_filter(store_pos.options(request.user, workspace), business)
            rows = rows.annotate(
                own_cart=Case(When(own, then=Value(True)), default=Value(False), output_field=BooleanField()),
                resumable=Case(When(own, then=Value(True)),
                               default=Value(False), output_field=BooleanField()))
            if "resume" in rights:
                actions.append(dict(label="Resume", url="sales:hold_resume", icon="fa-play",
                                    when="resumable", **{"class": "btn-outline-success"}))
            if "discard" in rights:
                actions.append(dict(label="Discard", url="sales:hold_discard", icon="fa-trash",
                                    when="own_cart", post=True, hold_revision=workspace.revision,
                                    confirm="Discard this cart and release its reserved stock?",
                                    **{"class": "btn-outline-danger"}))
            if actions:
                subtitle += " · Only your own permitted carts can be changed. Stock stays reserved until checkout or discard."
        return listing(rows.select_related("cashier", "warehouse"), "Held sales", [
            Column("Label", "label"), when, Column("Cashier", "cashier.username"),
            Column("Location", "warehouse.name"),
        ], search="Search held sale label", actions=actions, filters=filters, **dates)

    if route in {"sales:return_list", "sales:return_detail"}:
        rows = SaleReturn.objects.filter(sale__in=sales).select_related("sale", "created_by", "cash_payout")
        if not wide:
            rows = rows.filter(Q(created_by=request.user) | Q(proposal__requester=request.user))
        if pk:
            record = get_object_or_404(rows, pk=pk)
            items = record.items.filter(sale_item__sale_id=record.sale_id,
                                        sale_item__variant__product__business_entity_id=business).select_related("sale_item")
            subtitle = f"Receipt {record.sale.number} · Refund {record.refund_amount:,.2f}"
            if hasattr(record, "cash_payout"):
                subtitle += " · " + record.payout_status
                if record.cash_payout.event_id:
                    subtitle += f" · Shift #{record.cash_payout.event.shift_id}"
                else:
                    subtitle += " · POS → Shift → Cash refunds"
            return listing(items, f"Return {record.number or record.pk}", [
                Column("SKU", "sale_item.sku"), Column("Product", "sale_item.order_label"),
                Column("Quantity", "quantity", "qty"), Column("Condition", "get_condition_display"),
                Column("Refund", "refund_amount", "money"),
            ], search=None, sales_posting=stock_check(request, workspace, record.sale, items, record))
        filters = [choice_filter(request, "refund_method", "All refund methods", SaleReturn.RefundMethod.choices)]
        rows = related_filter(request, rows, filters, "processed_by", "All processors",
                              "created_by", "username", enabled=wide)
        if request.GET.get("refund_method"):
            rows = rows.filter(refund_method=request.GET["refund_method"])
        rows, dates = local_dates(request, rows)
        if q:
            rows = rows.filter(Q(number__icontains=q) | Q(sale__number__icontains=q))
        from .workspace_returns import ready
        queue = reverse("sales:return_start") if ready() else None
        return listing(rows, "Sales returns", [
            Column("Return", "number"), Column("Receipt", "sale.number"), when,
            Column("Processed by", "created_by.username"), Column("Refund", "refund_amount", "money"),
            Column("Method", "get_refund_method_display"), Column("Drawer payout", "payout_status", "status_label"),
        ], detail="sales:return_detail", search="Search return or receipt number",
           create_url=queue, create_label="Return requests", filters=filters, **dates)

    if route == "sales:payment_proof_list":
        from apps.core.store_sales import visible
        detail = "sales:payment_proof_detail"
        rows = PaymentProof.objects.filter(store_id=branch, payment__sale__in=sales).select_related(
            "payment__sale").defer("image", "reference")
        if not wide:
            rows = rows.filter(uploaded_by=request.user)
        if q:
            rows = rows.filter(payment__sale__number__icontains=q)
        status = request.GET.get("status")
        if status:
            rows = rows.filter(status=status)
        if request.GET.get("method"):
            rows = rows.filter(method=request.GET["method"])
        rows, dates = local_dates(request, rows)
        return listing(rows, "Payment proofs", [
            Column("Receipt", "payment.sale.number"), when, Column("Method", "get_method_display"),
            Column("Amount", "amount", "money"), Column("Status", "get_status_display", "status_label"),
        ], detail=detail if visible(request.user, workspace, detail) else None,
           filters=[choice_filter(request, "status", "All statuses", PaymentProof.Status.choices),
                    choice_filter(request, "method", "All payment methods", Payment.Method.choices)], **dates)

    if route == "sales:invoice_series_list":
        from .workspace_invoice import access_status, can_create, scoped_series, DETAIL
        from .invoice_status import DISPLAY_CHOICES, with_effective_status
        allocation = business in settings.ERP_INVOICE_BUSINESS_IDS
        subtitle = ("POS invoice numbering is on for this business." if allocation else
                    "POS invoice numbering is off. Checkout issues receipts without using invoice numbers.")
        rows = with_effective_status(scoped_series(workspace)).annotate(pos_document=Case(
            When(document_type="sales_invoice", then=Value("Sales invoice")),
            default=Value("Not used by POS"), output_field=CharField(),
        ))
        manager = can_create(request.user, workspace)
        if not manager:
            _, subtitle = access_status(request.user, workspace)
        if q:
            rows = rows.filter(Q(prefix__icontains=q) | Q(document_type__icontains=q))
        filters = [choice_filter(request, "status", "All statuses", DISPLAY_CHOICES),
                   choice_filter(request, "scope", "All scopes", InvoiceSeries.Scope.choices)]
        rows = related_filter(request, rows, filters, "terminal", "All terminals", "terminal")
        if request.GET.get("status"):
            rows = rows.filter(effective_status=request.GET["status"])
        if request.GET.get("scope"):
            rows = rows.filter(scope=request.GET["scope"])
        return listing(rows.select_related("terminal"), "Invoice series", [
            Column("Scope", "get_scope_display"), Column("Document", "document_type"), Column("POS usage", "pos_document"),
            Column("Terminal", "terminal.name"), Column("Prefix", "prefix"), Column("Start", "number_start"), Column("End", "number_end"),
            Column("Next", "next_number"), Column("Remaining", "numbers_left"), Column("Valid until", "valid_through", "date"),
            Column("Status", "effective_status", "status"),
        ], search="Search document type or prefix",
           detail=DETAIL if manager else None,
           create_url=reverse("sales:invoice_series_create") if manager else None,
           create_label="Set up invoice series", filters=filters)
    raise ValueError("Unknown sales route")

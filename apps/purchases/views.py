import datetime as dt
from decimal import Decimal

from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.catalog.models import ProductVariant
from apps.core.crud import render_list
from apps.core.decorators import access_any, access_required
from apps.core.scope import scope_store
from apps.core.tables import Column, choice_filter
from apps.core.utils import day_start, decimal_or_error, next_day_start, parse_date, parse_lines
from apps.suppliers.models import Supplier

from . import services
from .forms import OrderForm, PaymentForm, ReturnForm
from .models import GoodsReceipt, PurchaseOrder, PurchasePayment, PurchaseReturn
from .services import PurchaseError

MANAGE, APPROVE, RECEIVE = "accounts.manage_purchases", "accounts.approve_purchases", "accounts.receive_stock"
SEE = (MANAGE, RECEIVE)


def _orders(user):
    return scope_store(PurchaseOrder.objects.select_related("supplier", "warehouse"), user, "warehouse__store")


def _lines_json(items):
    """Rows for the JS line editor from saved items."""
    return [{"id": i.variant_id, "name": i.variant.display_name, "sku": i.variant.sku, "unit": i.unit.abbreviation,
             "values": {"quantity": format(i.quantity.normalize(), "f"), "unit_cost": format(i.unit_cost.normalize(), "f")}}
            for i in items]


def _lines_from_post(post, names=("variant", "quantity", "unit_cost")):
    rows, lines = parse_lines(post, list(names)), []
    for row in rows:
        variant = ProductVariant.objects.select_related("product", "product__base_unit", "product__purchase_unit").filter(
            pk=row["variant"] or 0, is_active=True).first()
        if variant is None:
            raise PurchaseError("A product on the order could not be found. Remove the line and add it again.")
        lines.append({"variant": variant,
                      "quantity": decimal_or_error(row["quantity"], "Quantity", minimum=Decimal("0.001"), error=PurchaseError),
                      "unit_cost": decimal_or_error(row.get("unit_cost") or "0", "Cost", minimum=Decimal("0"), error=PurchaseError)})
    return lines


# ================================================================== purchase orders
@access_any(*SEE)
def order_list(request):
    qs = _orders(request.user)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(number__icontains=q) | Q(supplier__name__icontains=q))
    if request.GET.get("status"):
        qs = qs.filter(status=request.GET["status"])
    if request.GET.get("supplier"):
        qs = qs.filter(supplier_id=request.GET["supplier"])
    start, end = parse_date(request.GET.get("from", "")), parse_date(request.GET.get("to", ""))
    if start:
        qs = qs.filter(order_date__gte=start)
    if end:
        qs = qs.filter(order_date__lte=end)
    return render_list(
        request, qs, title="Purchase orders", icon="fa-file-invoice", search_placeholder="Search PO number or supplier",
        date_filters=True, date_from=request.GET.get("from", ""), date_to=request.GET.get("to", ""),
        create_url=reverse("purchases:order_create") if request.user.has_perm(MANAGE) else None, create_label="New purchase order",
        filters=[choice_filter(request, "status", "All statuses", PurchaseOrder.Status.choices),
                 choice_filter(request, "supplier", "All suppliers", Supplier.objects.values_list("pk", "name"))],
        columns=[Column("Order", "number", "link", link="purchases:order_detail"), Column("Supplier", "supplier.name"),
                 Column("Order date", "order_date", "date"), Column("Deliver to", "warehouse.name"),
                 Column("Total", "total", "money", "end"), Column("Status", "status", "status")],
        actions=[{"label": "Open", "url": "purchases:order_detail", "icon": "fa-eye"}], empty_text="No purchase orders yet.",
    )


def _order_form(request, po):
    initial = {}
    if po:
        initial = {"supplier": po.supplier_id, "warehouse": po.warehouse_id, "order_date": po.order_date,
                   "expected_date": po.expected_date, "discount_amount": po.discount_amount, "tax_rate": po.tax_rate,
                   "notes": po.notes}
    elif request.GET.get("supplier"):
        initial["supplier"] = request.GET["supplier"]
    form = OrderForm(request.POST or None, user=request.user, initial=initial)
    initial_lines = _lines_json(po.items.select_related("variant", "variant__product", "unit")) if po else []
    if request.method == "POST":
        try:
            lines = _lines_from_post(request.POST)
            initial_lines = [{"id": l["variant"].pk, "name": l["variant"].display_name, "sku": l["variant"].sku,
                              "unit": l["variant"].product.unit_for_purchase.abbreviation,
                              "values": {"quantity": str(l["quantity"]), "unit_cost": str(l["unit_cost"])}} for l in lines]
            if form.is_valid():
                cd = form.cleaned_data
                saved = services.save_order(po=po, user=request.user, supplier=cd["supplier"], warehouse=cd["warehouse"],
                                            order_date=cd["order_date"], expected_date=cd["expected_date"],
                                            discount_amount=cd["discount_amount"], tax_rate=cd["tax_rate"],
                                            notes=cd["notes"], lines=lines, request=request)
                messages.success(request, f"{saved.number} saved as a draft. Submit it when it is ready for approval.")
                return redirect("purchases:order_detail", pk=saved.pk)
        except PurchaseError as exc:
            form.add_error(None, str(exc))
    return render(request, "purchases/order_form.html", {"form": form, "po": po, "initial_lines": initial_lines})


@access_required(MANAGE)
def order_create(request):
    return _order_form(request, None)


@access_required(MANAGE)
def order_edit(request, pk):
    po = get_object_or_404(_orders(request.user), pk=pk)
    if not po.is_draft:
        messages.error(request, "Only draft orders can be edited.")
        return redirect("purchases:order_detail", pk=pk)
    return _order_form(request, po)


@access_any(*SEE)
def order_detail(request, pk):
    po = get_object_or_404(_orders(request.user), pk=pk)
    return render(request, "purchases/order_detail.html", {
        "po": po, "items": po.items.select_related("variant", "variant__product", "unit"),
        "receipts": po.receipts.select_related("received_by"), "payments": po.payments.all(),
        "returns": po.returns.all(), "can_manage": request.user.has_perm(MANAGE),
        "can_approve": request.user.has_perm(APPROVE), "can_receive": request.user.has_perm(RECEIVE),
    })


@access_any(*SEE)
def order_print(request, pk):
    po = get_object_or_404(_orders(request.user), pk=pk)
    return render(request, "purchases/order_print.html", {"po": po, "items": po.items.select_related("variant", "variant__product", "unit")})


def _transition(request, pk, func, perm, done):
    if not request.user.has_perm(perm):
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied
    po = get_object_or_404(_orders(request.user), pk=pk)
    try:
        func(po, request.user, request=request)
        messages.success(request, done.format(number=po.number))
    except PurchaseError as exc:
        messages.error(request, str(exc))
    return redirect("purchases:order_detail", pk=pk)


@access_required(MANAGE)
@require_POST
def order_submit(request, pk):
    return _transition(request, pk, services.submit, MANAGE, "{number} was submitted for approval.")


@access_required(APPROVE)
@require_POST
def order_approve(request, pk):
    return _transition(request, pk, services.approve, APPROVE, "{number} was approved. Goods can now be received.")


@access_required(MANAGE)
@require_POST
def order_draft(request, pk):
    return _transition(request, pk, services.return_to_draft, MANAGE, "{number} is a draft again and can be edited.")


@access_required(MANAGE)
@require_POST
def order_cancel(request, pk):
    return _transition(request, pk, services.cancel, MANAGE, "{number} was cancelled.")


# ================================================================== receiving
@access_required(RECEIVE)
def order_receive(request, pk):
    po = get_object_or_404(_orders(request.user), pk=pk)
    if not po.can_receive:
        messages.error(request, "Goods can only be received on approved orders.")
        return redirect("purchases:order_detail", pk=pk)
    items = list(po.items.select_related("variant", "variant__product", "unit").filter())
    items = [i for i in items if i.remaining_quantity > 0]
    errors = []
    if request.method == "POST":
        try:
            lines = []
            for item in items:
                raw = request.POST.get(f"qty_{item.pk}", "").strip()
                if raw in ("", "0"):
                    continue
                expiry_raw = request.POST.get(f"expiry_{item.pk}", "").strip()
                expiry = parse_date(expiry_raw)
                if expiry_raw and expiry is None:
                    raise PurchaseError(f"Enter a valid expiry date for {item.variant.display_name}.")
                lines.append({"item": item, "batch_number": request.POST.get(f"batch_{item.pk}", "").strip(), "expiry_date": expiry,
                              "quantity": decimal_or_error(raw, f"Quantity for {item.variant.display_name}", minimum=Decimal("0"), error=PurchaseError)})
            receipt = services.receive(po, request.user, lines, note=request.POST.get("note", ""), request=request)
            messages.success(request, f"Received into stock: {receipt.number}.")
            return redirect("purchases:receipt_detail", pk=receipt.pk)
        except PurchaseError as exc:
            errors.append(str(exc))
        except services.StockError as exc:
            errors.append(str(exc))
    return render(request, "purchases/order_receive.html", {"po": po, "items": items, "errors": errors, "posted": request.POST})


@access_required(RECEIVE)
def receipt_list(request):
    qs = scope_store(GoodsReceipt.objects.select_related("purchase_order", "purchase_order__supplier", "warehouse", "received_by"),
                     request.user, "warehouse__store")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(number__icontains=q) | Q(purchase_order__number__icontains=q) | Q(purchase_order__supplier__name__icontains=q))
    return render_list(
        request, qs, title="Goods receipts", icon="fa-dolly", search_placeholder="Search receipt, order or supplier",
        columns=[Column("Receipt", "number", "link", link="purchases:receipt_detail"), Column("Order", "purchase_order.number"),
                 Column("Supplier", "purchase_order.supplier.name"), Column("Location", "warehouse.name"),
                 Column("Received", "received_at", "datetime"), Column("By", "received_by.username"),
                 Column("Value", "total", "money", "end")],
        actions=[{"label": "Open", "url": "purchases:receipt_detail", "icon": "fa-eye"}], empty_text="Nothing received yet.",
    )


@access_required(RECEIVE)
def receipt_detail(request, pk):
    receipt = get_object_or_404(scope_store(GoodsReceipt.objects.select_related(
        "purchase_order", "purchase_order__supplier", "warehouse", "received_by"), request.user, "warehouse__store"), pk=pk)
    return render(request, "purchases/receipt_detail.html", {
        "receipt": receipt, "items": receipt.items.select_related("po_item", "po_item__variant", "po_item__variant__product", "po_item__unit")})


# ================================================================== supplier payments
@access_required(MANAGE)
def payment_create(request):
    po = None
    if request.GET.get("po"):
        po = get_object_or_404(_orders(request.user), pk=request.GET["po"])
        supplier = po.supplier
    else:
        supplier = get_object_or_404(Supplier, pk=request.GET.get("supplier") or 0)
    from .selectors import supplier_balance

    due = po.balance_due if po else supplier_balance(supplier)
    form = PaymentForm(request.POST or None, initial={"amount": due if due > 0 else ""})
    back = reverse("purchases:order_detail", args=[po.pk]) if po else reverse("suppliers:supplier_detail", args=[supplier.pk])
    if request.method == "POST" and form.is_valid():
        cd = form.cleaned_data
        try:
            payment = services.record_payment(supplier=supplier, user=request.user, amount=cd["amount"], method=cd["method"],
                                              reference=cd["reference"], paid_on=cd["paid_on"], note=cd["note"],
                                              purchase_order=po, request=request)
        except PurchaseError as exc:
            form.add_error("amount", str(exc))
        else:
            messages.success(request, f"Payment of {payment.amount:,.2f} recorded.")
            return redirect(back)
    return render(request, "form_page.html", {
        "form": form, "back_url": back, "submit_label": "Record payment",
        "title": f"Record payment: {po.number if po else supplier.name}",
        "subtitle": f"Currently owed to {supplier.name}{' on this order' if po else ''}: {due:,.2f}",
    })


# ================================================================== purchase returns
@access_required(MANAGE)
def return_list(request):
    qs = scope_store(PurchaseReturn.objects.select_related("supplier", "warehouse", "created_by"), request.user, "warehouse__store")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(number__icontains=q) | Q(supplier__name__icontains=q) | Q(reason__icontains=q))
    return render_list(
        request, qs, title="Purchase returns", icon="fa-truck-arrow-right", search_placeholder="Search return, supplier or reason",
        create_url=reverse("purchases:return_create"), create_label="New purchase return",
        columns=[Column("Return", "number", "link", link="purchases:return_detail"), Column("Supplier", "supplier.name"),
                 Column("Date", "created_at", "datetime"), Column("Reason", "reason"),
                 Column("Credit", "credit_amount", "money", "end"), Column("By", "created_by.username")],
        actions=[{"label": "Open", "url": "purchases:return_detail", "icon": "fa-eye"}], empty_text="No purchase returns yet.",
    )


@access_required(MANAGE)
def return_create(request):
    form = ReturnForm(request.POST or None, user=request.user, initial={"supplier": request.GET.get("supplier")})
    initial_lines = []
    if request.method == "POST":
        try:
            lines = _lines_from_post(request.POST)
            initial_lines = [{"id": l["variant"].pk, "name": l["variant"].display_name, "sku": l["variant"].sku,
                              "unit": l["variant"].product.unit_for_purchase.abbreviation,
                              "values": {"quantity": str(l["quantity"]), "unit_cost": str(l["unit_cost"])}} for l in lines]
            if form.is_valid():
                ret = services.create_return(supplier=form.cleaned_data["supplier"], warehouse=form.cleaned_data["warehouse"],
                                             lines=lines, reason=form.cleaned_data["reason"], user=request.user, request=request)
                messages.success(request, f"Return {ret.number} recorded. Stock was removed and the supplier balance reduced.")
                return redirect("purchases:return_detail", pk=ret.pk)
        except (PurchaseError, services.StockError) as exc:
            form.add_error(None, str(exc))
    return render(request, "purchases/return_form.html", {"form": form, "initial_lines": initial_lines})


@access_required(MANAGE)
def return_detail(request, pk):
    ret = get_object_or_404(scope_store(PurchaseReturn.objects.select_related("supplier", "warehouse", "created_by"),
                                        request.user, "warehouse__store"), pk=pk)
    return render(request, "purchases/return_detail.html", {
        "ret": ret, "items": ret.items.select_related("variant", "variant__product", "unit")})

"""Explicit branch-bound projections. Never pass a staff grant into global CRUD."""
import csv
from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Sum
from django.db.models.functions import TruncDate
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.core.utils import listing_pagination
from apps.purchases.scope import PurchaseScope


def listing(request, branch, module, live):
    from apps.customers.models import Customer
    from apps.expenses.models import Expense
    from apps.promotions.scope import business_promotions
    from apps.reports.scope import branch_sales
    from apps.suppliers.models import Supplier

    if module == "customers":
        headers = ["Customer on branch sales"]
        rows = Customer.objects.filter(sales__in=branch_sales(branch)).order_by(
            "name", "pk").values_list("name").distinct()
    elif module == "suppliers":
        headers = ["Supplier on branch orders"]
        rows = Supplier.objects.filter(orders__in=PurchaseScope(request.user, branch=branch).orders()).order_by(
            "name", "pk").values_list("name").distinct()
    elif module == "purchases":
        headers = ["Order", "Date", "Status", "Total"]
        rows = PurchaseScope(request.user, branch=branch).orders().order_by(
            "-order_date", "-pk").values_list("number", "order_date", "status", "total", "pk")
    elif module == "promotions":
        headers = ["Branch promotion", "Start", "End", "Active"]
        rows = business_promotions(branch.business_entity_id).filter(stores=branch).order_by(
            "-starts_on", "-pk").values_list("name", "starts_on", "ends_on", "is_active")
    elif module == "expenses":
        headers = ["Date", "Category", "Payee", "Amount"]
        rows = Expense.objects.filter(store=branch, category__business_entity_id=branch.business_entity_id).values_list(
            "expense_date", "category__name", "payee", "amount", "pk", "created_by_id")
    elif module == "reports":
        headers = ["Date", "Receipts", "Sales before returns"]
        rows = branch_sales(branch).annotate(
            day=TruncDate("created_at")).values("day").annotate(
            receipts=Count("pk"), gross=Sum("total")).order_by("-day").values_list("day", "receipts", "gross")
        if request.GET.get("export"):
            if "export_sales_summary" not in live or request.GET["export"] != "csv":
                raise PermissionDenied
            response = HttpResponse(content_type="text/csv", headers={
                "Content-Disposition": 'attachment; filename="daily-sales.csv"'})
            writer = csv.writer(response)
            writer.writerow(headers)
            writer.writerows(rows.iterator())
            return response
    else:
        raise PermissionDenied
    return render(request, "accounts/branch_operations.html", {
        **listing_pagination(request, rows), "branch": branch, "module": module,
        "headers": headers, "live": live,
    })


@transaction.atomic
def expense(request, branch, live, pk=None):
    from apps.audit_logs.services import snapshot
    from apps.core.crud import save_form_with_audit
    from apps.expenses.forms import EXPENSE_FIELDS, ExpenseForm
    from apps.expenses.models import Expense

    from apps.core.store_treasury import controls_expenses
    if pk is None and controls_expenses(branch):
        raise PermissionDenied("Submit an expense request through treasury.")
    required = "edit_own_expense" if pk is not None else "create_expense"
    if required not in live:
        raise PermissionDenied
    obj = (get_object_or_404(Expense.objects.select_for_update(), pk=pk, store=branch,
                             category__business_entity_id=branch.business_entity_id, created_by=request.user)
           if pk is not None else Expense(store=branch, created_by=request.user))
    if pk is not None and hasattr(obj, "funding_request"):
        raise PermissionDenied("A posted treasury expense is immutable.")
    before = snapshot(obj, EXPENSE_FIELDS) if pk is not None else {}
    form = ExpenseForm(request.POST if request.method == "POST" else None, user=request.user, instance=obj, branch=branch)
    # Branch and author are server-selected. Attachments stay in the existing review workflow.
    del form.fields["store"], form.fields["receipt"]
    back = reverse("accounts:branch_records", args=["expenses"]) + f"?branch={branch.pk}"
    if request.method == "POST" and form.is_valid():
        save_form_with_audit(request, form, module="expenses", fields=EXPENSE_FIELDS, old=before, label="Expense")
        return redirect(back)
    return render(request, "form_page.html", {"form": form, "back_url": back,
        "title": ("Edit expense" if pk is not None else "Add expense") + " · " + branch.name})


def stock_operation(request, branch, live, operation):
    from django import forms
    from django.contrib import messages
    from apps.catalog.models import ProductVariant
    from apps.inventory import services
    from apps.inventory.forms import AdjustForm, CountForm, TransferForm

    class SingleTransfer(TransferForm):
        variant = forms.ModelChoiceField(queryset=ProductVariant.objects.none(), label="Product")
        quantity = forms.DecimalField(min_value=Decimal("0.001"), max_digits=14, decimal_places=3,
                                      label="Quantity in base units")

    operations = {
        "adjust": ("adjust_stock", AdjustForm, "Adjust stock"),
        "transfer": ("transfer_stock", SingleTransfer, "Transfer within branch"),
        "count": ("start_count", CountForm, "Start a physical count"),
    }
    if operation not in operations or operations[operation][0] not in live:
        raise PermissionDenied
    _, form_type, title = operations[operation]
    form = form_type(request.POST if request.method == "POST" else None, user=request.user)
    for name, field in form.fields.items():
        if name.endswith("store"):
            field.queryset = field.queryset.filter(pk=branch.pk)
            field.initial = branch.pk
            field.disabled = True
        elif name.endswith("warehouse"):
            field.queryset = field.queryset.filter(store=branch)
    if operation == "count":
        del form.fields["category"]
    else:
        field = form.fields["variant"]
        field.widget = forms.Select(attrs={"class": "form-select"})
        field.queryset = ProductVariant.objects.filter(product__business_entity_id=branch.business_entity_id,
            stock_levels__warehouse__store=branch,
            stock_levels__warehouse__is_active=True, product__is_active=True, is_active=True
        ).select_related("product", "product__base_unit").distinct()
    back = reverse("accounts:branch_records", args=["inventory"]) + f"?branch={branch.pk}"
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        args = dict(user=request.user, note=data["note"])
        try:
            if operation == "count":
                count = services.create_count(warehouse=data["warehouse"], **args)
                message = f"Count {count.number} started. An inventory manager can review the count."
            elif operation == "adjust":
                reason, qty = form.movement_type_and_sign()
                if qty > 0 and data["variant"].product.track_batches:
                    raise services.StockError("Use the inventory manager workflow for incoming tracked batches.")
                services.adjust_stock(warehouse=data["warehouse"], variant=data["variant"], quantity=qty,
                    reason=reason, batch_number=data["batch_number"], expiry_date=data["expiry_date"],
                    request=request, **args)
                message = "Stock adjustment recorded."
            else:
                qty, variant = data["quantity"], data["variant"]
                if not variant.product.base_unit.allow_decimal and qty != qty.to_integral_value():
                    raise services.StockError("Enter a whole number for this product.")
                transfer = services.transfer_stock(from_warehouse=data["from_warehouse"],
                    to_warehouse=data["to_warehouse"], lines=[(variant, qty)], request=request, **args)
                message = f"Transfer {transfer.number} completed."
        except services.StockError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, message)
            return redirect(back)
    return render(request, "form_page.html", {"form": form, "title": f"{title} · {branch.name}",
        "back_url": back, "submit_label": title})


@transaction.atomic
def order(request, branch, live, pk):
    from django.contrib import messages
    from django.core import signing
    from apps.purchases import services
    from apps.purchases.models import PurchaseOrder

    orders = PurchaseScope(request.user, branch=branch).orders()
    if request.method == "POST":
        orders = orders.select_for_update()
    po = get_object_or_404(orders, pk=pk)
    items = po.items.select_related("variant__product", "unit")
    if request.method == "POST":
        items = items.select_for_update()
    items = list(items)
    review = signing.Signer(salt="staff-order").sign_object([
        request.user.pk, branch.pk, po.pk, po.updated_at.isoformat(), po.status,
        po.supplier_id, po.warehouse_id, str(po.total),
        [(item.pk, item.variant_id, item.unit_id, str(item.quantity), str(item.unit_cost)) for item in items],
    ], compress=True)
    action = {PurchaseOrder.Status.DRAFT: "submit_purchase",
              PurchaseOrder.Status.PENDING: "approve_purchases"}.get(po.status)
    if action not in live:
        action = None
    if request.method == "POST":
        if not action or request.POST.get("action") != action:
            raise PermissionDenied
        if request.POST.get("review") != review:
            messages.error(request, "The order changed. Review it again.")
        else:
            transition = services.submit if action == "submit_purchase" else services.approve
            try:
                transition(po, request.user, request=request, branch=branch)
            except services.PurchaseError as exc:
                messages.error(request, str(exc))
            else:
                messages.success(request, "Purchase order updated.")
        return redirect(request.get_full_path())
    return render(request, "accounts/branch_order.html", dict(branch=branch, po=po, items=items,
                  review=review, action=action, live=live))

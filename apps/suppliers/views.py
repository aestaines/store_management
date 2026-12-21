from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.audit_logs import services as audit
from apps.core.crud import apply_search, delete_with_audit, model_form_view, render_list, save_form_with_audit
from apps.core.decorators import access_required
from apps.purchases.scope import PurchaseScope
from apps.core.tables import Column, choice_filter

from .forms import SUPPLIER_FIELDS, SupplierForm, SupplierProductForm
from .models import Supplier, SupplierProduct

MANAGE = "accounts.manage_suppliers"


@access_required(MANAGE)
def supplier_list(request):
    from apps.purchases.selectors import annotate_supplier_balance

    scope = PurchaseScope(request.user)
    qs = annotate_supplier_balance(scope.suppliers, scope=scope)
    qs = apply_search(qs, request.GET.get("q"), ["name", "contact_person", "phone", "email"])
    status = request.GET.get("status")
    if status in ("active", "inactive"):
        qs = qs.filter(is_active=(status == "active"))
    if request.GET.get("owing"):
        qs = qs.filter(balance__gt=0)
    return render_list(
        request, qs, title="Suppliers", icon="fa-industry", search_placeholder="Search name, contact, phone or email",
        create_url=reverse("suppliers:supplier_create"), create_label="Add supplier",
        filters=[choice_filter(request, "status", "Any status", [("active", "Active"), ("inactive", "Inactive")]),
                 {"name": "owing", "label": "All balances", "selected": request.GET.get("owing", ""), "options": [("1", "With balance owing")]}],
        columns=[Column("Supplier", "name", "link", link="suppliers:supplier_detail"), Column("Contact", "contact_person"),
                 Column("Phone", "phone"), Column("Terms", "get_payment_terms_display"),
                 Column("Balance owing", "balance", "money", "end"), Column("Status", "is_active", "bool")],
        actions=[{"label": "View", "url": "suppliers:supplier_detail", "icon": "fa-eye"},
                 {"label": "Edit", "url": "suppliers:supplier_edit", "icon": "fa-pen"}],
        empty_text="No suppliers yet.",
    )


@access_required(MANAGE)
def supplier_create(request):
    supplier = Supplier(business_entity_id=PurchaseScope(request.user).business_id)
    return model_form_view(request, SupplierForm, supplier, module="suppliers", fields=SUPPLIER_FIELDS, label="Supplier",
                           success_url=lambda s: reverse("suppliers:supplier_detail", args=[s.pk]), title="Add supplier",
                           back_url=reverse("suppliers:supplier_list"))


@access_required(MANAGE)
def supplier_edit(request, pk):
    supplier = get_object_or_404(PurchaseScope(request.user).suppliers, pk=pk)
    return model_form_view(request, SupplierForm, supplier, module="suppliers", fields=SUPPLIER_FIELDS, label="Supplier",
                           success_url=lambda s: reverse("suppliers:supplier_detail", args=[s.pk]),
                           title=f"Edit supplier: {supplier.name}", back_url=reverse("suppliers:supplier_detail", args=[pk]))


@access_required(MANAGE)
@require_POST
def supplier_toggle(request, pk):
    supplier = get_object_or_404(PurchaseScope(request.user).suppliers, pk=pk)
    old = {"is_active": supplier.is_active}
    from apps.core.lifecycle import blocked
    if blocked(request, supplier):
        return redirect("suppliers:supplier_detail", pk=pk)
    supplier.is_active = not supplier.is_active
    supplier.save(update_fields=["is_active", "updated_at"])
    audit.record(audit.Action.UPDATE, "suppliers", request=request, instance=supplier, old=old,
                 new={"is_active": supplier.is_active}, message=f"Supplier '{supplier.name}' status changed")
    messages.success(request, f"'{supplier.name}' is now {'active' if supplier.is_active else 'inactive'}.")
    return redirect("suppliers:supplier_detail", pk=pk)


@access_required(MANAGE)
def supplier_detail(request, pk):
    from apps.purchases.selectors import supplier_balance

    scope = PurchaseScope(request.user)
    supplier = get_object_or_404(scope.suppliers, pk=pk)
    orders = scope.orders().filter(supplier=supplier).select_related("warehouse")[:25]
    return render(request, "suppliers/supplier_detail.html", {
        "supplier": supplier, "balance": supplier_balance(supplier, scope=scope), "orders": orders,
        "payments": scope.payments().filter(supplier=supplier).select_related("purchase_order")[:15],
        "catalog_items": supplier.catalog_items.filter(variant__in=scope.variants).select_related("variant", "variant__product", "variant__product__purchase_unit",
                                                               "variant__product__base_unit"),
        "can_pay": request.user.has_perm("accounts.manage_purchases"),
    })


@access_required(MANAGE)
def supplier_product_add(request, pk):
    supplier = get_object_or_404(PurchaseScope(request.user).suppliers, pk=pk)
    form = SupplierProductForm(request.POST or None, supplier=supplier)
    if request.method == "POST" and form.is_valid():
        item = form.save()
        audit.record(audit.Action.CREATE, "suppliers", request=request, instance=item,
                     new={"supplier": supplier.name, "product": item.variant.display_name}, message="Supplier product added")
        messages.success(request, f"{item.variant.display_name} added to {supplier.name}'s catalogue.")
        return redirect("suppliers:supplier_detail", pk=pk)
    return render(request, "form_page.html", {
        "form": form, "title": f"Add a product to {supplier.name}", "submit_label": "Add product",
        "back_url": reverse("suppliers:supplier_detail", args=[pk])})


@access_required(MANAGE)
@require_POST
def supplier_product_delete(request, pk):
    scope = PurchaseScope(request.user)
    item = get_object_or_404(SupplierProduct, pk=pk, supplier__in=scope.suppliers, variant__in=scope.variants)
    supplier_id = item.supplier_id
    item.delete()
    messages.success(request, "Removed from the supplier's catalogue.")
    return redirect("suppliers:supplier_detail", pk=supplier_id)

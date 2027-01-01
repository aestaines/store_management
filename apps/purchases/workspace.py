"""Purchasing in the validated business and operational branch."""
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError
from django.db.models import Case, Count, F, Q, Value, When
from django.utils import timezone
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.audit_logs import services as audit
from apps.audit_logs.models import AuditLog
from apps.core.crud import render_list, save_form_with_audit
from apps.core.lifecycle import reason
from .workspace_review import narrow, posting_check
from apps.core.store_purchasing import visible
from apps.core.tables import Column, choice_filter
from apps.suppliers.forms import SupplierForm, SUPPLIER_FIELDS
from apps.suppliers.models import Supplier
from . import planning, services
from .forms import OrderForm
from .models import PurchaseOrder
from .scope import PurchaseScope


def prior_authors(user):
    return AuditLog.objects.filter(
        module="purchases", record_type=PurchaseOrder._meta.label, action=audit.Action.PURCHASE, user=user,
        new_values__status__in=[PurchaseOrder.Status.DRAFT, PurchaseOrder.Status.PENDING])


def version(obj):
    return signing.Signer(salt="purchasing").sign_object(
        [obj._meta.label, obj.pk, obj.updated_at.isoformat()] if obj and obj.pk else ["new"])


def check_version(request, obj):
    value = version(obj)
    if request.method == "POST" and request.POST.get("version") != value:
        raise PermissionDenied("This record changed. Reopen it before continuing.")
    return value


def purchasing_page(request, scope, branch, route, pk):
    access = PurchaseScope(request.user, branch=branch)
    post = request.method == "POST"
    query = request.GET.get("q", "").strip()[:100]
    ctx = {"revision": scope.revision, "branch": branch}

    def can(name, method="GET"):
        return visible(request.user, scope, name, method)

    def listing(rows, title, columns, detail, new=None, label="", filters=(), **options):
        return render_list(request, rows, title=title, subtitle=branch.name, columns=columns,
                           filters=filters, **options, search_placeholder="Search " + title.lower(),
                           create_url=reverse(new) if new and can(new) else None, create_label=label,
                           actions=[{"label": "View", "url": detail, "icon": "fa-eye"}], per_page=25)

    if route.startswith("suppliers:supplier_product_"):
        from .workspace_settlement import catalogue
        return catalogue(request, access, ctx, can, route, pk)
    if route == "purchases:payment_create":
        from .workspace_settlement import payments
        return payments(request, access, ctx, can)
    if route == "purchases:return_create":
        from .workspace_settlement import return_goods
        return return_goods(request, access, ctx)
    if route.startswith("purchases:return_"):
        rows = access.returns().select_related("supplier", "warehouse")
        if route == "purchases:return_detail":
            ret = get_object_or_404(rows, pk=pk)
            items = ret.items.select_related("variant__product", "unit")
            return render(request, "purchases/return_detail.html", {
                "ret": ret, "items": items,
                "posting": posting_check(request, scope, ret, items, receipt=False)})
        if query:
            rows = rows.filter(Q(number__icontains=query) | Q(supplier__name__icontains=query)
                               | Q(reason__icontains=query) | Q(items__variant__sku__icontains=query)
                               | Q(items__variant__product__name__icontains=query)).distinct()
        rows, filters, dates = narrow(request, access, rows, "created_at")
        return listing(rows, "Purchase returns", [
            Column("Return", "number", "link", link="purchases:return_detail"),
            Column("Supplier", "supplier.name"), Column("Location", "warehouse.name"),
            Column("Date", "created_at", "datetime"), Column("Credit", "credit_amount", "money"),
        ], "purchases:return_detail",
            "purchases:return_create" if can("purchases:order_detail") else None, "Return goods", filters, **dates)

    if route.startswith("suppliers:"):
        rows = access.suppliers
        if route == "suppliers:supplier_list":
            if query:
                rows = rows.filter(Q(name__icontains=query) | Q(contact_person__icontains=query)
                                   | Q(phone__icontains=query) | Q(email__icontains=query))
            status = request.GET.get("status")
            if status in ("active", "inactive"):
                rows = rows.filter(is_active=status == "active")
            filters = [choice_filter(request, "status", "All statuses",
                                     [("active", "Active"), ("inactive", "Inactive")])]
            filters.append(choice_filter(request, "terms", "All payment terms", Supplier.Terms.choices))
            if request.GET.get("terms"):
                rows = rows.filter(payment_terms=request.GET["terms"])
            if can("purchases:payment_create"):
                from .selectors import annotate_supplier_balance
                filters.append(choice_filter(request, "owing", "All balances", [("1", "Business balance due")]))
                if request.GET.get("owing") == "1":
                    rows = annotate_supplier_balance(rows, scope=access).filter(balance__gt=0)
            return listing(rows, "Suppliers", [
                Column("Supplier", "name", "link", link="suppliers:supplier_detail"),
                Column("Contact", "contact_person"), Column("Phone", "phone"),
                Column("Terms", "get_payment_terms_display"), Column("Active", "is_active", "bool"),
            ], "suppliers:supplier_detail", "suppliers:supplier_create", "Add supplier", filters)
        if post:
            rows = rows.select_for_update()
        obj = get_object_or_404(rows, pk=pk) if pk else Supplier(business_entity_id=scope.business_id)
        ctx.update(supplier=obj, version=check_version(request, obj))
        if route == "suppliers:supplier_detail":
            ctx.update(catalogue=can("suppliers:supplier_product_add"),
                       edit=can("suppliers:supplier_edit"), toggle=can("suppliers:supplier_toggle", "POST"),
                       blocked=reason(obj))
            return render(request, "purchases/workspace_supplier.html", ctx)
        if route == "suppliers:supplier_toggle":
            if reason(obj):
                messages.error(request, reason(obj))
            else:
                obj.is_active = not obj.is_active
                obj.save(update_fields=["is_active", "updated_at"])
                audit.record(audit.Action.UPDATE, "suppliers", request=request, instance=obj,
                             old={"is_active": not obj.is_active}, new={"is_active": obj.is_active})
            return redirect("suppliers:supplier_detail", pk=obj.pk)
        old = audit.snapshot(obj, SUPPLIER_FIELDS) if pk else {}
        form = SupplierForm(request.POST if post else None, instance=obj)
        form.fields.pop("is_active")
        if post and form.is_valid():
            try:
                saved = save_form_with_audit(request, form, module="suppliers", fields=SUPPLIER_FIELDS,
                                             old=old, label="Supplier")
            except IntegrityError:
                form.add_error("name", "Unable to save this supplier. Check for a duplicate name.")
            else:
                messages.success(request, "Supplier saved.")
                return redirect("suppliers:supplier_detail", pk=saved.pk)
        return render(request, "purchases/workspace_supplier.html", dict(ctx, form=form))

    if route == "purchases:receipt_list":
        rows = access.receipts().select_related("purchase_order__supplier", "warehouse")
        if query:
            rows = rows.filter(Q(number__icontains=query) | Q(purchase_order__number__icontains=query)
                               | Q(purchase_order__supplier__name__icontains=query)
                               | Q(items__po_item__purchase_order_id=F("purchase_order_id"),
                                   items__po_item__variant__sku__icontains=query)
                               | Q(items__po_item__purchase_order_id=F("purchase_order_id"),
                                   items__po_item__variant__product__name__icontains=query)
                               | Q(items__po_item__purchase_order_id=F("purchase_order_id"),
                                   items__batch_number__icontains=query)).distinct()
        rows, filters, dates = narrow(request, access, rows, "received_at")
        return listing(rows, "Receiving", [
            Column("Receipt", "number", "link", link="purchases:receipt_detail"),
            Column("Order", "purchase_order.number"), Column("Supplier", "purchase_order.supplier.name"),
            Column("Location", "warehouse.name"), Column("Received", "received_at", "datetime"),
        ], "purchases:receipt_detail", filters=filters, **dates)
    if route == "purchases:receipt_detail":
        receipt = get_object_or_404(access.receipts(), pk=pk)
        items = receipt.items.filter(po_item__purchase_order_id=receipt.purchase_order_id).select_related(
            "po_item__variant__product", "po_item__unit")
        return render(request, "purchases/workspace_receipt.html", dict(
            ctx, receipt=receipt, items=items,
            posting=posting_check(request, scope, receipt, items, receipt=True)))

    if route == "purchases:order_create" and "plan" in request.GET:
        return planning.planner(request, scope, access, ctx)
    orders = access.orders().select_related("supplier", "warehouse")
    if route == "purchases:order_list":
        if query:
            orders = orders.filter(Q(number__icontains=query) | Q(supplier__name__icontains=query)
                                   | Q(items__variant__sku__icontains=query)
                                   | Q(items__variant__product__name__icontains=query)).distinct()
        if request.GET.get("status"):
            orders = orders.filter(status=request.GET["status"])
        orders, filters, dates = narrow(request, access, orders)
        today = timezone.localdate()
        incoming = Q(status__in=planning.INCOMING)
        delivery = {
            "open": ("Outstanding deliveries", incoming),
            "late": ("Overdue", incoming & Q(expected_date__lt=today)),
            "today": ("Due today", incoming & Q(expected_date=today)),
            "future": ("Upcoming", incoming & Q(expected_date__gt=today)),
            "missing": ("No expected date", incoming & Q(expected_date=None)),
        }
        selected = request.GET.get("delivery")
        if selected:
            if selected not in delivery:
                raise PermissionDenied
            orders = orders.filter(delivery[selected][1])
        counts = orders.aggregate(**{key: Count("pk", filter=delivery[key][1], distinct=True)
                                     for key in ("open", "late", "today")})
        orders = orders.annotate(delivery_label=Case(
            *(When(condition, then=Value(label)) for key, (label, condition) in delivery.items() if key != "open"),
            default=Value("—")))
        if selected:
            orders = orders.order_by(F("expected_date").asc(nulls_last=True), "pk")
        toolbar = []
        if planning.allowed(request.user, scope):
            toolbar.append({"label": "Plan purchases", "icon": "fa-list-check", "url": "purchases:order_create",
                            "query": "?plan=1&location=" + request.GET.get("location", "")})
        return listing(orders, "Purchase orders", [
            Column("Order", "number", "link", link="purchases:order_detail"),
            Column("Supplier", "supplier.name"), Column("Location", "warehouse.name"),
            Column("Date", "order_date", "date"), Column("Total", "total", "money"),
            Column("Status", "status", "status"), Column("Expected", "expected_date", "date"),
            Column("Delivery", "delivery_label", "status_label"),
        ], "purchases:order_detail", "purchases:order_create", "New purchase order",
            [choice_filter(request, "status", "All statuses", PurchaseOrder.Status.choices),
             choice_filter(request, "delivery", "All deliveries", [(k, v[0]) for k, v in delivery.items()]),
             *filters], toolbar=toolbar, summary=[(delivery[k][0], counts[k]) for k in counts], **dates)
    po = get_object_or_404(orders.select_for_update() if post else orders, pk=pk) if pk else None
    ctx.update(po=po, version=check_version(request, po))
    if route in {"purchases:order_create", "purchases:order_edit"}:
        if po and not po.is_draft:
            raise PermissionDenied
        return draft(request, ctx, access, scope)
    items = list(po.items.select_related("variant__product__category", "unit"))
    ctx["items"] = items
    if route == "purchases:order_print":
        return render(request, "purchases/order_print.html", ctx)
    if route == "purchases:order_receive":
        return receive(request, ctx)
    pending = po.status == PurchaseOrder.Status.PENDING
    independent = pending and po.created_by_id and po.created_by_id != request.user.pk and not prior_authors(
        request.user).filter(record_id=str(po.pk)).exists()
    revisable = (po.status in (PurchaseOrder.Status.PENDING, PurchaseOrder.Status.APPROVED)
                 and not po.receipts.exists())
    if route == "purchases:order_draft" and not revisable:
        raise PermissionDenied
    if route == "purchases:order_detail":
        ctx.update(overdue=po.can_receive and po.expected_date and po.expected_date < timezone.localdate(),
                   print_order=can("purchases:order_print"),
                   revise=revisable and can("purchases:order_draft", "POST"),
                   payments=po.receipts.exists() and can("purchases:payment_create"),
                   return_goods=po.receipts.exists() and can("purchases:return_create"),
                   edit=po.is_draft and can("purchases:order_edit"),
                   submit=po.is_draft and can("purchases:order_submit", "POST"),
                   approve=independent and can("purchases:order_approve", "POST"),
                   cancel=po.can_cancel and can("purchases:order_cancel", "POST"),
                   receive=po.can_receive and can("purchases:order_receive"))
        return render(request, "purchases/workspace_order.html", ctx)
    if route == "purchases:order_approve" and not independent:
        raise PermissionDenied
    transition = {"purchases:order_submit": services.submit, "purchases:order_approve": services.approve,
                  "purchases:order_draft": services.return_to_draft, "purchases:order_cancel": services.cancel}[route]
    try:
        if transition in (services.submit, services.approve) and (not po.supplier.is_active or not po.warehouse.is_active):
            raise services.PurchaseError("Choose an active supplier and location before proceeding.")
        updated = transition(po, request.user, request, branch=branch)
        messages.success(request, f"{po.number} · {updated.get_status_display()}")
    except services.PurchaseError as exc:
        messages.error(request, str(exc))
    return redirect("purchases:order_detail", pk=po.pk)


class DraftLine(forms.Form):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            field.widget.attrs.update({"class": "form-control", "aria-label": name.replace("_", " ")})


    sku = forms.CharField(max_length=40, widget=forms.TextInput(attrs={"list": "choices", "autocomplete": "off", "placeholder": "Search name or SKU"}))
    quantity = forms.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0.001"))
    unit_cost = forms.DecimalField(max_digits=14, decimal_places=4, min_value=0)


def draft(request, ctx, access, scope):
    branch, po = ctx["branch"], ctx["po"]
    data = request.POST if request.method == "POST" else None
    initial = {name: getattr(po, name + "_id" if name in ("supplier", "warehouse") else name)
               for name in OrderForm.base_fields} if po else {}
    form = OrderForm(data, initial=initial, user=request.user, branch=branch)
    for name in ("discount_amount", "tax_rate"):
        form.fields[name].widget.attrs["step"] = "0.01"
    previous = [{"sku": i.variant.sku, "quantity": i.quantity, "unit_cost": i.unit_cost}
                for i in po.items.select_related("variant")] if po else []
    line_set = forms.formset_factory(DraftLine, extra=0, min_num=1, validate_min=True, max_num=100,
                                     validate_max=True, absolute_max=100, can_delete=True)
    lines = line_set(data, initial=previous, prefix="lines")
    variants = access.variants.filter(is_active=True, product__is_active=True).select_related(
        "product", "product__base_unit", "product__purchase_unit")
    from .draft_choices import choices, stock_access
    show_stock = stock_access(request.user, scope)
    if data is None and ("lookup" in request.GET or "populate" in request.GET or "skus" in request.GET):
        return choices(request, scope, access, variants, po, show_stock)
    if data is not None and form.is_valid() and lines.is_valid():
        try:
            entries = []
            for line in lines.cleaned_data:
                if not line or line.get("DELETE"):
                    continue
                variant = variants.filter(sku__iexact=line["sku"]).first()
                if not variant:
                    raise services.PurchaseError("Choose an active SKU from this business.")
                entries.append(dict(variant=variant, quantity=line["quantity"], unit_cost=line["unit_cost"]))
            saved = services.save_order(user=request.user, po=po, branch=branch, request=request,
                                        lines=entries, **form.cleaned_data)
        except services.PurchaseError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Draft saved. Stock is unchanged.")
            return redirect("purchases:order_detail", pk=saved.pk)
    return render(request, "purchases/workspace_draft.html", dict(ctx, form=form, lines=lines, show_stock=show_stock))


class ReceivedLine(forms.Form):
    quantity = forms.DecimalField(required=False, max_digits=14, decimal_places=3, min_value=0)
    batch = forms.CharField(required=False, max_length=60)
    expiry = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))

    def __init__(self, *args, product, **kwargs):
        super().__init__(*args, **kwargs)
        if not product.requires_batches:
            del self.fields["batch"]
        if not product.requires_expiry:
            del self.fields["expiry"]

    def clean(self):
        data = super().clean()
        if data.get("quantity") and "expiry" in self.fields and "expiry" in data and data["expiry"] is None:
            self.add_error("expiry", "Enter the expiry date printed on this lot.")
        return data


def receive(request, ctx):
    po = ctx["po"]
    if not po.can_receive or not po.warehouse.is_active:
        raise PermissionDenied
    data = request.POST if request.method == "POST" else None
    rows = [(item, ReceivedLine(data, prefix=str(item.pk), product=item.variant.product))
            for item in ctx["items"] if item.remaining_quantity]
    if data is not None and all(line.is_valid() for item, line in rows):
        entries = [dict(item=item, quantity=line.cleaned_data["quantity"], batch_number=line.cleaned_data.get("batch", ""),
                        expiry_date=line.cleaned_data.get("expiry")) for item, line in rows if line.cleaned_data["quantity"]]
        try:
            receipt = services.receive(po, request.user, entries, note=data.get("note", ""),
                                       request=request, branch=ctx["branch"])
        except (services.StockError, services.PurchaseError) as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Goods received into stock.")
            return redirect("purchases:receipt_detail", pk=receipt.pk)
    return render(request, "purchases/workspace_receipt.html", dict(ctx, rows=rows))

"""Supplier catalogue and branch-scoped purchase settlement."""
from django import forms
from django.contrib import messages
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.audit_logs import services as audit
from apps.core.forms import BootstrapFormMixin
from apps.suppliers.models import SupplierProduct
from . import services
from .forms import PaymentForm
from .models import PurchaseOrder, PurchasePayment
from .selectors import annotate_order_balance
from .workspace import check_version, version
from .workspace_review import narrow
from apps.core.tables import choice_filter


class ProductLinkForm(BootstrapFormMixin, forms.ModelForm):
    sku = forms.CharField(max_length=40, label="Business product SKU")

    class Meta:
        model = SupplierProduct
        fields = ["sku", "supplier_sku", "last_cost", "lead_time_days"]


def catalogue(request, access, ctx, can, route, pk):
    post = request.method == "POST"
    links = SupplierProduct.objects.filter(supplier__in=access.suppliers, variant__in=access.variants)
    if route == "suppliers:supplier_product_delete":
        link = get_object_or_404(links.select_for_update(), pk=pk)
        check_version(request, link)
        supplier_id = link.supplier_id
        audit.record(audit.Action.DELETE, "suppliers", request=request, instance=link,
                     old={"supplier": supplier_id, "variant": link.variant_id}, message="Product link removed")
        link.delete()
        messages.success(request, "Supplier product link removed.")
        return redirect("suppliers:supplier_product_add", pk=supplier_id)
    supplier = get_object_or_404(access.suppliers.select_for_update() if post else access.suppliers, pk=pk)
    ctx.update(supplier=supplier, version=check_version(request, supplier))
    form = ProductLinkForm(request.POST if post else None)
    if post:
        if not supplier.is_active:
            raise PermissionDenied
        if form.is_valid():
            variant = access.variants.select_for_update().filter(
                sku__iexact=form.cleaned_data["sku"], is_active=True, product__is_active=True).first()
            if not variant:
                form.add_error("sku", "Choose an active SKU in this business.")
            else:
                link = form.save(commit=False)
                link.supplier, link.variant = supplier, variant
                try:
                    with transaction.atomic():
                        link.save()
                except IntegrityError:
                    form.add_error("sku", "This product could not be linked. Check for an existing link.")
                else:
                    audit.record(audit.Action.CREATE, "suppliers", request=request, instance=link,
                                 new={"supplier": pk, "variant": variant.pk}, message="Product linked")
                    messages.success(request, "Product linked to supplier.")
                    return redirect("suppliers:supplier_product_add", pk=pk)
    links = links.filter(supplier=supplier).select_related("variant__product").order_by("variant__sku")
    page = Paginator(links, 25).get_page(request.GET.get("page"))
    for link in page:
        link.token = version(link)
    ctx.update(page=page, form=form, link=supplier.is_active and can(route, "POST"),
               unlink=can("suppliers:supplier_product_delete", "POST"))
    return render(request, "purchases/workspace_catalogue.html", ctx)


def select_order(request, access, ctx, purpose):
    orders = access.orders().select_related("supplier", "warehouse").filter(
        status__in=[PurchaseOrder.Status.PARTIAL, PurchaseOrder.Status.RECEIVED])
    if "order" not in request.GET and request.method != "POST":
        term = request.GET.get("q", "").strip()[:100]
        if term:
            orders = orders.filter(Q(number__icontains=term) | Q(supplier__name__icontains=term))
        orders, filters, dates = narrow(request, access, orders)
        if purpose == "payments":
            orders = annotate_order_balance(orders)
            filters.append(choice_filter(request, "balance", "All balances", [
                ("due", "Payment due"), ("unpaid", "Unpaid"), ("partial", "Partially paid"),
                ("paid", "Paid in full"), ("credited", "Settled by credit"),
                ("settled", "Settled"), ("credit", "Credit balance")]))
            lookup = {
                "due": Q(order_due__gt=0), "settled": Q(order_due=0), "credit": Q(order_due__lt=0),
                "unpaid": Q(order_due__gt=0, paid_sum=0), "partial": Q(order_due__gt=0, paid_sum__gt=0),
                "paid": Q(order_due=0, paid_sum__gt=0), "credited": Q(order_due=0, paid_sum=0, credit_sum__gt=0),
            }
            balance = request.GET.get("balance")
            if balance:
                orders = orders.filter(lookup[balance]) if balance in lookup else orders.none()
        params = request.GET.copy()
        params.pop("page", None)
        ctx.update(page=Paginator(orders.order_by("-order_date", "-pk"), 20).get_page(request.GET.get("page")),
                   q=term, filters=filters, querystring=params.urlencode(), **dates)
        if purpose == "payments":
            rows = {order.pk: order for order in ctx["page"]}
            for order in rows.values():
                order.methods = []
            methods = PurchasePayment.objects.filter(
                purchase_order_id__in=rows, supplier_id=F("purchase_order__supplier_id")
            ).order_by("method").values_list("purchase_order_id", "method").distinct()
            labels = dict(PurchasePayment.Method.choices)
            for order_id, method in methods:
                rows[order_id].methods.append(labels.get(method, method))
        return None
    key = request.GET.get("order", "")
    if not key.isascii() or not key.isdecimal() or len(key) > 18:
        raise Http404
    post = request.method == "POST"
    po = get_object_or_404(orders.select_for_update() if post else orders, pk=int(key))
    # Serialize decisions against this order and invalidate forms after any ledger change.
    token = signing.Signer(salt="purchasing." + purpose).sign_object([
        version(po), request.user.pk, ctx["revision"], po.payments.count(), po.returns.count(),
        str(po.received_total), str(po.paid_total), str(po.returned_total),
    ])
    if post and request.POST.get("version") != token:
        raise PermissionDenied("Reopen this order to review its latest balance.")
    ctx.update(po=po, version=token)
    return po


def payments(request, access, ctx, can):
    po = select_order(request, access, ctx, "payments")
    ctx["paying"] = True
    if not po:
        return render(request, "purchases/workspace_orders.html", ctx)
    post = request.method == "POST"
    form = PaymentForm(request.POST if post else None)
    if post and form.is_valid():
        try:
            services.record_payment(supplier=po.supplier, purchase_order=po, branch=ctx["branch"],
                                    user=request.user, request=request, **form.cleaned_data)
        except services.PurchaseError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Payment recorded against " + po.number)
            return redirect(reverse("purchases:payment_create") + f"?order={po.pk}")
    paid, credits = po.paid_total, po.returned_total
    due = po.received_total - paid - credits
    ctx.update(due=due, paid=paid, credits=credits, form=form,
               payments=po.payments.filter(supplier_id=po.supplier_id),
               record=can("purchases:payment_create", "POST") and due > 0)
    return render(request, "purchases/workspace_payments.html", ctx)


def return_goods(request, access, ctx):
    from .supplier_credit import returnable, post_credit
    po = select_order(request, access, ctx, "returns")
    if not po:
        return render(request, "purchases/workspace_orders.html", ctx)
    try:
        rows = returnable(po)
        ctx["rows"] = rows
        if request.method == "POST":
            ret = post_credit(po, rows, request)
            messages.success(request, f"{ret.number} recorded. Supplier credit {ret.credit_amount:,.2f}.")
            return redirect("purchases:return_detail", pk=ret.pk)
    except (services.PurchaseError, services.StockError) as exc:
        ctx["error"] = str(exc)
    return render(request, "purchases/workspace_credit.html", ctx)

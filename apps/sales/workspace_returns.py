"""Two-person approval for branch returns. Only approval posts stock and refund records."""
import re
from decimal import Decimal

from django.contrib import messages
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.cache import add_never_cache_headers

from apps.core.action_registry import SALES, action_for
from apps.core.authorization_scope import valid_scope_id
from apps.core.combined_authorization import resolve_combined_actions
from apps.core.operational_workspace import require_operational_workspace
from apps.core.route_action_registry import action_for_route
from apps.core.runtime_authorization import authorized_runtime_transaction
from apps.core.store_sales import synchronized, visible
from apps.inventory.services import StockError, q3
from apps.stores.business_workspace_session import current_workspace
from .models import CashRefund, ReturnRequest, Sale, SaleReturn, SaleReturnItem, ShiftPolicy
from .services import SaleError, money, process_return

PAGE = "sales.returns"
VIEW = action_for(SALES, "returns", "view")


def ready():
    return all(synchronized("sales:return_" + suffix) for suffix in ("list", "detail", "start", "create"))


def allowed(user, scope, code):
    return resolve_combined_actions(
        actor=user, business_id=scope.business_id, branch_id=scope.branch_id, page_key=PAGE,
        contracts=(VIEW, action_for(SALES, "returns", code)),
    ).granted


def scoped_sales(scope):
    return Sale.objects.filter(
            store_id=scope.branch_id, store__business_entity_id=scope.business_id,
            warehouse__store_id=scope.branch_id,
        ).filter(Q(terminal__isnull=True) | Q(terminal__store_id=scope.branch_id)).filter(
            Q(customer__isnull=True) | Q(customer__business_entity_id=scope.business_id))


def dispatch_return(request, route, args, kwargs):
    create = route == "sales:return_create"
    post = request.method == "POST"
    contract = action_for_route(route, request.method)
    scope = current_workspace(request.user, request.session)
    if (not contract or not scope or not scope.branch_id or args
            or not request.resolver_match or request.resolver_match.view_name != route
            or set(kwargs) != ({"pk"} if create else set())
            or (create and not valid_scope_id(kwargs["pk"]))
            or set(request.GET) - (set() if create or post else {"number", "page", "q", "status", "from", "to"})
            or any(len(request.GET.getlist(key)) != 1 for key in request.GET)
            or (post and request.POST.getlist("workspace_revision") != [scope.revision])):
        raise PermissionDenied
    with authorized_runtime_transaction(
        actor=request.user, business_id=scope.business_id, branch_id=scope.branch_id, page_key=PAGE,
        contracts=(VIEW,) if contract == VIEW else (VIEW, contract),
    ):
        if not ready() or require_operational_workspace(request, revision=scope.revision) != scope:
            raise PermissionDenied
        sales = scoped_sales(scope)
        if post and not create:
            response = decide(request, sales, scope)
        else:
            can_request = (allowed(request.user, scope, "request")
                           and visible(request.user, scope, "sales:sale_detail"))
            receipts = sales.filter(status__in=[Sale.Status.COMPLETED, Sale.Status.PARTIAL],
                                    warehouse__is_active=True)
            if not can_request:
                receipts = receipts.none()
            elif not visible(request.user, scope, "sales:sale_detail", branch_wide=True):
                receipts = receipts.filter(cashier=request.user)
            if create:
                if not can_request:
                    raise PermissionDenied
                response = submit(request, receipts, scope, kwargs["pk"])
            else:
                response = queue(request, sales, scope, receipts, can_request)
        add_never_cache_headers(response)
        return response


def queue(request, sales, scope, receipts, can_request):
    number = request.GET.get("number", "").strip()
    if number:
        if not can_request:
            raise PermissionDenied
        matches = list(receipts.filter(number__iexact=number[:80]).values_list("pk", flat=True)[:2])
        if len(number) <= 80 and len(matches) == 1:
            return redirect("sales:return_create", pk=matches[0])
        messages.error(request, "No eligible receipt found at this branch.")
    review = allowed(request.user, scope, "approve")
    rows = ReturnRequest.objects.filter(sale__in=sales).select_related("sale", "requester", "reviewer", "result")
    if not review and not allowed(request.user, scope, "view_branch"):
        rows = rows.filter(requester=request.user)
    elif review and not allowed(request.user, scope, "view_branch"):
        rows = rows.filter(Q(requester=request.user) | Q(reviewer=request.user) | Q(decided=None))
    from .workspace_reporting import local_dates
    term = request.GET.get("q", "").strip()[:100]
    if term:
        rows = rows.filter(sale__number__icontains=term)
    status = request.GET.get("status", "")
    if status == "pending":
        rows = rows.filter(decided=None, result=None)
    elif status == "approved":
        rows = rows.filter(result__isnull=False)
    elif status == "rejected":
        rows = rows.filter(decided__isnull=False, result=None)
    elif status:
        rows = rows.none()
    rows, dates = local_dates(request, rows, "submitted")
    rows = rows.order_by("decided", "-pk")
    query = request.GET.copy()
    query.pop("page", None)
    query.pop("number", None)
    return render(request, "sales/return_requests.html", {
        "q": term, "status": status, "querystring": query.urlencode(), **dates,
        "requests": Paginator(rows, 20).get_page(request.GET.get("page")),
        "revision": scope.revision, "can_request": can_request, "review": review, "number": number,
    })


def proposal(sale, scope, data):
    lines = []
    total = Decimal("0")
    items = list(sale.items.select_related("variant__product__base_unit"))
    fields = {"snapshot", "reason", "refund_method", "workspace_revision", "csrfmiddlewaretoken"}
    for item in items:
        if item.variant.product.business_entity_id != scope.business_id:
            raise Http404
        keys = [f"{prefix}_{item.pk}" for prefix in ("qty", "condition", "restock")]
        fields.update(keys)
        raw = data.get(keys[0]) or "0"
        if not re.fullmatch(r"[0-9]{1,11}(?:\.[0-9]{1,3})?", raw):
            raise SaleError("Use a nonnegative quantity with up to three decimal places.")
        qty = Decimal(raw)
        if not qty:
            continue
        remaining = item.returnable_quantity
        base = q3(qty * item.base_per_unit)
        if (qty > remaining or base <= 0 or base != qty * item.base_per_unit
                or (not item.variant.product.base_unit.allow_decimal and base != int(base))):
            raise SaleError("Check the available quantity and unit for each item.")
        condition = data.get(keys[1])
        if condition not in SaleReturnItem.Condition.values:
            raise SaleError("Select the condition for each returned item.")
        restock = data.get(keys[2]) == "on" and condition == "resellable"
        amount = (item.line_total - item.refunded_total if qty == remaining
                  else money(item.line_total * (qty / item.quantity)))
        if amount < 0 or amount > item.line_total - item.refunded_total:
            raise SaleError("Refund exceeds the remaining paid amount.")
        total += amount
        lines.append(dict(sale_item_id=item.pk, quantity=str(qty), condition=condition, restock=restock,
                          name=item.order_label, sku=item.sku, unit=item.unit, amount=str(amount)))
    if set(data) - fields or any(len(data.getlist(k)) != 1 for k in data):
        raise PermissionDenied
    if not lines:
        raise SaleError("Enter at least one return quantity.")
    return lines, total


def submit(request, receipts, scope, pk):
    if request.method == "POST":
        receipts = receipts.select_for_update()
    sale = get_object_or_404(receipts, pk=pk)
    if hasattr(sale, "credit_receivable"):
        return HttpResponse("Credit-sale returns require the receivable adjustment workflow.", status=409)
    items = sale.items.filter(variant__product__business_entity_id=scope.business_id)
    if items.count() != sale.items.count():
        raise Http404
    snapshot = signing.Signer(salt="sales.return").sign(f"{sale.pk}:{sale.return_requests.count()}:{request.user.pk}")
    error = ""
    if request.method == "POST":
        try:
            if request.POST.get("snapshot") != snapshot:
                raise SaleError("This receipt has changed. Reopen the original receipt.")
            reason = request.POST.get("reason", "").strip()
            method = request.POST.get("refund_method")
            if not reason or len(reason) > 255 or method not in SaleReturn.RefundMethod.values:
                raise SaleError("Enter a reason and choose a refund method.")
            if sale.return_requests.filter(decided=None).exists():
                raise SaleError("This receipt already has a pending return request.")
            lines, total = proposal(sale, scope, request.POST)
            ReturnRequest.objects.create(sale=sale, requester=request.user, method=method, reason=reason,
                                         lines=lines, amount=total)
        except SaleError as exc:
            error = str(exc)
        else:
            messages.success(request, "Return submitted for independent review. No refund recorded yet.")
            return redirect("sales:return_start")
    return render(request, "sales/return_form.html", {
        "revision": scope.revision, "snapshot": snapshot, "sale": sale, "items": items, "posted": request.POST,
        "error": error, "methods": SaleReturn.RefundMethod.choices,
    }, status=400 if error else 200)


def decide(request, sales, scope):
    data = request.POST
    if (set(data) - {"workspace_revision", "csrfmiddlewaretoken", "decision", "proposal", "reason"}
            or any(len(data.getlist(k)) != 1 for k in data)
            or not re.fullmatch("[1-9][0-9]{0,17}", data.get("proposal", ""))):
        raise PermissionDenied
    row = get_object_or_404(ReturnRequest.objects.select_for_update(), pk=data["proposal"], sale__in=sales)
    if row.requester_id == request.user.pk or row.decided:
        raise PermissionDenied
    reason = data.get("reason", "").strip()
    if data.get("decision") == "reject" and 0 < len(reason) <= 255:
        row.rejection = reason
        messages.success(request, "Request rejected. Stock and refund records are unchanged.")
    elif data.get("decision") == "approve":
        sale = get_object_or_404(sales.select_for_update(), pk=row.sale_id, warehouse__is_active=True,
                                 status__in=[Sale.Status.COMPLETED, Sale.Status.PARTIAL])
        try:
            with transaction.atomic():
                validate_allocations(sale, row, scope)
                result = process_return(sale=sale, user=request.user, items=row.lines, reason=row.reason,
                                        refund_method=row.method, request=request)
                if result.refund_amount != row.amount or any(
                    line.refund_amount != Decimal(entry["amount"])
                    for line, entry in zip(result.items.order_by("pk"), row.lines, strict=True)
                ):
                    raise SaleError("Refund changed. Reject this request and submit a new one.")
        except (SaleError, StockError) as exc:
            messages.error(request, str(exc))
            return redirect("sales:return_start")
        row.result = result
        if (result.refund_method == SaleReturn.RefundMethod.CASH and result.refund_amount > 0
                and ShiftPolicy.objects.filter(business_id=scope.business_id, enabled=True).exists()):
            CashRefund.objects.create(returned=result, store_id=scope.branch_id)
            messages.success(request, f"{result.number} approved. Pay {result.refund_amount:,.2f} through POS → Shift → Cash refunds.")
        else:
            messages.success(request, f"{result.number} recorded. Issue the {result.refund_amount:,.2f} refund separately.")
    else:
        raise PermissionDenied
    row.reviewer = request.user
    row.decided = timezone.now()
    row.save(update_fields=["reviewer", "decided", "result", "rejection"])
    return redirect("sales:return_detail", pk=row.result_id) if row.result_id else redirect("sales:return_start")


def validate_allocations(sale, row, scope):
    items = {i.pk: i for i in sale.items.select_for_update().select_related("variant__product")}
    if any(i.variant.product.business_entity_id != scope.business_id for i in items.values()):
        raise Http404
    for line in row.lines:
        item = items.get(line["sale_item_id"])
        if not item:
            raise Http404
        qty = Decimal(line["quantity"])
        available = Decimal("0")
        for part in item.allocations.select_for_update().select_related("batch"):
            if part.batch_id and part.batch.variant_id != item.variant_id:
                raise Http404
            available += part.base_quantity - part.returned_base_quantity
        if qty > item.returnable_quantity or available < q3(qty * item.base_per_unit):
            raise SaleError("Return exceeds remaining stock allocations. Review the original sale.")

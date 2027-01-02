"""Branch kitchen queue. The sale lock also serializes returns with pickup."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import F, Prefetch
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.audit_logs import services as audit
from apps.core import store_sales
from apps.core.authorization_scope import valid_scope_id
from apps.core.combined_authorization import resolve_combined_actions
from apps.core.operational_workspace import require_operational_workspace
from apps.core.route_action_registry import action_for_route
from apps.core.runtime_authorization import authorized_runtime_transaction
from apps.stores.business_workspace_session import current_workspace
from apps.stores.models import Store
from .models import KitchenTicket, Sale, SaleItem


def remaining():
    return SaleItem.objects.filter(needs_preparation=True, quantity__gt=F("returned_quantity"))


def active(scope):
    return KitchenTicket.objects.filter(
        sale__store_id=scope.branch_id, sale__store__business_entity_id=scope.business_id,
        claimed_at=None,
    ).exclude(sale__status=Sale.Status.RETURNED)


def conflict():
    return JsonResponse({"error": "Order changed. Review the updated queue."}, status=409)


def change(request, scope, route, pk):
    ticket = get_object_or_404(active(scope), pk=pk)
    Sale.objects.select_for_update().get(pk=ticket.sale_id)
    ticket = KitchenTicket.objects.select_for_update().get(pk=pk)
    if ticket.claimed_at or request.POST.get("version") != str(ticket.version):
        return conflict()
    lines = list(remaining().select_for_update().filter(sale_id=ticket.sale_id))
    if not lines:
        return conflict()
    if route == "sales:kitchen_claim":
        if not all(line.prepared_at for line in lines):
            return JsonResponse({"error": "Finish every item before pickup."}, status=409)
        ticket.claimed_by = request.user
        ticket.claimed_at = timezone.now()
        event = "Claimed"
    else:
        line = next((i for i in lines if str(i.pk) == request.POST.get("line")), None)
        if not line or request.POST.get("done") not in ("0", "1"):
            raise PermissionDenied
        done = request.POST["done"] == "1"
        if bool(line.prepared_at) == done:
            return conflict()
        line.prepared_at = timezone.now() if done else None
        line.prepared_by = request.user if done else None
        line.save(update_fields=["prepared_at", "prepared_by"])
        event = f"{'Prepared' if done else 'Reopened'} line {line.pk}"
    ticket.version += 1
    ticket.save(update_fields=["claimed_by", "claimed_at", "version"])
    audit.record(audit.Action.UPDATE, "sales", request=request, instance=ticket,
                 message=f"{ticket.number} · {event}", new={"version": ticket.version})
    return JsonResponse({"ok": True})


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def queue(request, pk=None):
    route = request.resolver_match.view_name
    scope = current_workspace(request.user, request.session)
    if not store_sales.enabled() or not scope or not scope.branch_id or not store_sales.synchronized(route):
        raise PermissionDenied
    view = action_for_route("sales:kitchen", "GET")
    action = action_for_route(route, request.method)
    if not action or (pk is not None and not valid_scope_id(pk)):
        raise PermissionDenied
    access = dict(actor=request.user, business_id=scope.business_id, branch_id=scope.branch_id,
                  page_key="sales.kitchen")
    with authorized_runtime_transaction(**access, contracts=(view,) if not pk else (view, action)):
        revision = request.POST.get("revision") if request.method == "POST" else request.GET.get("revision", scope.revision)
        if require_operational_workspace(request, revision=revision) != scope:
            raise PermissionDenied
        if request.method == "POST":
            return change(request, scope, route, pk)
        display = request.GET.get("display") == "1"
        if "feed" not in request.GET:
            from apps.core import store_fulfillment
            return render(request, "sales/order_pickup.html" if display else "sales/kitchen.html", {
                "online_preparation": store_fulfillment.visible(request.user, scope, "preparation"),
                "branch": get_object_or_404(Store, pk=scope.branch_id, business_entity_id=scope.business_id),
                "revision": scope.revision,
            })

        def allowed(name):
            return not display and store_sales.synchronized(name) and resolve_combined_actions(
                **access, contracts=(view, action_for_route(name, "POST"))).granted

        tickets = active(scope).select_related("sale").prefetch_related(
            Prefetch("sale__items", queryset=remaining(), to_attr="kitchen_lines")
        ).order_by("sale__created_at", "pk")
        orders = []
        for ticket in tickets:
            lines = ticket.sale.kitchen_lines
            if not lines:
                continue
            done = sum(bool(item.prepared_at) for item in lines)
            status = "ready" if done == len(lines) else "preparing" if done else "waiting"
            order = {"number": ticket.number, "status": status}
            if not display:
                order.update(dining=ticket.sale.get_dining_display(), id=ticket.pk, version=ticket.version, created=ticket.sale.created_at,
                             done=done, lines=[dict(id=i.pk, name=i.product_name, options=i.customization,
                                                   quantity=format(i.returnable_quantity, "f").rstrip("0").rstrip("."),
                                                   unit=i.unit, prepared=bool(i.prepared_at)) for i in lines])
            orders.append(order)
        return JsonResponse({"orders": orders, "prepare": allowed("sales:kitchen_prepare"),
                             "claim": allowed("sales:kitchen_claim")})

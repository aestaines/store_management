"""Live work queues. Derive recipients from current branch grants and document state."""
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import JsonResponse
from django.urls import reverse

from apps.stores.business_workspace_session import current_workspace
from apps.stores.models import Store
from . import store_inventory, store_pos, store_purchasing, store_sales


def purchasing(user, scope, branch, add):
    from apps.purchases.models import PurchaseOrder
    from apps.purchases.scope import PurchaseScope
    from apps.purchases.selectors import annotate_order_balance
    from apps.purchases.workspace import prior_authors

    def can(name, method="GET"):
        return store_purchasing.visible(user, scope, "purchases:" + name, method)

    state = PurchaseOrder.Status
    try:
        orders = PurchaseScope(user, branch=branch).orders()
    except PermissionDenied:
        # A user with no purchasing scope can still have inventory or POS duties.
        return
    if not orders.filter(status__in=[state.PENDING, state.APPROVED, state.PARTIAL, state.RECEIVED]).exists():
        return
    if can("order_detail"):
        if can("order_approve", "POST"):
            pending = orders.filter(status=state.PENDING, warehouse__is_active=True, supplier__is_active=True,
                                    created_by__isnull=False).exclude(created_by=user)
            edited = set(prior_authors(user).values_list("record_id", flat=True)) if pending.exists() else set()
            for pk, number in pending.order_by("pk").values_list("pk", "number"):
                if str(pk) not in edited:
                    add("Approve purchase order", "purchases:order_detail", pk, number)
        if can("order_receive"):
            for pk, number in orders.filter(warehouse__is_active=True, status__in=[state.APPROVED, state.PARTIAL]).order_by(
                    "expected_date", "pk").values_list("pk", "number"):
                add("Receive goods", "purchases:order_receive", pk, number)
    if can("payment_create", "POST"):
        due = annotate_order_balance(orders.filter(status__in=[state.PARTIAL, state.RECEIVED]))
        for pk, number in due.filter(order_due__gt=0).order_by("pk").values_list("pk", "number"):
            add("Supplier balance outstanding", "purchases:payment_create", label=number, query=f"?order={pk}")


def inventory(user, scope, branch, add):
    from apps.accounts.tenant_access import tenant_warehouses
    from apps.inventory import adjustment_review, replenishment
    from apps.inventory.models import StockCount
    from apps.inventory.views import _visible_counts, _visible_transfers

    alerts = adjustment_review.alerts(user, scope)
    for key, queue, title in (("review_count", "review", "Review stock adjustments"),
                              ("decision_count", "unread", "Check adjustment decisions")):
        if alerts[key]:
            add(title, "inventory:adjust", query="?mode=history&queue=" + queue, count=alerts[key])
    if store_inventory.visible(user, scope, "inventory:count_detail", count_action="approve"):
        locations = tenant_warehouses(user, workspace_business=scope.business_id).filter(store=branch)
        pending = _visible_counts(locations).filter(status=StockCount.Status.PENDING)
        for pk in pending.exclude(submitted_by=user).exclude(counters=user).values_list("pk", flat=True):
            add("Review stock count", "inventory:count_detail", pk, f"#{pk}")
    if store_inventory.visible(user, scope, "inventory:transfer_detail"):
        grants = {}
        rows = _visible_transfers(user, scope).filter(
            Q(from_warehouse__store=branch) | Q(to_warehouse__store=branch),
            status__in=replenishment.ACTIVE, request_key__isnull=False)
        for row in rows:
            for action in replenishment.actions(row, scope, user):
                if action in ("reject", "report"):
                    continue
                if action not in grants:
                    grants[action] = store_inventory.visible(
                        user, scope, "inventory:transfer_detail", transfer_action=action)
                if grants[action]:
                    title = "Resolve transfer shortage" if action == "confirm" else action.title() + " transfer"
                    add(title, "inventory:transfer_detail", row.pk, row.number)


def sales(user, scope, branch, add):
    from apps.sales import kitchen, workspace_proofs as proofs, workspace_returns as returns
    from apps.sales.models import PaymentProof
    from .combined_authorization import resolve_combined_actions
    from .route_action_registry import action_for_route

    def allowed(page, contracts, route):
        return store_sales.synchronized(route) and resolve_combined_actions(
            actor=user, business_id=scope.business_id, branch_id=scope.branch_id, page_key=page,
            contracts=(*contracts, action_for_route(route, "POST"))).granted

    requests = returns.ReturnRequest.objects.filter(
        sale__in=returns.scoped_sales(scope), decided=None, result=None).exclude(requester=user)
    if requests.exists() and returns.ready() and returns.allowed(user, scope, "approve"):
        add("Review sales returns", "sales:return_start", query="?status=pending", count=requests.count())

    pending = PaymentProof.objects.filter(
        store=branch, payment__sale__store=branch, payment__sale__warehouse__store=branch,
        status=PaymentProof.Status.PENDING, uploaded_by__isnull=False, payment__sale__cashier__isnull=False,
    ).filter(Q(payment__sale__terminal=None) | Q(payment__sale__terminal__store=branch)).exclude(
        Q(uploaded_by=user) | Q(payment__sale__cashier=user))
    if (pending.exists() and store_sales.visible(user, scope, "sales:payment_proof_list", branch_wide=True)
            and store_sales.synchronized(proofs.DETAIL) and store_sales.synchronized(proofs.IMAGE)
            and any(allowed(proofs.PAGE, proofs.BASE, "sales:payment_proof_" + action)
                    for action in ("approve", "reject"))):
        for pk in pending.values_list("pk", flat=True):
            add("Verify payment proof", proofs.DETAIL, pk, f"#{pk}")

    tickets = kitchen.active(scope)
    if tickets.exists() and store_sales.synchronized("sales:kitchen"):
        view = (action_for_route("sales:kitchen", "GET"),)
        lines = kitchen.remaining()
        tickets = tickets.filter(sale_id__in=lines.values("sale_id"))
        unfinished = lines.filter(prepared_at=None).values("sale_id")
        for action, title, rows in (
            ("prepare", "Prepare orders", tickets.filter(sale_id__in=unfinished)),
            ("claim", "Hand over ready orders", tickets.exclude(sale_id__in=unfinished)),
        ):
            count = rows.count()
            if count and allowed("sales.kitchen", view, "sales:kitchen_" + action):
                add(title, "sales:kitchen", count=count)


def cash(user, scope, branch, add):
    from apps.sales import collection_reviews, collections, pickups
    from apps.sales.drawers import can_monitor
    from apps.sales.shifts import payable
    from apps.sales.models import CashierShift, ShiftPolicy

    refund = next(c for c in store_pos.POS_ACTIONS if c.action == "cash_refund")
    if (CashierShift.objects.filter(store=branch, cashier=user, terminal__store=branch, active=True).exists()
            and ShiftPolicy.objects.filter(business_id=scope.business_id, enabled=True).exists()
            and store_pos.synchronized() and store_pos.permitted(user, scope, (store_pos.OPEN, refund))):
        refunds = payable(scope).count()
        if refunds:
            add("Pay approved cash refunds", "sales:pos", count=refunds)

    business = branch.business_entity
    owner = can_monitor(user, business)
    for pickup in pickups.assignments(user, business, scope):
        if pickup.terminal.store_id == branch.pk:
            add("Collect cash", "sales:drawer_pickup", pickup.terminal_id, pickup.terminal.name)
    count = (collections.business_rows(business).filter(shift__store=branch, recipient=user, received=None).count()
             if owner else collections.notification(user, business, scope, owner))
    if count:
        add("Confirm cash received", "sales:cash_collections", count=count)
    cases = collection_reviews.cases(user, business, scope, owner).filter(shift__store=branch)
    count = collection_reviews.queues(cases)["approve" if owner else "investigate"].count()
    if count:
        add("Review cash discrepancies", "sales:collection_reviews", count=count)


def feed(request):
    user = request.user
    scope = current_workspace(user, request.session)
    if not scope or not scope.branch_id or user.is_superuser or request.GET.get("revision") != scope.revision:
        raise PermissionDenied
    branch = Store.objects.select_related("business_entity").get(
        pk=scope.branch_id, business_entity_id=scope.business_id, is_active=True)
    tasks = []

    def add(title, route, pk=None, label="", query="", count=1):
        tasks.append(dict(title=title, label=label, url=reverse(route, args=[pk] if pk else []) + query, count=count))

    from apps.catalog.secure_products import station_visible
    from apps.sales.weighing import overdue_filter, WeighedPackage
    if station_visible(user, scope):
        count = WeighedPackage.objects.filter(
            overdue_filter(), warehouse__store=branch, warehouse__is_default=True, warehouse__is_active=True,
            variant__business_key=scope.business_id, variant__product__business_entity_id=scope.business_id,
            sale_item=None, disposition="").count()
        if count:
            add("Reconcile overdue packages", "catalog:weighing", query="?mode=monitor&status=expired", count=count)

    for enabled, queue in ((store_purchasing.enabled, purchasing), (store_inventory.enabled, inventory),
                           (store_sales.enabled, sales), (store_pos.ready, cash)):
        if enabled():
            queue(user, scope, branch, add)
    return JsonResponse({"branch": branch.name, "tasks": tasks, "count": sum(t["count"] for t in tasks)})

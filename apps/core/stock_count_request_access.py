"""Shadow authorization for physical stock count operations.

This adapter never modifies inventory. Live enforcement must
repeat authorization within the transaction that locks and
updates the stock count.
"""

from django.db.models import F, Q

from apps.inventory.models import StockCount, StockCountItem
from apps.stores.workspace import current

from .combined_authorization import resolve_combined_actions
from .dynamic_action_registry import resolve_stock_count_actions
from .effective_permissions import GrantDecision
from .models import PageRoute
from .page_registry import page_for_route


ROUTE = "inventory:count_detail"
PAGE = "inventory.counts"


def _deny(reason):
    return GrantDecision(False, reason)


def resolve_stock_count_request_access(request):
    actor = getattr(request, "user", None)

    if not getattr(actor, "is_authenticated", False):
        return _deny("unauthenticated")

    if (
        not actor.is_active
        or actor.is_superuser
        or actor.is_staff
    ):
        return _deny("inactive_or_platform")

    if request.method != "POST":
        return _deny("unsupported_method")

    match = getattr(request, "resolver_match", None)

    if match is None or match.view_name != ROUTE:
        return _deny("unregistered_route")

    definition = page_for_route(ROUTE)

    if definition is None or definition.key != PAGE:
        return _deny("unregistered_page")

    if not PageRoute.objects.filter(
        route_name=ROUTE,
        slug="",
        page_id=PAGE,
        page__is_active=True,
        page__module_id=definition.module,
    ).exists():
        return _deny("unsynchronized_route")

    operations = request.POST.getlist("action")

    if (
        len(operations) != 1
        or operations[0] not in ("save", "apply", "cancel")
    ):
        return _deny("unresolved_operation")

    pk = match.kwargs.get("pk")

    if type(pk) is not int or not 0 < pk < 2**63:
        return _deny("invalid_record")

    branch = current(request)

    if branch is None or not branch.business_entity_id:
        return _deny("missing_workspace")

    count = StockCount.objects.filter(
        pk=pk,
        warehouse__is_active=True,
        warehouse__store_id=branch.pk,
        warehouse__store__is_active=True,
        warehouse__store__business_entity_id=(
            branch.business_entity_id
        ),
        warehouse__store__business_entity__is_active=True,
    ).first()

    if count is None:
        return _deny("unavailable_record")

    contracts = resolve_stock_count_actions(
        operations[0],
        is_open=count.status == StockCount.Status.OPEN,
    )

    if contracts is None:
        return _deny("closed_or_invalid_operation")

    invalid_items = StockCountItem.objects.filter(
        count_id=count.pk,
    ).filter(
        Q(variant__product__business_entity__isnull=True)
        | ~Q(
            variant__product__business_entity_id=(
                branch.business_entity_id
            )
        )
        | (
            Q(batch__isnull=False)
            & ~Q(batch__variant_id=F("variant_id"))
        )
    )

    if invalid_items.exists():
        return _deny("invalid_count_items")

    return resolve_combined_actions(
        actor=actor,
        business_id=branch.business_entity_id,
        branch_id=branch.pk,
        page_key=PAGE,
        contracts=contracts,
    )

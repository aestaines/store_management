"""Shadow authorization for dynamic catalog operations.

A granted decision is not permission to mutate a record later.
Live handlers must repeat authorization within the transaction
that locks and modifies the protected records.
"""

from apps.catalog.models import (
    Product,
    ProductVariant,
    UnitConversion,
)
from apps.stores.workspace import current

from .combined_authorization import resolve_combined_access
from .dynamic_action_registry import (
    resolve_toggle_action,
    resolve_bulk_product_action,
    resolve_conversion_delete_action,
)
from .effective_permissions import GrantDecision
from .models import PageRoute
from .page_registry import BY_KEY


TOGGLE_ROUTES = frozenset({
    "catalog:product_toggle",
    "catalog:variant_toggle",
})

DYNAMIC_ROUTES = TOGGLE_ROUTES | frozenset({
    "catalog:product_bulk_status",
    "catalog:conversion_delete",
})


def _deny(reason):
    return GrantDecision(False, reason)


def _valid_pk(value):
    return (
        type(value) is int
        and 0 < value < 2**63
    )


def _bulk_ids(values):
    if not values or len(values) > 500:
        return None

    result = set()

    for value in values:
        if not (
            isinstance(value, str)
            and value.isascii()
            and value.isdecimal()
            and len(value) <= 19
        ):
            return None

        pk = int(value)

        if not _valid_pk(pk):
            return None

        result.add(pk)

    return result


def _operation(request):
    values = request.POST.getlist("action")

    if len(values) != 1:
        return None

    return values[0]


def _resolve_contract(request, route, business_id):
    match = request.resolver_match

    if route == "catalog:product_bulk_status":
        contract = resolve_bulk_product_action(
            _operation(request),
        )

        if contract is None:
            return None

        ids = _bulk_ids(
            request.POST.getlist("product_ids"),
        )

        if ids is None:
            return None

        found = set(
            Product.objects.filter(
                business_entity_id=business_id,
                pk__in=ids,
            ).values_list("pk", flat=True)
        )

        if found != ids:
            return None

        return contract

    pk = match.kwargs.get("pk")

    if not _valid_pk(pk):
        return None

    if route == "catalog:product_toggle":
        record = Product.objects.filter(
            pk=pk,
            business_entity_id=business_id,
        ).first()

        if record is None:
            return None

        return resolve_toggle_action(
            route,
            is_active=record.is_active,
        )

    if route == "catalog:variant_toggle":
        record = ProductVariant.objects.filter(
            pk=pk,
            product__business_entity_id=business_id,
        ).first()

        if record is None or record.is_default:
            return None

        return resolve_toggle_action(
            route,
            is_active=record.is_active,
        )

    if route == "catalog:conversion_delete":
        record = UnitConversion.objects.filter(
            pk=pk,
            product__business_entity_id=business_id,
            product__isnull=False,
        ).first()

        if record is None:
            return None

        return resolve_conversion_delete_action(
            product_specific=True,
        )

    return None


def resolve_dynamic_request_access(request):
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

    if match is None:
        return _deny("unregistered_route")

    route = match.view_name

    if route not in DYNAMIC_ROUTES:
        return _deny("unresolved_dynamic_route")

    page = BY_KEY["catalog.products"]

    # Conversion deletion shares a route with global
    # conversions. Keep it unavailable until its exact
    # page and route ownership contract is reviewed.
    if route == "catalog:conversion_delete":
        return _deny("conversion_route_requires_review")

    if not PageRoute.objects.filter(
        route_name=route,
        slug="",
        page_id=page.key,
        page__is_active=True,
        page__module_id=page.module,
    ).exists():
        return _deny("unsynchronized_route")

    branch = current(request)

    if branch is None or not branch.business_entity_id:
        return _deny("missing_workspace")

    contract = _resolve_contract(
        request,
        route,
        branch.business_entity_id,
    )

    if contract is None:
        return _deny("unresolved_operation_or_record")

    return resolve_combined_access(
        actor=actor,
        business_id=branch.business_entity_id,
        branch_id=branch.pk,
        page_key=page.key,
        module_key=contract.module,
        resource_code=contract.resource,
        action_code=contract.action,
    )

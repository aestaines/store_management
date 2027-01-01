"""Opt-in workspace POS. No grants inferred from a legacy cashier role."""
import json
import re
from decimal import Decimal
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import JsonResponse
from django.utils.cache import add_never_cache_headers

from apps.stores.business_workspace_session import current_workspace
from apps.accounts.tenant_access import tenant_stores
from .action_registry import HELD_ACTIONS, POS, POS_ACTIONS, SALES, OBLIGATIONS, action_for
from .combined_authorization import resolve_combined_actions
from .models import PageRoute
from .operational_workspace import require_operational_workspace
from .page_registry import BY_KEY
from .runtime_authorization import authorized_runtime_transaction

PAGE = "pos.checkout"
OPEN, CHECKOUT, SELECT_CUSTOMER, DISCOUNT, WHOLESALE = POS_ACTIONS[:5]
CREDIT = action_for(POS, "terminal", "credit_sale")
CUSTOMERS = "customers:api_search"
CART = {"sales:api_checkout", "sales:api_preview", "sales:api_hold"}
HOLD_ROUTES = {"sales:hold_resume": "resume", "sales:hold_discard": "discard"}
ROUTES = frozenset(BY_KEY[PAGE].routes) | {"sales:api_shift", CUSTOMERS, "sales:receipt", *HOLD_ROUTES}
READ = {CUSTOMERS, "sales:hold_resume", "sales:pos", "sales:api_terminal_options", "sales:api_lookup", "sales:api_search", "sales:receipt"}
PAY = {"sales:api_payment_proof_upload", "sales:api_checkout"}
WRITE = PAY | {"sales:api_shift", "sales:hold_discard", "sales:api_hold", "sales:api_preview", "sales:api_terminal_acquire",
               "sales:api_terminal_heartbeat", "sales:api_terminal_release"}


def enabled():
    return settings.ERP_STORE_POS_ENABLED


def ready():
    return enabled() and settings.ERP_BUSINESS_WORKSPACE_ENABLED and settings.ERP_STORE_SALES_READ_ENABLED


def synchronized():
    names = PageRoute.objects.filter(page_id=PAGE, page__module_id=POS, page__is_active=True,
                                     slug="").values_list("route_name", flat=True)
    return set(names) == set(BY_KEY[PAGE].routes)


def permitted(actor, workspace, contracts):
    return resolve_combined_actions(actor=actor, business_id=workspace.business_id,
                                    branch_id=workspace.branch_id, page_key=PAGE,
                                    contracts=contracts).granted


def visible(actor, workspace):
    return bool(ready() and workspace and workspace.branch_id
                and synchronized() and permitted(actor, workspace, (OPEN,)))


def credit_ready(scope):
    from . import store_obligations
    from .entitlements import module_status
    return bool(settings.ERP_POS_CREDIT_ENABLED and store_obligations.enabled()
                and store_obligations.synchronized("obligations.receivables")
                and module_status(business_id=scope.business_id, branch_id=scope.branch_id,
                                  key=OBLIGATIONS).ready
                and module_status(business_id=scope.business_id, branch_id=scope.branch_id,
                                  key="aes.retail.customers").ready)


def credit_requested(request):
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeError):
        return False
    return isinstance(data, dict) and "credit_due_on" in data


def held_permissions(actor, scope):
    """The POS module depends on Sales. Both pages must authorize the operator."""
    from .store_sales import synchronized as sales_synced
    if not ready() or not all(sales_synced(name) for name in BY_KEY["sales.held"].routes):
        return set()
    base = action_for(SALES, "held", "view")
    result = set()
    for action in HELD_ACTIONS:
        if resolve_combined_actions(actor=actor, business_id=scope.business_id,
                                    branch_id=scope.branch_id, page_key="sales.held",
                                    contracts=(base, action)).granted:
            result.add(action.action)
    return result


def options(actor, scope):
    from .entitlements import module_status
    allowed = {c.action for c in (SELECT_CUSTOMER, DISCOUNT, WHOLESALE)
               if permitted(actor, scope, (OPEN, c))}
    if "select_customer" in allowed and not module_status(
            business_id=scope.business_id, key="aes.retail.customers").ready:
        allowed.remove("select_customer")
    return allowed


def held_filter(allowed, business_id):
    match = Q(customer__isnull=True)
    if "select_customer" in allowed:
        match |= Q(customer__business_entity_id=business_id, customer__is_active=True)
    if "discount" not in allowed:
        match &= Q(discount_value=0)
    return match & Q(price_type__in=["retail", "wholesale"] if "wholesale" in allowed else ["retail"])


def valid_cart_options(request):
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeError):
        return False
    if not isinstance(data, dict) or data.get("price_type", "retail") not in ("retail", "wholesale"):
        return False
    if data.get("price_type") == "wholesale" and "wholesale" not in request.pos_options:
        raise PermissionDenied
    if data.get("customer_id") not in (None, "") and "select_customer" not in request.pos_options:
        raise PermissionDenied
    raw = str(data.get("discount_value", 0))
    if not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,2})?", raw):
        return False
    value = Decimal(raw)
    if value and "discount" not in request.pos_options:
        raise PermissionDenied
    kind = data.get("discount_type", "")
    return (kind == "amount" or (kind == "percent" and value <= 100) or (not value and kind == ""))


def search_customers(request, scope):
    from apps.customers.models import Customer
    if "select_customer" not in request.pos_options:
        raise PermissionDenied
    query = request.GET.get("q", "").strip()
    if not 2 <= len(query) <= 80:
        return JsonResponse({"results": []})
    rows = list(Customer.objects.filter(
        Q(name__icontains=query) | Q(phone__icontains=query),
        business_entity_id=scope.business_id, is_active=True,
    ).only("name", "phone", "discount_percent").order_by("name", "pk")[:10])
    # Never expose debt or credit hints to staff without the credit-sale grant.
    terms = None
    if (settings.ERP_CUSTOMER_CREDIT_POLICY_ENABLED and credit_ready(scope)
            and permitted(request.user, scope, (OPEN, CHECKOUT, SELECT_CUSTOMER, CREDIT))):
        from apps.customers.credit import search_terms
        terms = search_terms(rows, request.pos_store)
    return JsonResponse({"results": [
        {"id": row.pk, "name": row.name, "phone": "••••" + row.phone[-4:] if len(row.phone) > 4 else "",
         "discount": str(row.discount_percent),
         **({"credit_max_due": terms.get(row.pk)} if terms is not None else {})} for row in rows
    ]})


def guard(route, legacy):
    """Run the original checkout/lease services only after a fresh scoped decision."""
    @wraps(legacy)
    @login_required
    def dispatch(request, *args, **kwargs):
        if not enabled():
            return legacy(request, *args, **kwargs)
        if (not ready() or not request.resolver_match or request.resolver_match.view_name != route
                or not ((route in READ and request.method == "GET")
                        or (route in WRITE and request.method == "POST"))):
            raise PermissionDenied
        if set(request.GET) & {"business", "business_id", "branch", "branch_id", "store", "store_id",
                              "warehouse", "warehouse_id"} or ("hold" in request.GET and route != "sales:pos"):
            raise PermissionDenied
        scope = current_workspace(request.user, request.session)
        if not scope or not scope.branch_id:
            raise PermissionDenied
        revision = (request.POST.get("workspace_revision") if route == "sales:hold_discard"
                    else request.headers.get("X-POS-Workspace"))
        if (route in WRITE or route == CUSTOMERS) and revision != scope.revision:
            raise PermissionDenied("Reopen the POS terminal in the current workspace.")
        if route in PAY | {"sales:api_hold", "sales:api_shift"} and (
                not request.session.get("pos_terminal_token")
                or request.headers.get("X-POS-Terminal") != str(request.session.get("pos_terminal_id"))
                or request.headers.get("X-POS-Lease") != request.session.get("pos_terminal_token")):
            raise PermissionDenied("Acquire the terminal before charging a sale.")
        contracts = (OPEN, CHECKOUT) if route in PAY or route == "sales:receipt" else (OPEN,)
        credit = route == "sales:api_checkout" and credit_requested(request)
        if credit:
            if not settings.ERP_POS_CREDIT_ENABLED:
                raise PermissionDenied("POS customer credit is unavailable.")
            contracts = (OPEN, CHECKOUT, SELECT_CUSTOMER, CREDIT)
        with authorized_runtime_transaction(actor=request.user, business_id=scope.business_id,
                                            branch_id=scope.branch_id, page_key=PAGE, contracts=contracts,
                                            additional_modules=(OBLIGATIONS,) if credit else ()):
            if credit and not credit_ready(scope):
                raise PermissionDenied("Receivables are unavailable in this branch.")
            request.pos_credit_authorized = credit
            # Use only the validated session branch, including non-primary assignments.
            store = tenant_stores(request.user, workspace_business=scope.business_id).filter(
                pk=scope.branch_id, business_entity_id=scope.business_id,
            ).first()
            if (not store or store.pk != scope.branch_id or store.business_entity_id != scope.business_id
                    or not synchronized() or require_operational_workspace(request, revision=scope.revision) != scope
                    or store.warehouses.filter(is_active=True, is_default=True).count() != 1):
                raise PermissionDenied
            if route in {"sales:api_hold", "sales:api_payment_proof_upload"}:
                from apps.sales.shifts import checkout_shift
                from apps.sales.services import SaleError
                try:
                    checkout_shift(store, request.session.get("pos_terminal_id"), request.user, request)
                except SaleError as exc:
                    return JsonResponse({"error": str(exc)}, status=409)
            request.shift_workspace = scope
            request.pos_store = store
            request.pos_revision = scope.revision
            request.pos_checkout = route == "sales:pos" and permitted(request.user, scope, (OPEN, CHECKOUT))
            request.pos_can_credit = bool(request.pos_checkout and credit_ready(scope)
                                          and permitted(request.user, scope, (OPEN, CHECKOUT, SELECT_CUSTOMER, CREDIT)))
            request.operational_access = {"use_pos"}
            if route in HOLD_ROUTES and request.session.get("pos_terminal_id"):
                from apps.sales.pickups import paused
                if paused(request.session["pos_terminal_id"]):
                    raise PermissionDenied
            if route in (READ - {"sales:api_terminal_options"}) or route in CART or route in HOLD_ROUTES:
                request.pos_options = options(request.user, scope)
                if "discount" in request.pos_options:
                    request.operational_access.add("apply_discounts")
            if route in HOLD_ROUTES or route in {"sales:pos", "sales:api_hold", "sales:api_checkout"}:
                rights = held_permissions(request.user, scope)
                request.pos_can_discard = "discard" in rights
                request.pos_view_holds = bool(rights)
                if not rights and route == "sales:pos":
                    from .store_sales import visible as sales_visible
                    request.pos_view_holds = sales_visible(request.user, scope, "sales:hold_list")
                if "resume" in rights:
                    request.operational_access.add("resume_sale")
                if "hold" in rights:
                    request.operational_access.add("hold_sale")
                if route == "sales:api_hold" and "hold" not in rights:
                    raise PermissionDenied
                if route == "sales:pos" and "hold" in request.GET and "resume" not in rights:
                    raise PermissionDenied
            if route in CART and not valid_cart_options(request):
                response = JsonResponse({"error": "Invalid pricing or discount. Check the cart."}, status=400)
            elif route == CUSTOMERS:
                response = search_customers(request, scope)
            elif route in HOLD_ROUTES:
                if HOLD_ROUTES[route] not in rights:
                    raise PermissionDenied
                from apps.sales.views import workspace_held_action
                response = workspace_held_action(request, store, kwargs["pk"], HOLD_ROUTES[route])
            else:
                response = legacy(request, *args, **kwargs)
            add_never_cache_headers(response)
            return response
    return dispatch

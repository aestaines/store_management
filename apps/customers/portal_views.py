"""Separate buyer workspace and owner-only connection review."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q, F
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.stores.business_workspace_session import current_workspace
from . import portal_policy as policy, portal_services as services
from .models import Customer, CustomerConnectionSettings, CustomerRelationship


class ApplyForm(forms.Form):
    code = forms.UUIDField(label="Business connection code")
    name = forms.CharField(max_length=150, label="Name or business name")


def _fields(request, allowed):
    if request.GET or request.FILES or set(request.POST) - (set(allowed) | {"csrfmiddlewaretoken"}):
        raise PermissionDenied
    if any(len(v) != 1 for _, v in request.POST.lists()):
        raise PermissionDenied


def _buyer(request):
    if not policy.buyer_allowed(request.user):
        raise PermissionDenied


def _owner_rows(scope):
    return CustomerRelationship.objects.filter(business_id=scope.business_id).filter(
        Q(customer__isnull=True) | Q(customer__business_entity_id=F("business_id")))


def _scope(request):
    scope = current_workspace(request.user, request.session)
    if not policy.owner_allowed(request.user, scope):
        raise PermissionDenied
    if request.method == "POST" and request.POST.getlist("workspace_revision") != [scope.revision]:
        raise PermissionDenied("Reopen customer connections in the selected business.")
    return scope


@login_required
@never_cache
@require_GET
def home(request):
    _buyer(request)
    from . import discovery_policy, discovery_views
    if discovery_policy.enabled() and request.GET.get("connections") != "1":
        return discovery_views.discover(request)
    rows = CustomerRelationship.objects.filter(profile__user=request.user).select_related("business")
    active = set(services.approved_customers(request.user).values_list("pk", flat=True))
    discovery = discovery_policy.enabled()
    storefronts = {}
    if discovery:
        storefronts = {row.business_id: row for row in discovery_policy.visible_storefronts(
            discovery_policy.storefront_rows().filter(business_id__in=[row.business_id for row in rows]))}
    cards = []
    for row in rows:
        storefront = storefronts.get(row.business_id)
        card = (discovery_policy.storefront_card(storefront) if storefront else
                {"name": row.business.business_name or row.business.registered_name})
        if row.pk in active:
            status, tone = "Approved", "approved"
        elif row.status == CustomerRelationship.Status.APPROVED:
            status, tone = "Unavailable", "muted"
        elif row.status == CustomerRelationship.Status.PENDING:
            status, tone = "Pending approval", "pending"
        else:
            status, tone = row.get_status_display(), "muted"
        card.update(status=status, tone=tone, requested_name=row.requested_name)
        cards.append(card)
    return render(request, "customer_portal/home.html", {
        "cards": cards,
        "discovery": discovery,
        "portal_only": policy.portal_only(request.user),
        "default_name": request.user.display_name,
    })


@login_required
@never_cache
@require_POST
def apply(request):
    _buyer(request)
    _fields(request, {"code", "name"})
    form = ApplyForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter a valid business connection code and customer name.")
    else:
        try:
            row = services.apply(request.user, **form.cleaned_data)
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
        else:
            messages.success(request, "Connection status: " + row.get_status_display())
    from . import discovery_policy
    if discovery_policy.enabled():
        return redirect(reverse("customer_portal:home") + "?connections=1")
    return redirect("customer_portal:home")


@login_required
@never_cache
@require_GET
def manage(request):
    scope = _scope(request)
    settings = CustomerConnectionSettings.objects.filter(business_id=scope.business_id).first()
    rows = _owner_rows(scope).select_related("profile__user", "customer")
    status = request.GET.get("status", "")
    if status in CustomerRelationship.Status.values:
        rows = rows.filter(status=status)
    from . import discovery_policy, credit
    return render(request, "customer_portal/manage.html", {
        "can_manage_credit": credit.owner_allowed(request.user, scope),
        "can_manage_storefront": discovery_policy.owner_allowed(request.user, scope),
        "connection_settings": settings,
        "rows": Paginator(rows, 25).get_page(request.GET.get("page")),
        "status": status, "statuses": CustomerRelationship.Status.choices,
        "revision": scope.revision,
    })


@login_required
@never_cache
@require_POST
def settings_update(request):
    scope = _scope(request)
    _fields(request, {"workspace_revision", "operation"})
    try:
        services.settings_change(request.user, scope, operation=request.POST.get("operation"))
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    else:
        messages.success(request, "Business connection settings updated.")
    return redirect("customer_portal:manage")


@login_required
@never_cache
@require_GET
def detail(request, pk):
    scope = _scope(request)
    row = get_object_or_404(_owner_rows(scope).select_related("profile__user", "customer"), pk=pk)
    query = request.GET.get("q", "").strip()[:100]
    from apps.core.crud import apply_search
    customers = apply_search(Customer.objects.filter(
        business_entity_id=scope.business_id, is_active=True, portal_relationship__isnull=True),
        query, ["name", "phone", "email"]).order_by("name", "pk")[:50]
    return render(request, "customer_portal/review.html", {
        "row": row, "customers": customers, "q": query, "revision": scope.revision,
    })


@login_required
@never_cache
@require_POST
def decide(request, pk):
    scope = _scope(request)
    _fields(request, {"workspace_revision", "decision", "customer"})
    get_object_or_404(_owner_rows(scope), pk=pk)
    decision = request.POST.get("decision")
    customer = request.POST.get("customer", "")
    if decision == "link":
        if not customer.isascii() or not customer.isdecimal() or len(customer) > 18 or not int(customer):
            messages.error(request, "Select a customer record.")
            return redirect("customer_portal:detail", pk=pk)
        customer = int(customer)
    elif customer:
        raise PermissionDenied
    try:
        services.review(request.user, scope, relationship_id=pk, decision=decision, customer_id=customer or None)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    else:
        messages.success(request, "Customer relationship updated.")
    return redirect("customer_portal:detail", pk=pk)

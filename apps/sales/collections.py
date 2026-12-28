"""Physical cash custody after shift close, independent of the terminal lease."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import F, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.accounts.models import User
from apps.audit_logs import services as audit
from apps.core import store_pos
from apps.core.action_registry import action_for
from apps.core.models import ResourceCapability
from apps.core.runtime_module_security import coordinated_runtime_transaction
from apps.stores.business_workspace_session import current_workspace
from apps.stores.models import BusinessEntity
from .drawers import can_monitor
from .models import CashCollection

RECEIVE = action_for(store_pos.POS, "terminal", "receive_cash")


def authorized(user, scope):
    return (scope.branch_id and store_pos.synchronized()
            and store_pos.permitted(user, scope, (RECEIVE,)))


def recipients(scope, store, shift, actor, selected=None):
    """Re-evaluated under the POS transaction at finalization, including overrides."""
    owner = store.business_entity.primary_owner_id
    if not (owner == actor.pk == shift.cashier_id):
        exclude = [shift.cashier_id, actor.pk]
    else:
        exclude = []
    return candidates(scope, store, exclude, selected)


def candidates(scope, store, exclude, selected=None):
    owner = store.business_entity.primary_owner_id
    users = User.objects.filter(is_active=True, is_staff=False, is_superuser=False).exclude(pk__in=exclude)
    if selected is not None:
        if not isinstance(selected, str) or not selected.isascii() or not selected.isdigit() or len(selected) > 18:
            return []
        users = users.filter(pk=selected)
    # Narrow the list before resolving the full page and action policy per candidate.
    grants = ResourceCapability.objects.filter(resource__module_id=store_pos.POS, resource__code="terminal",
                                                action__code="receive_cash", is_active=True)
    assigned = Q(store_assignments__store=store, store_assignments__is_active=True)
    candidate = (
        Q(staff_memberships__business_entity_id=scope.business_id,
          staff_memberships__personnelpositionassignment__ended_at__isnull=True,
          staff_memberships__personnelpositionassignment__position__capability_grants__capability__in=grants)
        | Q(staff_memberships__business_entity_id=scope.business_id,
            staff_memberships__capability_overrides__capability__in=grants)
        | Q(business_memberships__business_entity_id=scope.business_id,
            business_memberships__capability_grants__capability__in=grants)
    )
    users = users.filter(Q(pk=owner) | (assigned & candidate))
    return [user for user in users.distinct().order_by("username")
            if user.pk == owner or authorized(user, scope)]


def assign(request, shift, recipient, amount):
    personal = recipient.pk == request.user.pk
    if personal and not (shift.store.business_entity.primary_owner_id == shift.cashier_id
                         == shift.closed_by_id == recipient.pk and shift.closed_at):
        raise PermissionDenied
    row = CashCollection.objects.create(
        business_id=shift.store.business_entity_id, shift=shift, recipient=recipient, expected=amount,
        received=amount if personal else None, acknowledged_at=shift.closed_at if personal else None,
        note="Owner took personal custody at shift close." if personal else "")
    audit.record(audit.Action.OTHER, "pos_collections", request=request, instance=row,
                 message="Owner took custody at close" if personal else "Cash assigned for collection",
                 new={"shift": shift.pk, "recipient": recipient.pk, "expected": str(amount)})


def business_rows(business):
    return CashCollection.objects.filter(
        business=business, shift__store__business_entity=business,
        shift__terminal__store_id=F("shift__store_id")).filter(
            Q(pickup=None, shift__closed_at__isnull=False) |
            Q(pickup__source_id=F("shift_id"), pickup__terminal_id=F("shift__terminal_id"),
              pickup__collector_id=F("recipient_id"), pickup__completed_at__isnull=False))


def visible(user, business, scope, owner):
    rows = business_rows(business)
    if owner:
        return rows
    return rows.filter(recipient=user, shift__store_id=scope.branch_id)


def notification(user, business, scope, owner):
    if not store_pos.ready():
        return None
    assigned = visible(user, business, scope, owner).filter(recipient=user)
    if not owner and (not assigned.exists() or not authorized(user, scope)):
        return None
    return assigned.filter(received__isnull=True).count()


class CountForm(forms.Form):
    collection = forms.IntegerField(min_value=1, max_value=2**63 - 1)
    received = forms.DecimalField(min_value=0, max_digits=14, decimal_places=2)
    note = forms.CharField(required=False, max_length=500)
    confirm = forms.ChoiceField(choices=[("yes", "Confirmed")])


def acknowledge(request, scope):
    form = CountForm(request.POST)
    allowed = set(form.fields) | {"csrfmiddlewaretoken", "revision"}
    if (request.GET or request.FILES or set(request.POST) - allowed
            or any(len(v) != 1 for _, v in request.POST.lists())
            or request.POST.get("revision") != scope.revision):
        raise PermissionDenied
    if not form.is_valid():
        return HttpResponse("Enter a non-negative cash count with up to two decimals and confirm receipt.", status=400)
    data = form.cleaned_data
    with coordinated_runtime_transaction(scope.business_id, (store_pos.POS,)) as business:
        if current_workspace(request.user, request.session) != scope:
            raise PermissionDenied
        owner = can_monitor(request.user, business)
        if not owner and not authorized(request.user, scope):
            raise PermissionDenied
        rows = visible(request.user, business, scope, owner).filter(recipient=request.user)
        row = get_object_or_404(rows.select_for_update(), pk=data["collection"])
        if request.user.pk == row.shift.cashier_id or (row.close_slot and request.user.pk == row.shift.closed_by_id):
            raise PermissionDenied
        if row.received is not None:
            return HttpResponse("This collection has already been acknowledged.", status=409)
        row.received, row.note = data["received"], data["note"]
        if row.difference and not row.note:
            return HttpResponse("Explain the difference between the assigned and received cash.", status=400)
        row.acknowledged_at = timezone.now()
        row.save(update_fields=["received", "note", "acknowledged_at"])
        audit.record(audit.Action.OTHER, "pos_collections", request=request, instance=row,
                     message="Cash counted by recipient", new={"shift": row.shift_id,
                     "received": str(row.received), "difference": str(row.difference)})
    if row.difference:
        messages.warning(request, "Count saved. The difference is listed under Discrepancies.")
    else:
        messages.success(request, "Collection acknowledged. The amounts match.")
    return redirect("sales:cash_collections")


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def inbox(request):
    scope = current_workspace(request.user, request.session)
    if not scope or not store_pos.ready():
        raise PermissionDenied
    if request.method == "POST":
        return acknowledge(request, scope)
    business = get_object_or_404(BusinessEntity, pk=scope.business_id, is_active=True)
    owner = can_monitor(request.user, business)
    if not owner and not authorized(request.user, scope):
        raise PermissionDenied
    rows = visible(request.user, business, scope, owner)
    filters = {"pending": Q(received__isnull=True), "matched": Q(received=F("expected")),
               "difference": Q(received__isnull=False) & ~Q(received=F("expected"))}
    tab = request.GET.get("status", "pending")
    if tab not in filters or set(request.GET) - {"status", "page"}:
        raise PermissionDenied
    counts = {key: rows.filter(condition).count() for key, condition in filters.items()}
    listing = rows.filter(filters[tab]).select_related(
        "shift__terminal", "shift__store", "shift__cashier", "recipient", "pickup").order_by("-pk")
    return render(request, "sales/collections.html", {
        "title": "Cash collections", "business": business, "owner": owner, "revision": scope.revision,
        "tab": tab, "counts": counts, "page": Paginator(listing, 20).get_page(request.GET.get("page")),
    })

"""Investigate differences without rewriting shift counts, receipts or Z-readings."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Exists, F, OuterRef, Prefetch, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.audit_logs import services as audit
from apps.core import store_pos
from apps.core.action_registry import action_for
from apps.stores.models import BusinessEntity
from . import collections
from .models import CollectionReview


CLOSE = action_for(store_pos.POS, "terminal", "shift_close")


def cases(user, business, scope, owner):
    rows = collections.business_rows(business).filter(
        received__isnull=False, acknowledged_at__isnull=False).exclude(received=F("expected"))
    if owner:
        return rows
    if not scope.branch_id or not store_pos.synchronized():
        return rows.none()
    rows = rows.filter(shift__store_id=scope.branch_id)
    allowed = Q(pk__in=[])
    if rows.filter(recipient=user).exists() and collections.authorized(user, scope):
        allowed |= Q(recipient=user)
    # When the owner received the cash, the original cashier supplies the independent account.
    cashier = Q(shift__cashier=user, recipient_id=business.primary_owner_id)
    if rows.filter(cashier).exists() and store_pos.permitted(user, scope, (store_pos.OPEN, CLOSE)):
        allowed |= cashier
    return rows.filter(allowed)


def queues(rows):
    history = CollectionReview.objects.filter(collection_id=OuterRef("pk"))
    resolved = Exists(history.filter(approved=True))
    submitted = Exists(history.filter(approved__isnull=True))
    return {
        "investigate": rows.filter(~resolved, ~submitted),
        "approve": rows.filter(~resolved, submitted),
        "resolved": rows.filter(resolved),
    }


def alert(user, business, scope, owner):
    if not store_pos.ready():
        return None
    rows = cases(user, business, scope, owner)
    if not owner and not rows.exists():
        return None
    queue = queues(rows)
    return queue["approve" if owner else "investigate"].count()


class ReviewForm(forms.Form):
    collection = forms.IntegerField(min_value=1, max_value=2**63 - 1)
    latest = forms.IntegerField(min_value=0, max_value=2**63 - 1)
    action = forms.ChoiceField(choices=[("submit", "Submit"), ("approve", "Approve"), ("return", "Return")])
    recount = forms.DecimalField(min_value=0, max_digits=14, decimal_places=2, required=False)
    note = forms.CharField(max_length=1000)
    confirm = forms.ChoiceField(choices=[("yes", "Confirmed")])


def record(request, scope):
    form = ReviewForm(request.POST)
    if (request.GET or request.FILES or set(request.POST) - set(form.fields) - {"revision", "csrfmiddlewaretoken"}
            or any(len(values) != 1 for _, values in request.POST.lists())
            or request.POST.get("revision") != scope.revision):
        raise PermissionDenied
    if not form.is_valid():
        return HttpResponse("Check the count, add a note and confirm the action.", status=400)
    data = form.cleaned_data
    action = data["action"]
    submitting = action == "submit"
    if submitting != (data["recount"] is not None):
        return HttpResponse("Only an investigation submission requires a recount.", status=400)
    with collections.coordinated_runtime_transaction(scope.business_id, (store_pos.POS,)) as business:
        if collections.current_workspace(request.user, request.session) != scope:
            raise PermissionDenied
        owner = collections.can_monitor(request.user, business)
        if owner == submitting or (submitting and business.primary_owner_id == request.user.pk):
            raise PermissionDenied
        rows = cases(request.user, business, scope, owner)
        row = get_object_or_404(rows.select_for_update(), pk=data["collection"])
        latest = row.reviews.select_for_update().order_by("-pk").first()
        if (data["latest"] != (latest.pk if latest else 0)
                or (latest and latest.approved is True)
                or submitting != (latest is None or latest.approved is False)):
            return HttpResponse("This case changed. Refresh the queue before continuing.", status=409)
        if submitting:
            latest = row.reviews.create(investigator=request.user, recount=data["recount"], findings=data["note"])
        else:
            if latest.investigator_id == request.user.pk:
                raise PermissionDenied
            latest.approved = action == "approve"
            latest.reason = data["note"]
            latest.reviewer = request.user
            latest.decided_at = timezone.now()
            latest.save(update_fields=["approved", "reason", "reviewer", "decided_at"])
        audit.record(audit.Action.OTHER, "pos_collections", request=request, instance=latest,
                     message=f"Collection investigation: {action}",
                     new={"collection": row.pk, "shift": row.shift_id, "recount": str(latest.recount),
                          "action": action, "outcome": latest.outcome.value})
    messages.success(request, {"submit": "Investigation submitted for approval.",
                               "return": "Returned for another count.",
                               "approve": "Resolution approved. Original counts preserved."}[action])
    tab = {"submit": "approve", "return": "investigate", "approve": "resolved"}[action]
    return redirect(reverse("sales:collection_reviews") + "?status=" + tab)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def review(request):
    scope = collections.current_workspace(request.user, request.session)
    if not scope or not store_pos.ready():
        raise PermissionDenied
    if request.method == "POST":
        return record(request, scope)
    business = get_object_or_404(BusinessEntity, pk=scope.business_id, is_active=True)
    owner = collections.can_monitor(request.user, business)
    rows = cases(request.user, business, scope, owner)
    if not owner and not rows.exists():
        raise PermissionDenied
    queue = queues(rows)
    tab = request.GET.get("status", "approve" if owner else "investigate")
    if (tab not in queue or set(request.GET) - {"status", "page", "collection"}
            or any(len(values) != 1 for _, values in request.GET.lists())):
        raise PermissionDenied
    if "collection" in request.GET:
        value = request.GET["collection"]
        if not value.isascii() or not value.isdigit() or len(value) > 18:
            raise PermissionDenied
        item = get_object_or_404(rows, pk=value)
        latest = item.reviews.order_by("-pk").first()
        if not latest or latest.approved is False:
            tab = "investigate"
        else:
            tab = "resolved" if latest.approved else "approve"
        listing = rows.filter(pk=item.pk)
    else:
        listing = queue[tab]
    history = CollectionReview.objects.select_related("investigator", "reviewer").order_by("-pk")
    listing = listing.select_related("shift__store", "shift__terminal", "shift__cashier", "recipient").prefetch_related(
        Prefetch("reviews", queryset=history, to_attr="history")).order_by("-pk")
    page = Paginator(listing, 10).get_page(request.GET.get("page"))
    return render(request, "sales/collection_reviews.html", {
        "title": "Collection discrepancies", "business": business, "owner": owner, "revision": scope.revision,
        "tab": tab, "counts": {key: group.count() for key, group in queue.items()}, "page": page,
    })

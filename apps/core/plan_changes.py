"""Owner-initiated upgrades. All changes require explicit platform review."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.audit_logs.services import Action, record
from apps.stores.models import BusinessEntity
from .billing import _workspace_owned, owned
from .entitlements import required_modules
from .models import BusinessSubscription, PlanChangeRequest, RegisteredModule, SubscriptionPlan
from .notices import notify_business
from .subscriptions import _catalog, _plan_snapshot, _snapshot, platform_only
from .utils import listing_pagination

SALT = "subscription.owner.offer.v1"


def offer(sub, target, catalog):
    now = timezone.now()
    if (not sub.is_active or not sub.plan.is_active or sub.starts_at > now
            or (sub.ends_at and sub.ends_at <= now) or target.pk == sub.plan_id
            or not target.is_active or not target.is_public or not target.price):
        return None
    old = _plan_snapshot(sub.plan)
    new = _plan_snapshot(target)
    keys = set(new["modules"])
    if not keys or any(k not in catalog or not required_modules(k, catalog) <= keys for k in keys):
        return None
    return {"business": sub.business_id, "subscription": sub.pk, "owner": sub.business.primary_owner_id,
            "state": _snapshot(sub), "old": old, "new": new}


def differences(data):
    old, new = set(data["old"]["modules"]), set(data["new"]["modules"])
    return new - old, old - new


def locked_subscription(business_id):
    business = get_object_or_404(BusinessEntity.objects.select_for_update(), pk=business_id, is_active=True)
    list(RegisteredModule.objects.select_for_update().order_by("pk").values_list("pk", flat=True))
    return get_object_or_404(BusinessSubscription.objects.select_for_update(), business=business)


def log(request, change):
    record(Action.CONFIG, "core", request=request, instance=change,
           new={"status": change.status, "business_id": change.subscription.business_id,
                "target": change.target_id}, message=change.reason or "Plan change " + change.status)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def compare(request, pk):
    if request.user.is_superuser or not request.user.is_active:
        raise PermissionDenied
    posting = request.method == "POST"
    sub = locked_subscription(pk) if posting else None
    business = get_object_or_404(_workspace_owned(request), pk=pk)
    sub = sub or get_object_or_404(BusinessSubscription, business=business)
    history = PlanChangeRequest.objects.filter(subscription=sub).select_related("target").order_by("-pk")
    pending = history.filter(status="pending").first()
    latest = history.values_list("pk", flat=True).first()
    if posting:
        if request.POST.get("operation") == "withdraw":
            if not pending or str(pending.pk) != request.POST.get("change"):
                raise PermissionDenied
            pending.status = "withdrawn"
            pending.save(update_fields=["status", "updated_at"])
            log(request, pending)
            messages.success(request, "Request withdrawn. Your current plan is unchanged.")
        else:
            try:
                signed = signing.loads(request.POST.get("offer", ""), salt=SALT, max_age=900)
            except signing.BadSignature:
                raise PermissionDenied
            if signed.pop("latest") != latest:
                raise PermissionDenied
            target = get_object_or_404(SubscriptionPlan.objects.select_for_update(), pk=signed["new"]["id"])
            if pending or signed != offer(sub, target, _catalog()) or differences(signed)[1]:
                raise PermissionDenied("The offer changed or a request is pending. Refresh your plans.")
            change = PlanChangeRequest.objects.create(subscription=sub, target=target,
                                                       owner=request.user, proposal=signed)
            log(request, change)
            messages.success(request, "Request sent for platform review. Your current plan is unchanged.")
        return redirect("core:compare_plans", pk)

    catalog = _catalog()
    options = []
    labels = {m.pk: m.definition.get("label", m.pk) for m in sub.plan.modules.all()}
    for target in SubscriptionPlan.objects.filter(is_active=True, is_public=True, price__gt=0).order_by(
            "display_order", "price", "code", "-version"):
        proposal = offer(sub, target, catalog)
        if proposal:
            added, removed = differences(proposal)
            options.append(dict(plan=target, added=sorted(catalog[k]["label"] for k in added),
                                removed=sorted(labels[k] for k in removed),
                                token=signing.dumps(dict(proposal, latest=latest), salt=SALT, compress=True) if not removed else ""))
    return render(request, "core/subscriptions/compare.html", {
        "business": business, "sub": sub, "options": options, "pending": pending, "history": history[:20],
    })


@platform_only
@require_GET
def queue(request):
    rows = PlanChangeRequest.objects.select_related("subscription__business", "target").order_by("-pk")
    history = request.GET.get("history") == "1"
    rows = rows.exclude(status="pending") if history else rows.filter(status="pending")
    return render(request, "core/subscriptions/changes.html", {
        **listing_pagination(request, rows), "history": history, "initialized": True,
    })


@platform_only
@require_POST
@transaction.atomic
def decide(request, pk):
    item = get_object_or_404(PlanChangeRequest, pk=pk)
    sub = locked_subscription(item.subscription.business_id)
    change = get_object_or_404(PlanChangeRequest.objects.select_for_update(), pk=pk, subscription=sub)
    reason = request.POST.get("reason", "").strip()
    decision = request.POST.get("decision")
    if change.status != "pending" or decision not in {"approve", "decline"} or not 1 <= len(reason) <= 500:
        raise PermissionDenied
    if decision == "approve":
        target = SubscriptionPlan.objects.select_for_update().get(pk=change.target_id)
        if (not owned(change.owner).filter(pk=sub.business_id).exists()
                or change.proposal != offer(sub, target, _catalog()) or differences(change.proposal)[1]):
            messages.error(request, "Terms, owner or availability changed. Decline and request a fresh submission.")
            return redirect("core:plan_changes")
        if sub.billingstatement_set.filter(status__in=["open", "review"]).exists():
            messages.error(request, "Resolve the outstanding statement before approval.")
            return redirect("core:plan_changes")
        before = _snapshot(sub)
        sub.plan = target
        sub.save(update_fields=["plan"])
        record(Action.CONFIG, "core", request=request, instance=sub, old=before,
               new={**_snapshot(sub), "business_id": sub.business_id, "request": change.pk}, message=reason)
        change.status = "approved"
    else:
        change.status = "declined"
    change.reason = reason
    change.save(update_fields=["status", "reason", "updated_at"])
    log(request, change)
    notify_business(sub.business, "subscription", "Plan request " + change.status,
                    f"{change.target.public_name} v{change.target.version} · {reason}")
    messages.success(request, "Plan request " + change.status + ".")
    return redirect("core:plan_changes")

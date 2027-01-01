"""Owner plan changes and end-of-term transitions."""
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


def at_term(data):
    """Any lost coverage or lower normalized annual cost waits until expiry."""
    from decimal import Decimal
    old, new = data["old"], data["new"]
    def annual(plan):
        return Decimal(plan["price"] or 0) * (12 if plan["cycle"] == "monthly" else 1)
    return bool(differences(data)[1]) or annual(new) < annual(old)


def cancellation(sub, latest):
    now = timezone.now()
    if not (sub.is_active and sub.plan.is_active and sub.ends_at and sub.starts_at <= now < sub.ends_at):
        return None
    plan = _plan_snapshot(sub.plan)
    return {"kind": "cancel", "business": sub.business_id, "owner": sub.business.primary_owner_id,
            "subscription": sub.pk, "state": _snapshot(sub), "old": plan, "new": plan, "latest": latest}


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
    pending = history.filter(status__in=["pending", "scheduled", "awaiting_payment"]).first()
    latest = history.values_list("pk", flat=True).first()
    cancel = cancellation(sub, latest)
    outstanding = sub.billingstatement_set.filter(status__in=["open", "review"]).exists()
    if posting:
        if request.POST.get("operation") == "cancel":
            try:
                signed = signing.loads(request.POST.get("terms", ""), salt=SALT + ".cancel", max_age=900)
            except signing.BadSignature:
                raise PermissionDenied
            if pending or not cancel or signed != cancel or request.POST.get("ack") != "on":
                raise PermissionDenied
            if outstanding:
                messages.error(request, "Resolve the outstanding statement before cancelling.")
                return redirect("core:compare_plans", pk)
            change = PlanChangeRequest.objects.create(subscription=sub, target=sub.plan, owner=request.user,
                                                       proposal=cancel, status="scheduled")
            log(request, change)
            notify_business(business, "subscription", "Cancellation scheduled",
                            "Access continues until the current term ends. You can undo this before expiry.")
            messages.success(request, "Cancellation scheduled for the end of this term.")
        elif request.POST.get("operation") == "withdraw":
            if not pending or pending.status == "awaiting_payment" or str(pending.pk) != request.POST.get("change"):
                raise PermissionDenied
            if pending.status == "scheduled" and (not sub.ends_at or timezone.now() >= sub.ends_at):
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
            if pending or signed != offer(sub, target, _catalog()) or (at_term(signed) and not sub.ends_at):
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
            deferred = at_term(proposal)
            options.append(dict(plan=target, deferred=deferred, added=sorted(catalog[k]["label"] for k in added),
                                removed=sorted(labels[k] for k in removed),
                                token=signing.dumps(dict(proposal, latest=latest), salt=SALT, compress=True) if not deferred or sub.ends_at else ""))
    return render(request, "core/subscriptions/compare.html", {
        "cancel_token": signing.dumps(cancel, salt=SALT + ".cancel", compress=True) if cancel else "",
        "outstanding": outstanding, "now": timezone.now(),
        "business": business, "sub": sub, "options": options, "pending": pending, "history": history[:20],
    })


@platform_only
@require_GET
def queue(request):
    rows = PlanChangeRequest.objects.select_related("subscription__business", "target").order_by("-pk")
    history = request.GET.get("history") == "1"
    scheduled = request.GET.get("scheduled") == "1" and not history
    rows = (rows.exclude(status__in=["pending", "scheduled", "awaiting_payment"]) if history
            else rows.filter(status__in=["scheduled"] if scheduled else ["pending", "awaiting_payment"]))
    pagination = listing_pagination(request, rows)
    for item in pagination["page_obj"]:
        item.deferred = at_term(item.proposal)
        old, new = item.proposal["old"], item.proposal["new"]
        item.can_quote = (not item.deferred and old["price"] and old["cycle"] == new["cycle"]
                          and item.subscription.ends_at and old["price"] != new["price"])
        item.expired = bool(item.subscription.ends_at and item.subscription.ends_at <= timezone.now())
        item.removed = sorted(differences(item.proposal)[1])
    return render(request, "core/subscriptions/changes.html", {
        **pagination, "scheduled": scheduled, "history": history, "initialized": True,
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
    if change.status == "scheduled" and decision == "release" and 1 <= len(reason) <= 500:
        if sub.ends_at and timezone.now() >= sub.ends_at and apply_due(pk, sub.business_id, check_only=True) == "blocked":
            change.status = "blocked"
            change.reason = reason
            change.save(update_fields=["status", "reason", "updated_at"])
            log(request, change)
            notify_business(sub.business, "subscription", "Scheduled change could not be applied", reason)
            messages.warning(request, "Closed the blocked request. Review the expired subscription separately.")
            return redirect("core:plan_changes")
        raise PermissionDenied
    if change.status != "pending" or decision not in {"approve", "decline"} or not 1 <= len(reason) <= 500:
        raise PermissionDenied
    if decision == "approve":
        target = SubscriptionPlan.objects.select_for_update().get(pk=change.target_id)
        if (not owned(change.owner).filter(pk=sub.business_id).exists()
                or change.proposal != offer(sub, target, _catalog()) or (at_term(change.proposal) and not sub.ends_at)):
            messages.error(request, "Terms, owner or availability changed. Decline and request a fresh submission.")
            return redirect("core:plan_changes")
        if sub.billingstatement_set.filter(status__in=["open", "review"]).exists():
            messages.error(request, "Resolve the outstanding statement before approval.")
            return redirect("core:plan_changes")
        if at_term(change.proposal):
            change.status = "scheduled"
        else:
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


@transaction.atomic
def apply_due(pk, business_id, *, check_only=False):
    """Recheck each scheduled request under the same locks as the editor."""
    sub = locked_subscription(business_id)
    change = PlanChangeRequest.objects.select_for_update().filter(
        pk=pk, subscription=sub, status="scheduled").first()
    if not change or not sub.ends_at or sub.ends_at > timezone.now():
        return "skipped"
    data = change.proposal
    before = _snapshot(sub)
    cancel = data.get("kind") == "cancel"
    target = SubscriptionPlan.objects.select_for_update().get(pk=change.target_id)
    if (before["plan"] != data["state"]["plan"] or before["end"] != data["state"]["end"]
            or before["start"] != data["state"]["start"] or data["business"] != business_id
            or change.owner_id != sub.business.primary_owner_id
            or not owned(change.owner).filter(pk=business_id).exists()
            or sub.billingstatement_set.filter(status__in=["open", "review"]).exists()):
        return "blocked"
    if cancel:
        if check_only:
            return "ready"
        sub.is_active = False
        sub.closure = "cancelled"
        sub.save(update_fields=["is_active", "closure"])
        change.status = "cancelled"
        message = "Cancellation completed at the end of the term."
    else:
        keys = set(data["new"]["modules"])
        catalog = _catalog()
        if (not sub.is_active or not sub.plan.is_active or not target.is_active
                or not at_term(data) or _plan_snapshot(target) != data["new"]
                or not keys or any(k not in catalog or not required_modules(k, catalog) <= keys for k in keys)):
            return "blocked"
        if check_only:
            return "ready"
        sub.plan = target
        sub.save(update_fields=["plan"])
        change.status = "applied"
        message = f"{target.public_name} v{target.version} selected for renewal. Payment is required for the new term."
    change.save(update_fields=["status", "updated_at"])
    record(Action.CONFIG, "core", username="subscription_scheduler", instance=sub, old=before,
           new={**_snapshot(sub), "business_id": business_id, "request": pk}, message=message)
    notify_business(sub.business, "subscription", "Subscription updated", message)
    return change.status

"""Optional prorated plan changes. A verified adjustment never extends a term."""
from decimal import Decimal, ROUND_HALF_UP

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from apps.audit_logs.services import Action, record
from .billing import IssueForm, next_end, owned
from .models import BillingStatement, PlanChangeRequest, SubscriptionPlan
from .notices import notify_business
from .plan_changes import at_term, locked_subscription, log, offer
from .subscriptions import _catalog, _review, _snapshot, platform_only


def validate_target(sub, change):
    target = SubscriptionPlan.objects.select_for_update().get(pk=change.target_id)
    if (not sub.ends_at or sub.closure or change.subscription_id != sub.pk
            or not owned(change.owner).filter(pk=sub.business_id).exists()
            or offer(sub, target, _catalog()) != change.proposal or at_term(change.proposal)):
        raise ValidationError("The requested upgrade is no longer available. Review the subscription.")
    return target


def calculate(sub, target, today):
    if (not sub.plan.price or not target.price or sub.plan.cycle != target.cycle
            or target.price <= sub.plan.price or not sub.ends_at):
        raise ValidationError("Proration needs a higher price, matching billing cycles and a fixed end date.")
    start = sub.starts_at
    renewal = sub.billingstatement_set.filter(
        status="paid", renewed_until=sub.ends_at, upgrade__isnull=True,
    ).order_by("-pk").first()
    if renewal:
        verified = renewal.payments.filter(verified_key__isnull=False).first()
        if not verified or not verified.reviewed_at or renewal.cycle != sub.plan.cycle:
            raise ValidationError("Check the payment record for this term.")
        start = max(renewal.previous_end, verified.reviewed_at)
    first = timezone.localdate(start)
    end = timezone.localdate(sub.ends_at)
    if (start < sub.starts_at or timezone.localdate(next_end(start, sub.plan.cycle)) != end
            or not first <= today < end):
        raise ValidationError("A current, single billing period could not be established. Review terms manually.")
    days = (end - first).days
    remaining = (end - today).days
    amount = ((target.price - sub.plan.price) * remaining / days).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP)
    if amount <= 0:
        raise ValidationError("The remaining difference rounds to zero.")
    return {"start": first.isoformat(), "end": end.isoformat(), "as_of": today.isoformat(),
            "remaining": remaining, "days": days, "old": str(sub.plan.price),
            "new": str(target.price), "amount": str(amount)}


@platform_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def issue(request, pk):
    item = get_object_or_404(PlanChangeRequest, pk=pk)
    sub = locked_subscription(item.subscription.business_id)
    change = get_object_or_404(PlanChangeRequest.objects.select_for_update(), pk=pk, subscription=sub)
    if change.status != "pending" or sub.billingstatement_set.filter(status__in=["open", "review"]).exists():
        messages.error(request, "A pending request with no outstanding statement is required.")
        return redirect("core:plan_changes")
    try:
        target = validate_target(sub, change)
        quote = calculate(sub, target, timezone.localdate())
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect("core:plan_changes")
    form = IssueForm(request.POST if request.method == "POST" else None)
    token = None
    if form.is_valid():
        due = form.cleaned_data["due"]
        if due >= timezone.localdate(sub.ends_at):
            form.add_error("due", "Choose a date before the current term ends.")
        else:
            proposal = {"request": pk, "offer": change.proposal, "calculation": quote,
                        "due": due.isoformat(), "instructions": form.cleaned_data["instructions"]}
            token = _review(request, form, proposal)
            if token is None:
                bill = BillingStatement.objects.create(
                    subscription=sub, plan=target, upgrade=change, calculation=quote,
                    amount=Decimal(quote["amount"]), cycle=target.cycle,
                    previous_end=sub.ends_at, **form.cleaned_data)
                change.status = "awaiting_payment"
                change.save(update_fields=["status", "updated_at"])
                log(request, change)
                record(Action.CONFIG, "core", request=request, instance=bill,
                       new={"business_id": sub.business_id, "request": pk, "quote": quote},
                       message="Prorated upgrade statement issued.")
                notify_business(sub.business, "subscription", "Upgrade statement ready",
                                f"Statement #{bill.pk} · ₱{bill.amount:,.2f}. Access changes after verification.")
                return redirect("core:statement", bill.pk)
    return render(request, "core/subscriptions/adjustment.html",
                  {"sub": sub, "target": target, "quote": quote, "form": form, "token": token})


def check_statement(bill, sub):
    change = PlanChangeRequest.objects.select_for_update().get(pk=bill.upgrade_id)
    target = validate_target(sub, change)
    if (change.status != "awaiting_payment" or target.pk != bill.plan_id
            or sub.ends_at != bill.previous_end or str(bill.amount) != bill.calculation.get("amount")):
        raise ValidationError("The upgrade statement has changed. Reconcile it before proceeding.")
    return change


def settle(bill, sub, change, user):
    before = _snapshot(sub)
    sub.plan_id = change.target_id
    sub.save(update_fields=["plan"])
    change.status = "approved"
    change.reason = f"Upgrade payment verified on statement #{bill.pk}."
    change.save(update_fields=["status", "reason", "updated_at"])
    record(Action.CONFIG, "core", user=user, instance=sub, old=before,
           new={**_snapshot(sub), "business_id": sub.business_id, "statement": bill.pk,
                "request": change.pk}, message=change.reason)

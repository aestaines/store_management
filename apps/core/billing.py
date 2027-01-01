"""Explicit PHP renewal statements. Uploaded proof never authorizes a renewal."""
import calendar
from datetime import timedelta
from io import BytesIO

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Case, Q, Sum, Value, When
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from apps.accounts.business_access import business_entities_for_user
from apps.audit_logs.services import Action, record
from .models import BillingStatement, BusinessSubscription, PaymentAttachment, PlanChangeRequest, RegisteredModule, SubscriptionPayment, SubscriptionPlan
from .notices import notify, notify_business
from .payment_files import admin_attachments, payment_image
from .subscriptions import _catalog, _plan_snapshot, _review, _snapshot, platform_only
from .transaction_security import lock_business_for_operation
from .utils import listing_pagination


def owned(user):
    return business_entities_for_user(user).filter(primary_owner=user)


def _workspace_owned(request):
    from apps.stores.business_workspace_session import selected_business_id
    businesses = owned(request.user)
    selected = selected_business_id(request)
    return businesses.filter(pk=selected) if selected is not None else businesses


def _scope(request):
    user = request.user
    if not user.is_active:
        raise PermissionDenied
    rows = BillingStatement.objects.all()
    if not user.is_superuser:
        rows = rows.filter(subscription__business__in=_workspace_owned(request))
    return rows


def next_end(start, cycle):
    """Preserve the local clock and clamp the day at month end."""
    local = timezone.localtime(start)
    year, month = divmod(local.year * 12 + local.month - 1 + {"annual": 12, "monthly": 1}[cycle], 12)
    if year > 9998:
        raise ValidationError("The next billing period exceeds the supported calendar.")
    return local.replace(year=year, month=month + 1,
                         day=min(local.day, calendar.monthrange(year, month + 1)[1]))


class IssueForm(forms.Form):
    due = forms.DateField(label="Payment due", initial=timezone.localdate,
                          widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "form-control"}))
    instructions = forms.CharField(max_length=1000, label="Payment instructions for the owner",
                                   widget=forms.Textarea(attrs={"rows": 3, "class": "form-control"}))

    def clean_due(self):
        due = self.cleaned_data["due"]
        if due < timezone.localdate():
            raise ValidationError("Choose today or a future date.")
        return due


class PaymentForm(forms.Form):
    method = forms.ChoiceField(choices=SubscriptionPayment._meta.get_field("method").choices,
                               widget=forms.Select(attrs={"class": "form-select"}))
    reference = forms.RegexField(r"^[A-Za-z0-9][A-Za-z0-9._/-]*\Z", max_length=80,
                                 label="Transaction or receipt reference",
                                 widget=forms.TextInput(attrs={"class": "form-control"}))
    amount = forms.DecimalField(max_digits=12, decimal_places=2, label="Amount paid (PHP)",
                                widget=forms.NumberInput(attrs={"class": "form-control"}))
    proof = forms.FileField(label="Payment proof (JPEG, PNG or WebP, up to 5 MB)",
                            widget=forms.FileInput(attrs={"class": "form-control", "accept": "image/jpeg,image/png,image/webp"}))

    def __init__(self, *args, admin, **kwargs):
        super().__init__(*args, **kwargs)
        if admin:
            del self.fields["proof"]
            self.fields["verified"] = forms.BooleanField(label="I verified receipt of the full amount.")
        else:
            self.fields["method"].choices = [(k, v) for k, v in self.fields["method"].choices if k != "cash"]

    def clean_proof(self):
        return payment_image(self.cleaned_data["proof"])


@login_required
@never_cache
@require_GET
def dashboard(request):
    admin = request.user.is_superuser
    if admin != (request.resolver_match.url_name == "subscription_billing"):
        raise PermissionDenied
    businesses = None if admin else _workspace_owned(request).select_related("businesssubscription__plan").prefetch_related(
        "businesssubscription__plan__modules", "businesssubscription__suspended_modules").order_by("registered_name")
    if not admin and not businesses.exists():
        raise PermissionDenied
    q = request.GET.get("q", "").strip()[:150]
    status = request.GET.get("status", "")
    rows = _scope(request).select_related("subscription__business", "plan")
    if q:
        rows = rows.filter(Q(subscription__business__registered_name__icontains=q) |
                           Q(subscription__business__code__icontains=q) | Q(plan__code__icontains=q))
    now = timezone.now()
    paid = rows.filter(status="paid")
    totals = {
        "collected": paid.aggregate(total=Sum("amount"))["total"] or 0,
        "month": paid.filter(payments__verified_key__isnull=False,
                             payments__reviewed_at__gte=timezone.localtime(now).replace(
                                 day=1, hour=0, minute=0, second=0, microsecond=0)).aggregate(total=Sum("amount"))["total"] or 0,
        "outstanding": rows.filter(status__in=["open", "review"]).aggregate(total=Sum("amount"))["total"] or 0,
    }
    statuses = dict(BillingStatement._meta.get_field("status").choices)
    if status in statuses:
        rows = rows.filter(status=status)
    if businesses is not None:
        # Scope owner progress to exactly the businesses shown on this page.
        businesses = list(businesses)
        pending = {c.subscription.business_id: c for c in
                   PlanChangeRequest.objects.filter(subscription__business_id__in=[b.pk for b in businesses],
                        status__in=["pending", "awaiting_payment", "scheduled"])
                   .select_related("subscription", "target", "adjustment").order_by("pk")}
        for business in businesses:
            business.pending_change = pending.get(business.pk)
            business.initial_statement = None
            sub = getattr(business, "businesssubscription", None)
            if sub and sub.initial_payment_pending:
                business.initial_statement = sub.billingstatement_set.filter(initial_payment=True, status__in=["open", "review"]).first()
    return render(request, "core/subscriptions/billing.html", {
        **listing_pagination(request, rows.order_by("-created_at", "-pk")),
        "admin": admin, "businesses": businesses, "now": now, "soon": now + timedelta(days=7),
        "today": timezone.localdate(), "statuses": statuses, "q": q, "status": status, **totals,
    })


@platform_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def issue(request, pk):
    lock_business_for_operation(pk)
    sub = get_object_or_404(BusinessSubscription.objects.select_for_update(), business_id=pk, business__is_active=True)
    existing = sub.billingstatement_set.filter(status__in=["open", "review"]).first()
    if existing:
        return redirect("core:statement", existing.pk)
    if sub.initial_payment_pending or sub.planchangerequest_set.filter(status__in=["pending", "scheduled", "awaiting_payment"]).exists() or sub.closure:
        messages.warning(request, "Resolve the plan change or reactivate the closed subscription before issuing a renewal.")
        return redirect("core:subscription_manage", pk)
    if not sub.plan.price or not sub.ends_at or sub.ends_at.year > 9997:
        messages.warning(request, "Select a priced revision and a finite end date before issuing a renewal.")
        return redirect("core:subscription_manage", pk)
    form = IssueForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        if request.POST.get("plan") != str(sub.plan_id) or request.POST.get("end") != sub.ends_at.isoformat():
            form.add_error(None, "Subscription changed. Check the terms again.")
        else:
            bill = BillingStatement.objects.create(subscription=sub, plan=sub.plan, amount=sub.plan.price,
                                                   cycle=sub.plan.cycle, previous_end=sub.ends_at, **form.cleaned_data)
            record(Action.CONFIG, "core", request=request, instance=bill, message="Renewal statement issued.",
                   new={"business_id": pk, "amount": str(bill.amount), "plan_id": sub.plan_id})
            return redirect("core:statement", bill.pk)
    return render(request, "core/subscriptions/issue.html", {"sub": sub, "form": form, "end": sub.ends_at.isoformat()})



@platform_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def initial_issue(request, pk):
    """Issue the first paid term without granting access before verification."""
    from apps.stores.models import BusinessEntity
    from .entitlements import required_modules

    lock_business_for_operation(pk)
    business = get_object_or_404(BusinessEntity.objects.select_for_update(), pk=pk, is_active=True)
    list(RegisteredModule.objects.select_for_update().order_by("pk").values_list("pk", flat=True))
    sub = BusinessSubscription.objects.select_for_update().filter(business=business).first()
    if sub and not sub.initial_payment_pending:
        messages.error(request, "This business already has a subscription. Use its existing plan or renewal workflow.")
        return redirect("core:subscription_manage", pk)
    if sub:
        existing = sub.billingstatement_set.filter(status__in=["open", "review"]).first()
        if existing:
            return redirect("core:statement", existing.pk)
    source = request.POST if request.method == "POST" else request.GET
    plan_pk = source.get("plan", str(sub.plan_id) if sub else "")
    if not plan_pk.isascii() or not plan_pk.isdigit() or len(plan_pk) > 18:
        messages.error(request, "Choose a priced plan before issuing the first statement.")
        return redirect("core:subscription_manage", pk)
    plan = get_object_or_404(SubscriptionPlan.objects.select_for_update(), pk=int(plan_pk), is_active=True, price__gt=0)
    if not business.primary_owner_id or business.primary_owner.is_superuser or not owned(business.primary_owner).filter(pk=pk).exists():
        messages.error(request, "Assign an active primary business owner before issuing a payment statement.")
        return redirect("core:subscription_manage", pk)
    snapshot = _plan_snapshot(plan)
    catalog = _catalog()
    keys = set(snapshot["modules"])
    if not keys or any(k not in catalog or not required_modules(k, catalog) <= keys for k in keys):
        messages.error(request, "The selected plan has unavailable modules or missing dependencies.")
        return redirect("core:subscription_manage", pk)
    form = IssueForm(request.POST if request.method == "POST" else None)
    token = None
    if form.is_valid():
        proposal = {"business": pk, "owner": business.primary_owner_id, "plan": snapshot,
                    "before": _snapshot(sub), "due": form.cleaned_data["due"].isoformat(),
                    "instructions": form.cleaned_data["instructions"]}
        token = _review(request, form, proposal)
        if token is None:
            if not sub:
                sub = BusinessSubscription(business=business, starts_at=timezone.now(), is_active=False,
                                           initial_payment_pending=True)
            sub.plan = plan
            sub.save()
            bill = BillingStatement.objects.create(subscription=sub, plan=plan, initial_payment=True,
                calculation={"initial_plan": snapshot, "owner": business.primary_owner_id},
                amount=plan.price, cycle=plan.cycle, previous_end=sub.starts_at, **form.cleaned_data)
            record(Action.CONFIG, "core", request=request, instance=bill,
                   new={"business_id": pk, "plan_id": plan.pk, "amount": str(bill.amount)},
                   message="Initial enrollment statement issued; access awaits payment.")
            notify_business(business, "subscription", "Initial payment statement ready",
                            f"Statement #{bill.pk} · ₱{bill.amount:,.2f}. Your first term begins after verification.")
            return redirect("core:statement", bill.pk)
    return render(request, "core/subscriptions/initial_issue.html",
                  {"business": business, "plan": plan, "form": form, "token": token})


def _check_initial(bill, sub):
    from .entitlements import required_modules
    plan = SubscriptionPlan.objects.select_for_update().get(pk=bill.plan_id)
    catalog = _catalog()
    snapshot = _plan_snapshot(plan)
    keys = set(snapshot["modules"])
    if (not sub.initial_payment_pending or sub.is_active or sub.closure or sub.ends_at is not None
            or sub.plan_id != plan.pk or sub.starts_at != bill.previous_end or not plan.is_active
            or bill.calculation.get("initial_plan") != snapshot or bill.calculation.get("owner") != sub.business.primary_owner_id
            or not sub.business.is_active or not sub.business.primary_owner_id
            or not owned(sub.business.primary_owner).filter(pk=sub.business_id).exists()
            or plan.price != bill.amount or plan.cycle != bill.cycle
            or not keys or any(k not in catalog or not required_modules(k, catalog) <= keys for k in keys)):
        raise ValidationError("Initial enrollment terms have changed. Reconcile this statement before proceeding.")

def _settle(bill, sub, payment, user):
    if bill.initial_payment:
        _check_initial(bill, sub)
    elif bill.upgrade_id:
        from .adjustments import check_statement, settle
        change = check_statement(bill, sub)
    elif sub.initial_payment_pending or sub.closure or sub.plan_id != bill.plan_id or sub.ends_at != bill.previous_end:
        raise ValidationError("Subscription changed. Reconcile this payment against the current terms.")
    now = timezone.now()
    payment.reviewed_by = user
    payment.reviewed_at = now
    payment.verified_key = payment.method + ":" + payment.reference.upper()
    try:
        with transaction.atomic():
            payment.save()
    except IntegrityError:
        if not SubscriptionPayment.objects.filter(verified_key=payment.verified_key).exists():
            raise
        original = SubscriptionPayment.objects.select_related("statement").get(verified_key=payment.verified_key)
        raise ValidationError(f"This payment reference was already verified on statement #{original.statement_id}. "
                              "Reconcile that payment before approving this statement.")
    if bill.initial_payment:
        before = _snapshot(sub)
        sub.starts_at = now
        sub.ends_at = next_end(now, bill.cycle)
        sub.initial_payment_pending = False
        sub.is_active = True
        sub.save(update_fields=["starts_at", "ends_at", "initial_payment_pending", "is_active"])
        bill.renewed_until = sub.ends_at
        record(Action.CONFIG, "core", user=user, instance=sub, old=before,
               new={**_snapshot(sub), "business_id": sub.business_id, "statement": bill.pk},
               message="Initial payment verified; subscription activated.")
    elif bill.upgrade_id:
        settle(bill, sub, change, user)
    else:
        sub.ends_at = next_end(max(now, sub.ends_at), bill.cycle)
        sub.save(update_fields=["ends_at"])
        bill.renewed_until = sub.ends_at
    bill.status = "paid"


@transaction.atomic
def _process(request, pk, sub_id, payment_data, attachments):
    business_id = get_object_or_404(
        BusinessSubscription.objects.only("business_id"),
        pk=sub_id,
    ).business_id

    lock_business_for_operation(business_id)

    sub = get_object_or_404(
        BusinessSubscription.objects.select_for_update(),
        pk=sub_id,
        business_id=business_id,
    )
    bill = get_object_or_404(_scope(request).select_for_update(), pk=pk, subscription=sub)
    admin = request.user.is_superuser
    operation = request.POST.get("operation")
    payment = None
    if operation == "submit" and bill.status == "open":
        if payment_data["amount"] != bill.amount:
            raise ValidationError("Only full payment of the statement amount is supported.")
        payment = SubscriptionPayment(statement=bill, submitted_by=request.user,
                                      method=payment_data["method"], reference=payment_data["reference"],
                                      proof=payment_data.get("proof"))
        if admin:
            _settle(bill, sub, payment, request.user)
        else:
            if bill.initial_payment:
                _check_initial(bill, sub)
            elif bill.upgrade_id:
                from .adjustments import check_statement
                check_statement(bill, sub)
            payment.save()
            bill.status = "review"
    elif admin and operation in ("approve", "reject") and bill.status == "review":
        payment = bill.payments.select_for_update().defer("proof").get(reviewed_at=None)
        if request.POST.get("payment") != str(payment.pk):
            raise ValidationError("Payment changed. Review the current submission.")
        if operation == "approve":
            if request.POST.get("verified") != "on":
                raise ValidationError("Verify receipt of the full payment first.")
            _settle(bill, sub, payment, request.user)
        else:
            reason = request.POST.get("reason", "").strip()
            if not 1 <= len(reason) <= 250:
                raise ValidationError("Provide a rejection reason of up to 250 characters.")
            payment.rejection, payment.reviewed_by, payment.reviewed_at = reason, request.user, timezone.now()
            payment.save(update_fields=["rejection", "reviewed_by", "reviewed_at"])
            bill.status = "open"
    elif admin and operation == "void" and bill.status == "open":
        if bill.upgrade_id:
            from .plan_changes import log
            change = bill.upgrade
            change.status = "void"
            change.reason = "Upgrade statement cancelled. Submit a new request if needed."
            change.save(update_fields=["status", "reason", "updated_at"])
            log(request, change)
        bill.status = "void"
    else:
        raise ValidationError("This action is unavailable. Check the current statement status.")
    if attachments and not (admin and payment and bill.status == "paid"):
        raise PermissionDenied
    for attachment in attachments:
        PaymentAttachment.objects.create(payment=payment, uploaded_by=request.user, **attachment)
    bill.save()
    record(Action.CONFIG, "core", request=request, instance=bill, message="Subscription billing update.",
           new={"business_id": sub.business_id, "attachments": len(attachments), "status": bill.status, "operation": operation,
                "payment_id": payment.pk if payment else None, "amount": str(bill.amount),
                "renewed_until": bill.renewed_until.isoformat() if bill.renewed_until else None})
    notify(request, bill)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def statement(request, pk):
    bill = get_object_or_404(_scope(request).select_related("subscription__business", "plan"), pk=pk)
    posting = request.method == "POST"
    submitting = posting and request.POST.get("operation") == "submit"
    form = PaymentForm(request.POST if submitting else None, request.FILES if submitting else None,
                       admin=request.user.is_superuser)
    if posting and (not submitting or form.is_valid()):
        try:
            attachments = []
            if request.user.is_superuser and request.POST.get("operation") in ("submit", "approve"):
                attachments = admin_attachments(request.FILES)
            _process(request, pk, bill.subscription_id, form.cleaned_data if submitting else {}, attachments)
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(request, "Statement updated.")
        return redirect("core:statement", pk)
    payments = bill.payments.defer("proof").annotate(
        has_proof=Case(When(proof__isnull=False, then=Value(True)), default=Value(False)),
    ).order_by("-pk")
    duplicate_payment = None
    if request.user.is_superuser:
        payments = payments.prefetch_related(Prefetch("attachments", queryset=PaymentAttachment.objects.defer("content")))
        pending = payments.filter(reviewed_at=None).first() if bill.status == "review" else None
        if pending:
            duplicate_payment = SubscriptionPayment.objects.filter(
                verified_key=pending.method + ":" + pending.reference.upper()
            ).select_related("statement__subscription__business").defer("proof").first()
    return render(request, "core/subscriptions/statement.html", {
        "bill": bill, "admin": request.user.is_superuser, "form": form, "payments": payments, "duplicate_payment": duplicate_payment,
    })


@platform_only
@require_GET
def payment_attachment(request, pk):
    attachment = get_object_or_404(PaymentAttachment, pk=pk)
    response = FileResponse(BytesIO(attachment.content), content_type=attachment.media_type,
                            as_attachment=True, filename=attachment.filename)
    response["X-Content-Type-Options"] = "nosniff"
    return response


@login_required
@never_cache
@require_GET
def proof(request, pk):
    payment = get_object_or_404(SubscriptionPayment, pk=pk, statement__in=_scope(request), proof__isnull=False)
    response = HttpResponse(payment.proof, content_type="image/jpeg")
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Disposition"] = 'inline; filename="payment.jpg"'
    return response

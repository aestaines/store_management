"""Platform-only administration of module plans. No live user grants."""
from datetime import timedelta
from decimal import Decimal
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.audit_logs.models import AuditLog
from apps.audit_logs.services import Action, record
from apps.stores.models import BusinessEntity
from .entitlements import deployment_catalog, required_modules
from .models import BillingStatement, BusinessSubscription, PlanChangeRequest, RegisteredModule, SubscriptionPlan
from .registry import synchronize
from .utils import listing_pagination


def platform_only(view):
    @login_required
    @never_cache
    @wraps(view)
    def checked(request, *args, **kwargs):
        if not request.user.is_active or not request.user.is_superuser:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return checked


def _review(request, form, proposal):
    """Confirm only the exact proposal reviewed by this operator in the last 15 minutes."""
    payload = [request.user.pk, request.path, proposal]
    signer = signing.TimestampSigner(salt="subscription-review")
    if "confirm" not in request.POST:
        return signer.sign_object(payload, compress=True)
    try:
        if signer.unsign_object(request.POST["confirm"], max_age=900) == payload:
            return None
    except signing.BadSignature:
        pass
    form.add_error(None, "The review expired or changed. Review the latest details again.")
    return ""


@platform_only
@require_POST
@transaction.atomic
def initialize(request):
    if RegisteredModule.objects.select_for_update().exists():
        messages.warning(request, "The registry already exists. No modules were changed.")
    else:
        changes = synchronize(dry_run=False)
        record(Action.CONFIG, "core", request=request, new={"modules": [key for _, key in changes]},
               message="Initialized the deployment registry.")
        messages.success(request, "Registry initialized. Create a plan to select modules.")
    return redirect("core:subscription_plans")


@platform_only
@require_GET
def index(request):
    now = timezone.now()
    rows = BusinessEntity.objects.filter(is_active=True).select_related("businesssubscription__plan")
    q = request.GET.get("q", "").strip()[:150]
    if q:
        rows = rows.filter(Q(registered_name__icontains=q) | Q(code__icontains=q) |
                           Q(businesssubscription__plan__code__icontains=q))
    active = Q(businesssubscription__is_active=True, businesssubscription__plan__is_active=True)
    filters = {
        "Unenrolled": Q(businesssubscription__isnull=True),
        "Awaiting initial payment": Q(businesssubscription__initial_payment_pending=True),
        "Paused": Q(businesssubscription__closure="", businesssubscription__initial_payment_pending=False) & (
            Q(businesssubscription__is_active=False) | Q(businesssubscription__plan__is_active=False)),
        "Terminated": Q(businesssubscription__closure="terminated"),
        "Cancelled": Q(businesssubscription__closure="cancelled"),
        "Scheduled": active & Q(businesssubscription__starts_at__gt=now),
        "Expired": active & Q(businesssubscription__ends_at__lte=now),
        "Active": active & Q(businesssubscription__starts_at__lte=now) & (
            Q(businesssubscription__ends_at__isnull=True) | Q(businesssubscription__ends_at__gt=now)),
    }
    status = request.GET.get("status")
    business_rows = BusinessEntity.objects.filter(is_active=True)
    filters["Expiring soon"] = filters["Active"] & Q(businesssubscription__ends_at__lte=now + timedelta(days=7))
    filters["Closed"] = Q(businesssubscription__closure__in=["cancelled", "terminated"])
    business_view = request.GET.get("view") == "businesses" or bool(q or status)
    pending = PlanChangeRequest.objects.filter(status="pending")
    reviewing = BillingStatement.objects.filter(status="review")
    awaiting = BillingStatement.objects.filter(status="open")
    scheduled = PlanChangeRequest.objects.filter(status="scheduled")
    operations = None
    if not business_view:
        operations = {
            "requests": pending.count(), "review": reviewing.count(), "awaiting": awaiting.count(),
            "scheduled": scheduled.count(), "active": business_rows.filter(filters["Active"]).count(),
            "expiring": business_rows.filter(filters["Expiring soon"]).count(),
            "expired": business_rows.filter(filters["Expired"]).count(),
            "closed": business_rows.filter(filters["Closed"]).count(),
            "recent_requests": pending.select_related("subscription__business", "target").order_by("created_at", "pk")[:5],
            "recent_payments": reviewing.select_related("subscription__business", "plan").order_by("created_at", "pk")[:5],
        }
    if status in filters:
        rows = rows.filter(filters[status])
    return render(request, "core/subscriptions/index.html", {
        **listing_pagination(request, rows.order_by("registered_name", "pk")),
        "q": q, "status": status, "statuses": filters, "now": now,
        "operations": operations, "business_view": business_view,
        "initialized": RegisteredModule.objects.exists(), "has_plans": SubscriptionPlan.objects.filter(is_active=True).exists(),
    })


def _protected(ids):
    """A plan can leave the current subscription before it ever has a statement."""
    used = set(SubscriptionPlan.objects.filter(pk__in=ids, is_public=True).values_list("pk", flat=True))
    used.update(BusinessSubscription.objects.filter(plan_id__in=ids).values_list("plan_id", flat=True))
    used.update(BillingStatement.objects.filter(plan_id__in=ids).values_list("plan_id", flat=True))
    from .models import PlanChangeRequest
    used.update(PlanChangeRequest.objects.filter(target_id__in=ids).values_list("target_id", flat=True))
    # Revision switches retain the previous plan ID in the immutable change log.
    history = AuditLog.objects.filter(
        module="core", record_type=BusinessSubscription._meta.label, old_values__plan__in=list(ids),
    ).order_by().values_list("old_values__plan", flat=True).distinct()
    used.update(int(pk) for pk in history)
    return used


def _plan_snapshot(plan):
    return {"id": plan.pk, "code": plan.code, "version": plan.version, "active": plan.is_active,
            "price": str(plan.price) if plan.price else None, "cycle": plan.cycle,
            "display_name": plan.display_name, "description": plan.description,
            "modules": sorted(plan.modules.values_list("pk", flat=True))}


@platform_only
@require_GET
def plans(request):
    q = request.GET.get("q", "").strip()[:50]
    rows = SubscriptionPlan.objects.prefetch_related("modules").annotate(
        subscribers=Count("businesssubscription")).order_by("code", "-version")
    if q:
        rows = rows.filter(Q(code__icontains=q) | Q(display_name__icontains=q))
    pagination = listing_pagination(request, rows)
    protected = _protected([plan.pk for plan in pagination["page_obj"]])
    return render(request, "core/subscriptions/plans.html", {
        **pagination, "protected": protected, "initialized": RegisteredModule.objects.exists(),
        "title": "Plans", "q": q,
    })


@platform_only
@require_GET
def plan_detail(request, pk):
    plan = get_object_or_404(SubscriptionPlan, pk=pk)
    rows = BusinessSubscription.objects.filter(plan=plan).select_related("business").order_by(
        "business__business_name", "business__code")
    return render(request, "core/subscriptions/plan_detail.html", {
        **listing_pagination(request, rows), "plan": plan, "now": timezone.now(),
        "protected": pk in _protected([pk]), "assigned": rows.exists(),
    })


@platform_only
@require_POST
@transaction.atomic
def availability(request, pk):
    plan = get_object_or_404(SubscriptionPlan.objects.select_for_update(), pk=pk)
    operation = request.POST.get("operation")
    if operation not in ("archive", "restore"):
        raise PermissionDenied
    active = operation == "restore"
    if plan.is_active == active:
        messages.info(request, "This revision is already in the requested state.")
    elif plan.planchangerequest_set.filter(status="scheduled").exists():
        messages.error(request, "This revision is reserved for a scheduled plan change.")
    elif plan.is_public or BusinessSubscription.objects.filter(plan=plan).exists():
        messages.error(request, "Hide this revision and move all assigned businesses before changing availability.")
    else:
        plan.is_active = active
        plan.save(update_fields=["is_active"])
        message = "Restored private revision." if active else "Archived plan revision."
        record(Action.CONFIG, "core", request=request, instance=plan,
               old={"active": not active}, new={"active": active}, message=message)
        messages.success(request, message)
    return redirect("core:subscription_plan_detail", pk)


def _catalog():
    catalog = deployment_catalog()
    return {k: v for k, v in catalog.items() if required_modules(k, catalog)}


def _labels(keys, catalog):
    return sorted(catalog[key]["label"] for key in keys)


class PlanForm(forms.Form):
    display_name = forms.CharField(max_length=120, required=False, widget=forms.TextInput(attrs={"class": "form-control"}))
    description = forms.CharField(max_length=1000, required=False, widget=forms.Textarea(attrs={"class": "form-control", "rows": 3}))
    price = forms.DecimalField(required=False, min_value=Decimal("0.01"), max_digits=12, decimal_places=2,
                               label="Price per cycle (PHP)", widget=forms.NumberInput(attrs={"class": "form-control"}))
    cycle = forms.ChoiceField(required=False, label="Billing cycle", widget=forms.Select(attrs={"class": "form-select"}),
                               choices=[("", "Unpriced"), *SubscriptionPlan._meta.get_field("cycle").choices])

    code = forms.RegexField(r"^[a-z][a-z0-9_-]{0,49}\Z", max_length=50, label="Plan code",
                            widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "retail-basic"}),
                            error_messages={"invalid": "Start with a lowercase letter. Use lowercase letters, numbers, - or _."})
    version = forms.IntegerField(min_value=1, max_value=2147483647, initial=1, label="Revision",
                                 widget=forms.NumberInput(attrs={"class": "form-control"}))
    modules = forms.MultipleChoiceField(widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}))

    def clean(self):
        values = super().clean()
        if bool(values.get("price")) != bool(values.get("cycle")):
            raise forms.ValidationError("Choose both a price and a billing cycle, or leave both blank.")
        return values


@platform_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def publish(request, pk=None, source_id=None, mode=None):
    if request.method == "POST":
        # Serialize plan publication with module availability changes.
        list(RegisteredModule.objects.select_for_update().order_by("pk").values_list("pk", flat=True))
    current = None
    before = {}
    if pk is not None:
        current = get_object_or_404(SubscriptionPlan.objects.select_for_update(), pk=pk)
        if _protected([pk]):
            messages.warning(request, "Hide a listed plan before editing. For used plans, publish a new revision.")
            return redirect("core:subscription_plans")
        before = _plan_snapshot(current)
    catalog = _catalog()
    source = None
    initial = before
    title = "Edit plan" if current else "New plan"
    if source_id is not None:
        source = get_object_or_404(SubscriptionPlan.objects.select_for_update(), pk=source_id)
        baseline = _plan_snapshot(source)
        baseline.update(marketing_label=source.marketing_label, display_order=source.display_order,
                        is_featured=source.is_featured)
        if set(baseline["modules"]) - set(catalog):
            messages.error(request, "Some source modules are unavailable. Check the registry before copying.")
            return redirect("core:subscription_plan_detail", source.pk)
        latest = SubscriptionPlan.objects.filter(code=source.code).aggregate(n=Max("version"))["n"]
        if mode == "revision":
            title = "Create revision"
            initial = dict(baseline, version=latest + 1)
        else:
            title = "Duplicate plan"
            initial = dict(baseline, code="", version=1)
    form = PlanForm(request.POST if request.method == "POST" else None, initial=initial)
    if mode == "revision":
        form.fields["code"].disabled = True
    if mode == "duplicate":
        form.fields["version"].disabled = True
    form.fields["modules"].choices = sorted(((k, v["label"]) for k, v in catalog.items()), key=lambda x: x[1])
    context = {"form": form, "editing": current, "source": source, "mode": mode, "title": title}
    if form.is_valid():
        data = form.cleaned_data
        chosen = set(data["modules"])
        keys = set().union(*(required_modules(k, catalog) for k in chosen))
        spec = {"code": data["code"], "version": data["version"]}
        proposal = {**spec, "modules": sorted(keys), "cycle": data["cycle"],
                    "price": str(data["price"]) if data["price"] else None,
                    "display_name": data["display_name"], "description": data["description"]}
        if current:
            proposal["before"] = before
        if source:
            proposal["source"] = baseline
            original = set(baseline["modules"])
            context.update(gained=_labels(keys - original, catalog), lost=_labels(original - keys, catalog))
        if mode == "revision" and spec["version"] != latest + 1:
            form.add_error("version", f"Use the next available revision, v{latest + 1}.")
        elif mode == "duplicate" and SubscriptionPlan.objects.filter(code=spec["code"]).exists():
            form.add_error("code", "Choose a new plan code. Use Create revision for an existing code.")
        elif SubscriptionPlan.objects.filter(**spec).exclude(pk=pk).exists():
            form.add_error("version", "That revision already exists. Publish a new revision to change modules.")
        else:
            token = _review(request, form, proposal)
            if token is None:
                plan = current or SubscriptionPlan()
                if source:
                    plan.marketing_label = source.marketing_label
                    plan.display_order = source.display_order
                    plan.is_featured = source.is_featured
                    plan.is_public = False
                plan.code, plan.version = spec["code"], spec["version"]
                plan.price, plan.cycle = data["price"], data["cycle"]
                plan.display_name, plan.description = data["display_name"], data["description"]
                try:
                    with transaction.atomic():
                        plan.save()
                except IntegrityError:
                    if not SubscriptionPlan.objects.filter(**spec).exclude(pk=pk).exists():
                        raise
                    form.add_error("version", "Another operator published this revision. Choose a new revision.")
                else:
                    plan.modules.set(sorted(keys))
                    message = "Updated unused plan revision." if current else "Published subscription plan revision."
                    if source:
                        message = f"Published private {mode} from {source.code} v{source.version} (#{source.pk})."
                    record(Action.CONFIG, "core", request=request, instance=plan, old=before,
                           new=_plan_snapshot(plan), message=message)
                    messages.success(request, message)
                    return redirect("core:subscription_plans")
            context.update(token=token, included=_labels(keys, catalog), added=_labels(keys - chosen, catalog))
    return render(request, "core/subscriptions/publish.html", context)


@platform_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def delete_plan(request, pk):
    if request.method == "POST":
        list(
            RegisteredModule.objects.select_for_update()
            .order_by("pk")
            .values_list("pk", flat=True)
        )
    plan = get_object_or_404(SubscriptionPlan.objects.select_for_update(), pk=pk)
    if _protected([pk]):
        messages.warning(request, "Listed or previously used revisions cannot be deleted.")
        return redirect("core:subscription_plans")
    before = _plan_snapshot(plan)
    form = forms.Form(request.POST if request.method == "POST" else None)
    token = _review(request, form, before)
    if token is None and request.method == "POST":
        record(Action.DELETE, "core", request=request, instance=plan, old=before,
               message="Deleted unused subscription plan revision.")
        plan.delete()
        messages.success(request, "Unused revision deleted.")
        return redirect("core:subscription_plans")
    return render(request, "core/subscriptions/delete_plan.html",
                  {"plan": plan, "token": token, "form": form, "title": "Delete plan"})


class TermsForm(forms.Form):
    state = forms.ChoiceField(choices=[("active", "Active"), ("paused", "Paused")],
                              widget=forms.Select(attrs={"class": "form-select"}))
    ends_at = forms.DateTimeField(required=False, label="End date and time",
                                  widget=forms.DateTimeInput(format="%Y-%m-%dT%H:%M:%S",
                                  attrs={"class": "form-control", "type": "datetime-local", "step": 1}))
    suspended = forms.MultipleChoiceField(required=False, widget=forms.CheckboxSelectMultiple(
        attrs={"class": "form-check-input"}))
    reason = forms.CharField(max_length=250, label="Reason for change",
                             widget=forms.TextInput(attrs={"class": "form-control"}))
    manual_enrollment = forms.BooleanField(required=False, label="I confirmed separate payment arrangements or an authorized waiver.")
    manual_terms = forms.BooleanField(required=False, label="I authorize this exceptional manual change without recording a billing payment.")


def _snapshot(sub):
    if not sub:
        return {}
    return {**({"closure": sub.closure} if sub.closure else {}),
            **({"initial_payment_pending": True} if sub.initial_payment_pending else {}), "plan": sub.plan_id, "active": sub.is_active, "start": sub.starts_at.isoformat(),
            "end": sub.ends_at.isoformat() if sub.ends_at else None,
            "suspended": sorted(sub.suspended_modules.values_list("pk", flat=True))}


@platform_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def manage(request, pk):
    businesses = BusinessEntity.objects.filter(is_active=True)
    subscriptions = BusinessSubscription.objects.all()
    plans = SubscriptionPlan.objects.filter(is_active=True)
    posting = request.method == "POST"
    if posting:
        businesses = businesses.select_for_update()
        subscriptions = subscriptions.select_for_update()
    business = get_object_or_404(businesses, pk=pk)
    if posting:
        list(
            RegisteredModule.objects.select_for_update()
            .order_by("pk")
            .values_list("pk", flat=True)
        )
    sub = subscriptions.filter(business=business).first()
    before = _snapshot(sub)
    selection = request.POST if posting else request.GET
    raw = selection.get("plan", str(sub.plan_id) if sub else "")
    selected = int(raw) if raw.isascii() and raw.isdigit() and len(raw) < 19 else None
    plan = plans.select_for_update().filter(pk=selected).first() if posting else plans.filter(pk=selected).first()
    outstanding = sub.billingstatement_set.filter(status__in=["open", "review"]).first() if sub else None
    pending = sub.planchangerequest_set.filter(status__in=["pending", "scheduled", "awaiting_payment"]).order_by("-pk").first() if sub else None
    context = {"outstanding": outstanding, "pending": pending, "business": business, "sub": sub, "plans": plans.order_by("code", "-version"),
               "plan": plan, "title": business.registered_name, "zone": timezone.get_current_timezone_name()}
    template = "core/subscriptions/manage.html"
    if sub and sub.initial_payment_pending:
        # Pending paid enrollment cannot be activated or edited through manual terms.
        if posting:
            messages.error(request, "Verify or cancel the initial-payment statement before editing the subscription.")
        return render(request, template, context)
    if not plan:
        if raw or posting:
            messages.warning(request, "Choose an active plan revision.")
        return render(request, template, context)
    keys = set(plan.modules.values_list("pk", flat=True))
    catalog = _catalog()
    if not keys or any(k not in catalog or not required_modules(k, catalog) <= keys for k in keys):
        context["unavailable"] = True
        return render(request, template, context)
    initial = {"state": "paused" if sub and not sub.is_active else "active",
               "ends_at": sub.ends_at if sub else None, "suspended": before.get("suspended", [])}
    form = TermsForm(request.POST if posting else None, initial=initial)
    if sub and sub.closure:
        form.fields["state"].choices = [("reactivate", "Reactivate with a new term")]
        form.initial.update(state="reactivate", ends_at=None)
        form.fields["ends_at"].required = True
    form.fields["suspended"].choices = sorted(
        ((k, catalog[k]["label"]) for k in keys if k != "aes.platform.help"), key=lambda x: x[1])
    previous = {m.pk: m.definition.get("label", m.pk) for m in sub.plan.modules.all()} if sub else {}
    removed = sorted(previous[k] for k in previous.keys() - keys)
    context.update(form=form, included=_labels(keys, catalog), removed=removed)
    if form.is_valid():
        data = form.cleaned_data
        now = timezone.now()
        end = data["ends_at"]
        reopening = bool(sub and sub.closure)
        manual_terms = bool(sub and not reopening and (sub.plan.price or plan.price)
                            and (sub.plan_id != plan.pk or sub.ends_at != end))
        if not sub and plan.price and not data["manual_enrollment"]:
            form.add_error(None, "Issue an initial-payment statement. Exceptional manual enrollment requires explicit acknowledgement.")
        elif reopening and outstanding:
            form.add_error(None, "Resolve the outstanding statement before reactivation.")
        elif reopening and not (set(before["suspended"]) & keys) <= set(data["suspended"]):
            form.add_error(None, "Keep all existing module suspensions during reactivation. Review them separately.")
        elif pending and (sub.plan_id != plan.pk or sub.ends_at != end):
            form.add_error(None, "Resolve the pending or scheduled plan change in Plan changes before replacing the plan or end date.")
        elif outstanding and (sub.plan_id != plan.pk or sub.ends_at != end):
            form.add_error(None, "Resolve the outstanding statement before changing its plan or end date.")
        elif manual_terms and not data["manual_terms"]:
            form.add_error(None, "Paid plan or term changes require explicit exceptional manual authorization. Use Plan changes or Billing for the normal payment workflow.")
        elif end and end <= max(now, sub.starts_at if sub and not reopening else now):
            form.add_error("ends_at", "Choose a future end after the subscription starts, or leave it blank.")
        else:
            suspended = set(data["suspended"])
            blocked = {k for k in keys if required_modules(k, catalog) & suspended}
            proposal = {"business": pk, "name": business.registered_name, "before": before,
                        "plan": plan.pk, "code": plan.code, "version": plan.version,
                        "terms": plan.terms, "modules": sorted(keys), "removed": removed,
                        "state": data["state"], "end": end.isoformat() if end else None,
                        "suspended": sorted(suspended), "blocked": sorted(blocked), "reason": data["reason"],
                        "manual_enrollment": bool(not sub and plan.price and data["manual_enrollment"]), "manual_terms": manual_terms}
            token = _review(request, form, proposal)
            if token is None:
                manual_enrollment = bool(not sub and plan.price and data["manual_enrollment"])
                sub = sub or BusinessSubscription(business=business, starts_at=now)
                sub.plan = plan
                sub.ends_at = end
                if reopening:
                    sub.starts_at = now
                    sub.closure = ""
                sub.is_active = data["state"] in {"active", "reactivate"}
                sub.save()
                # A downgrade must not silently clear a suspension if the module returns later.
                retained = set(before.get("suspended", [])) - keys
                sub.suspended_modules.set(sorted(suspended | retained))
                record(Action.CONFIG, "core", request=request, instance=sub, old=before,
                       new={**_snapshot(sub), "business_id": pk, "code": plan.code, "version": plan.version,
                            "modules": sorted(keys)}, message=(("Exceptional manual enrollment: " if manual_enrollment else
                       "Exceptional manual terms change: " if manual_terms else "") + data["reason"]))
                from .notices import notify_business
                notify_business(business, "subscription", "Subscription updated",
                                f"{business.registered_name} · {plan.code} v{plan.version} · {data['state']}. "
                                "Review your plan, renewal date and available modules.")
                messages.success(request, "Subscription saved for " + business.registered_name + ".")
                return redirect("core:subscriptions")
            context.update(token=token, blocked=_labels(blocked, catalog), enabled=_labels(keys - blocked, catalog))
    return render(request, template, context)


class PresentationForm(forms.ModelForm):
    class Meta:
        model = SubscriptionPlan
        fields = ("display_name", "description", "display_order", "marketing_label", "is_featured")
        widgets = {
            "display_name": forms.TextInput(attrs={"class": "form-control"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 4}),
            "display_order": forms.NumberInput(attrs={"class": "form-control"}),
            "marketing_label": forms.TextInput(attrs={"class": "form-control"}),
            "is_featured": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }


@platform_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def presentation(request, pk):
    plan = get_object_or_404(SubscriptionPlan.objects.select_for_update(), pk=pk)
    fields = PresentationForm.Meta.fields
    before = {key: getattr(plan, key) for key in fields}
    form = PresentationForm(request.POST if request.method == "POST" else None, instance=plan)
    if form.is_valid():
        plan.save(update_fields=fields)
        record(Action.CONFIG, "core", request=request, instance=plan, old=before,
               new={key: getattr(plan, key) for key in fields},
               message="Updated subscription plan presentation.")
        messages.success(request, "Plan presentation updated. Subscription terms are unchanged.")
        return redirect("core:subscription_plans")
    return render(request, "core/subscriptions/presentation.html", {"form": form, "plan": plan})


class TerminationForm(forms.Form):
    reason = forms.CharField(max_length=250, label="Reason visible to the business owner",
                             widget=forms.Textarea(attrs={"class": "form-control", "rows": 3}))
    acknowledge = forms.BooleanField(label="I understand that subscribed module access will stop immediately.")


@platform_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def terminate(request, pk):
    from .notices import notify_business
    from .plan_changes import locked_subscription, log

    sub = locked_subscription(pk)
    if sub.closure:
        messages.warning(request, "This subscription is already closed.")
        return redirect("core:subscription_manage", pk)
    if sub.billingstatement_set.filter(status__in=["open", "review"]).exists():
        messages.error(request, "Resolve the outstanding statement before termination.")
        return redirect("core:subscription_manage", pk)
    changes = list(sub.planchangerequest_set.select_for_update().filter(
        status__in=["pending", "scheduled"]).order_by("pk"))
    form = TerminationForm(request.POST if request.method == "POST" else None)
    token = None
    if form.is_valid():
        before = _snapshot(sub)
        reason = form.cleaned_data["reason"]
        proposal = {"business": pk, "code": sub.business.code, "owner": sub.business.primary_owner_id,
                    "subscription": sub.pk, "before": before, "reason": reason,
                    "requests": [[c.pk, c.status, c.target_id] for c in changes]}
        token = _review(request, form, proposal)
        if token is None:
            for change in changes:
                change.status = "superseded"
                change.reason = "Closed by subscription termination."
                change.save(update_fields=["status", "reason", "updated_at"])
                log(request, change)
            sub.is_active = False
            sub.initial_payment_pending = False
            sub.closure = "terminated"
            sub.save(update_fields=["is_active", "closure", "initial_payment_pending"])
            record(Action.CONFIG, "core", request=request, instance=sub, old=before,
                   new={**_snapshot(sub), "business_id": pk, "closed_requests": [c.pk for c in changes]},
                   message=reason)
            notify_business(sub.business, "subscription", "Subscription terminated",
                            f"{sub.business.code} · Access ended immediately. {reason}")
            messages.success(request, "Subscription terminated for " + sub.business.code + ".")
            return redirect("core:subscription_manage", pk)
    return render(request, "core/subscriptions/terminate.html", {
        "form": form, "token": token, "business": sub.business, "sub": sub, "changes": changes,
    })

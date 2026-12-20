"""Platform-only administration of module plans. No live user grants."""
from decimal import Decimal
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.audit_logs.services import Action, record
from apps.stores.models import BusinessEntity
from .entitlements import deployment_catalog, required_modules
from .models import BusinessSubscription, RegisteredModule, SubscriptionPlan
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
        "Paused": Q(businesssubscription__is_active=False) | Q(businesssubscription__plan__is_active=False),
        "Scheduled": active & Q(businesssubscription__starts_at__gt=now),
        "Expired": active & Q(businesssubscription__ends_at__lte=now),
        "Active": active & Q(businesssubscription__starts_at__lte=now) & (
            Q(businesssubscription__ends_at__isnull=True) | Q(businesssubscription__ends_at__gt=now)),
    }
    status = request.GET.get("status")
    if status in filters:
        rows = rows.filter(filters[status])
    return render(request, "core/subscriptions/index.html", {
        **listing_pagination(request, rows.order_by("registered_name", "pk")),
        "q": q, "status": status, "statuses": filters, "now": now,
        "initialized": RegisteredModule.objects.exists(), "has_plans": SubscriptionPlan.objects.filter(is_active=True).exists(),
    })


@platform_only
@require_GET
def plans(request):
    q = request.GET.get("q", "").strip()[:50]
    rows = SubscriptionPlan.objects.prefetch_related("modules").order_by("code", "-version")
    if q:
        rows = rows.filter(code__icontains=q)
    return render(request, "core/subscriptions/plans.html", {
        **listing_pagination(request, rows), "initialized": RegisteredModule.objects.exists(),
        "title": "Plans", "q": q,
    })


def _catalog():
    catalog = deployment_catalog()
    return {k: v for k, v in catalog.items() if required_modules(k, catalog)}


def _labels(keys, catalog):
    return sorted(catalog[key]["label"] for key in keys)


class PlanForm(forms.Form):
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
def publish(request):
    catalog = _catalog()
    form = PlanForm(request.POST if request.method == "POST" else None)
    form.fields["modules"].choices = sorted(((k, v["label"]) for k, v in catalog.items()), key=lambda x: x[1])
    context = {"form": form, "title": "New plan"}
    if form.is_valid():
        data = form.cleaned_data
        chosen = set(data["modules"])
        keys = set().union(*(required_modules(k, catalog) for k in chosen))
        spec = {"code": data["code"], "version": data["version"]}
        proposal = {**spec, "modules": sorted(keys), "cycle": data["cycle"],
                    "price": str(data["price"]) if data["price"] else None}
        if SubscriptionPlan.objects.filter(**spec).exists():
            form.add_error("version", "That revision already exists. Publish a new revision to change modules.")
        else:
            token = _review(request, form, proposal)
            if token is None:
                plan, created = SubscriptionPlan.objects.get_or_create(**spec, defaults={"price": data["price"], "cycle": data["cycle"]})
                if created:
                    plan.modules.set(sorted(keys))
                    record(Action.CONFIG, "core", request=request, instance=plan, new=proposal,
                           message="Published subscription plan revision.")
                    messages.success(request, "Plan published. Existing subscriptions are unchanged.")
                    return redirect("core:subscription_plans")
                form.add_error("version", "Another operator published this revision. Choose a new revision.")
            context.update(token=token, included=_labels(keys, catalog), added=_labels(keys - chosen, catalog))
    return render(request, "core/subscriptions/publish.html", context)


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


def _snapshot(sub):
    if not sub:
        return {}
    return {"plan": sub.plan_id, "active": sub.is_active, "start": sub.starts_at.isoformat(),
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
    sub = subscriptions.filter(business=business).first()
    before = _snapshot(sub)
    selection = request.POST if posting else request.GET
    raw = selection.get("plan", str(sub.plan_id) if sub else "")
    selected = int(raw) if raw.isascii() and raw.isdigit() and len(raw) < 19 else None
    plan = plans.select_for_update().filter(pk=selected).first() if posting else plans.filter(pk=selected).first()
    outstanding = sub.billingstatement_set.filter(status__in=["open", "review"]).first() if sub else None
    context = {"outstanding": outstanding, "business": business, "sub": sub, "plans": plans.order_by("code", "-version"),
               "plan": plan, "title": business.registered_name, "zone": timezone.get_current_timezone_name()}
    template = "core/subscriptions/manage.html"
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
    form.fields["suspended"].choices = sorted(
        ((k, catalog[k]["label"]) for k in keys if k != "aes.platform.help"), key=lambda x: x[1])
    previous = {m.pk: m.definition.get("label", m.pk) for m in sub.plan.modules.all()} if sub else {}
    removed = sorted(previous[k] for k in previous.keys() - keys)
    context.update(form=form, included=_labels(keys, catalog), removed=removed)
    if form.is_valid():
        data = form.cleaned_data
        now = timezone.now()
        end = data["ends_at"]
        if outstanding and (sub.plan_id != plan.pk or sub.ends_at != end):
            form.add_error(None, "Resolve the outstanding statement before changing its plan or end date.")
        elif end and end <= max(now, sub.starts_at if sub else now):
            form.add_error("ends_at", "Choose a future end after the subscription starts, or leave it blank.")
        else:
            suspended = set(data["suspended"])
            blocked = {k for k in keys if required_modules(k, catalog) & suspended}
            proposal = {"business": pk, "name": business.registered_name, "before": before,
                        "plan": plan.pk, "code": plan.code, "version": plan.version,
                        "terms": plan.terms, "modules": sorted(keys), "removed": removed,
                        "state": data["state"], "end": end.isoformat() if end else None,
                        "suspended": sorted(suspended), "blocked": sorted(blocked), "reason": data["reason"]}
            token = _review(request, form, proposal)
            if token is None:
                sub = sub or BusinessSubscription(business=business, starts_at=now)
                sub.plan = plan
                sub.ends_at = end
                sub.is_active = data["state"] == "active"
                sub.save()
                # A downgrade must not silently clear a suspension if the module returns later.
                retained = set(before.get("suspended", [])) - keys
                sub.suspended_modules.set(sorted(suspended | retained))
                record(Action.CONFIG, "core", request=request, instance=sub, old=before,
                       new={**_snapshot(sub), "business_id": pk, "code": plan.code, "version": plan.version,
                            "modules": sorted(keys)}, message=data["reason"])
                messages.success(request, "Subscription saved for " + business.registered_name + ".")
                return redirect("core:subscriptions")
            context.update(token=token, blocked=_labels(blocked, catalog), enabled=_labels(keys - blocked, catalog))
    return render(request, template, context)

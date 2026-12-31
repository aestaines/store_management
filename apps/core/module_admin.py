"""Super administrator controls for modules shipped with this deployment."""
import hashlib
import json

from django import forms
from django.contrib import messages
from django.core import signing
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.position_actions import ACTIONS, CONTRACTS
from apps.audit_logs.services import Action, record
from .entitlements import deployment_catalog, required_modules
from .models import BusinessSubscription, RegisteredModule
from .module_manifests import PLUGINS, SETUP
from .module_navigation import RETAIL
from .registry import synchronize, validate
from .subscriptions import platform_only
from .utils import listing_pagination


class SettingsForm(forms.Form):
    availability = forms.ChoiceField(choices=(("enabled", "Enabled"), ("disabled", "Disabled")))
    label_override = forms.CharField(label="Sidebar label", required=False, max_length=120)
    sidebar_group = forms.CharField(label="Sidebar group", required=False, max_length=50)
    sort_order = forms.IntegerField(label="Order within group", min_value=0, max_value=9999)
    reason = forms.CharField(max_length=250, label="Reason for change")

    def __init__(self, *args, protected=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["availability"].disabled = protected
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-select" if isinstance(field, forms.ChoiceField) else "form-control"


def _settings(row):
    return dict(availability="enabled" if row.enabled else "disabled", label_override=row.label_override,
                sidebar_group=row.sidebar_group, sort_order=row.sort_order)


def _rows(lock=False):
    rows = RegisteredModule.objects.order_by("pk")
    if lock:
        rows = rows.select_for_update()
    return list(rows.prefetch_related("plans"))


def _inventory(rows):
    catalog = deployment_catalog()
    definitions = validate(PLUGINS)
    now = timezone.now()
    active = BusinessSubscription.objects.filter(is_active=True, business__is_active=True,
        plan__is_active=True, starts_at__lte=now).filter(Q(ends_at=None) | Q(ends_at__gt=now))
    counts = dict(active.values_list("plan_id").annotate(total=Count("pk")))
    for row in rows:
        expected = definitions.get(row.pk, {}).copy()
        deployable = expected.pop("deployable", False)
        row.synced = bool(deployable and row.available and expected == row.definition
                          and row.plugin == row.pk.rsplit(".", 1)[0])
        row.label = expected.get("label", row.pk)
        row.protected = row.pk not in RETAIL.values()
        row.linked = list(row.plans.all())
        row.live_count = sum(counts.get(plan.pk, 0) for plan in row.linked)
        row.dependencies = [(definitions.get(dep, {}).get("label", dep), bool(required_modules(dep, catalog)))
                            for dep in expected.get("requires", [])]
        row.dependents = [definitions[other.pk]["label"]
                          for other in rows if other.enabled and other.available
                          and row.pk in definitions.get(other.pk, {}).get("requires", [])]
        row.blockers = []
        if row.protected:
            row.blockers.append("Platform service. Availability is protected.")
        if row.linked:
            row.blockers.append("Included in a plan revision. Remove it from unused plans first.")
        if row.dependents:
            row.blockers.append("Required by " + ", ".join(row.dependents) + ".")
        row.ready = bool(required_modules(row.pk, catalog))
        if not row.synced:
            row.state = "Deployment unavailable"
        elif not row.enabled:
            row.state = "Disabled"
        elif row.pk == "aes.platform.users":
            row.state = "Platform only"
        elif not row.ready:
            row.state = "Missing dependencies"
        else:
            row.state = "Ready"
        row.setup = [SETUP[key] for key in expected.get("setup", [])]
        row.actions = []
        for action, permission in expected.get("actions", {}).items():
            labels = [label for code, (key, label) in ACTIONS.items()
                      if key == f"{row.pk}.{action}" and CONTRACTS[code] == permission]
            row.actions.append((action.replace("_", " ").capitalize(), permission,
                                expected["delegates"].get(action), labels))
    return rows


def _token(request, payload):
    raw = json.dumps([request.user.pk, payload], sort_keys=True, separators=(",", ":"))
    return signing.Signer(salt="registry-settings").signature(hashlib.sha256(raw.encode()).hexdigest())


def _preview(request, rows):
    changes = synchronize()
    blocked = [key for op, key in changes if op == "disable" and any(r.pk == key and r.linked for r in rows)]
    payload = [changes, validate(PLUGINS), [(r.pk, r.definition, r.available, r.enabled) for r in rows]]
    return changes, blocked, _token(request, payload)


@platform_only
@require_GET
@transaction.atomic
def index(request):
    from .application_registry import APPLICATIONS

    rows = _inventory(_rows())
    for row in rows:
        labels = [app.label for app in APPLICATIONS if row.pk in app.modules]
        if row.pk in RETAIL.values():
            labels.insert(0, "Store Management")
        row.workspaces = " · ".join(labels) or "Platform service"
    changes, blocked, token = _preview(request, rows)
    q = request.GET.get("q", "").strip()[:120]
    state = request.GET.get("state", "")
    results = [row for row in rows if (not state or row.state == state)
               and q.casefold() in f"{row.label} {row.pk} {row.label_override} {row.workspaces}".casefold()]
    return render(request, "core/modules/index.html", dict(
        initialized=True, modules_tab=True, q=q, state=state, total=len(rows),
        ready=sum(row.ready for row in rows), states=sorted({r.state for r in rows}),
        changes=changes, blocked=blocked, token=token, **listing_pagination(request, results)))


@platform_only
@require_POST
@transaction.atomic
def refresh(request):
    rows = _inventory(_rows(lock=True))
    changes, blocked, token = _preview(request, rows)
    if blocked or not changes or request.POST.get("token") != token or request.POST.get("confirm") != "yes":
        messages.error(request, "Review the latest registry changes and resolve any plan conflicts.")
    else:
        applied = synchronize(dry_run=False)
        record(Action.CONFIG, "core", request=request, new={"changes": applied},
               message="Synchronized the module registry.")
        messages.success(request, f"Applied {len(applied)} registry changes.")
    return redirect("core:modules")


@platform_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def configure(request, key):
    posting = request.method == "POST"
    rows = _inventory(_rows(lock=posting))
    row = next((r for r in rows if r.pk == key), None)
    if row is None:
        raise Http404
    before = _settings(row)
    token = _token(request, [key, before, row.definition, row.synced, row.dependencies,
                             row.dependents, sorted(p.pk for p in row.linked)])
    form = SettingsForm(request.POST if posting else None, initial=before, protected=row.protected)
    if posting and form.is_valid():
        data = form.cleaned_data
        enabled = data["availability"] == "enabled"
        if request.POST.get("token") != token:
            form.add_error(None, "Module settings or usage changed. Reload and review before saving.")
        elif row.enabled != enabled and request.POST.get("confirm") != "yes":
            form.add_error(None, "Confirm the platform-wide availability change.")
        elif row.enabled and not enabled and row.blockers:
            form.add_error(None, " ".join(row.blockers))
        elif enabled and not row.enabled and (not row.synced or not all(ok for _, ok in row.dependencies)):
            form.add_error(None, "Synchronize the deployment and enable its dependencies first.")
        else:
            row.enabled = enabled
            for field in ("label_override", "sidebar_group", "sort_order"):
                setattr(row, field, data[field])
            row.save(update_fields=["enabled", "label_override", "sidebar_group", "sort_order"])
            record(Action.CONFIG, "core", request=request, instance=row, old=before, new=_settings(row),
                   message=data["reason"])
            messages.success(request, f"Saved settings for {row.label}.")
            return redirect("core:module_configure", key)
    subscriptions = BusinessSubscription.objects.filter(plan__modules=row).select_related(
        "business", "plan").prefetch_related("suspended_modules").order_by("business__registered_name", "pk")
    pagination = listing_pagination(request, subscriptions)
    required = required_modules(key, deployment_catalog()) if row.ready else set()
    now = timezone.now()
    for sub in pagination["page_obj"]:
        sub.current = (sub.is_active and sub.business.is_active and sub.plan.is_active and sub.starts_at <= now
                       and (sub.ends_at is None or sub.ends_at > now))
        sub.paused = any(m.pk in required for m in sub.suspended_modules.all())
    return render(request, "core/modules/configure.html", dict(row=row, form=form, token=token, **pagination))

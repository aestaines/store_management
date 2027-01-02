"""Owner-only configuration of page defaults and individual exceptions.

The preview never grants runtime access. Actual requests still use the
subscription, workspace, page, action and object checks.
"""
import hashlib
import json
from collections import defaultdict

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.accounts.personnel_middleware import validated_personnel_membership
from apps.audit_logs.models import AuditLog
from apps.audit_logs.services import Action, record
from apps.core import action_security_policy as ac, page_security_policy as pc
from apps.core.action_registry import BY_KEY as ACTIONS, CATALOG, HELD_ACTIONS, INVENTORY, SALES_ACTIONS, action_for
from apps.core.application_registry import APPLICATIONS
from apps.core import store_pos
from apps.core.entitlements import module_status, subscription_snapshot
from apps.core.models import ResourceCapability
from apps.core.page_action_registry import actions_for_page, page_for_action
from apps.core.page_registry import BY_KEY
from .capability_assignments import set_position_capability
from .models import (JobPosition, JobPositionCapability, PersonnelCapabilityOverride,
                     PersonnelPageOverride, PersonnelPositionAssignment)
from .page_assignments import (lock_owned_business, replace_position_pages,
                               replace_personnel_page_overrides)
from .page_editor import position_page_editor
from .permission_presentation import module_title
from .personnel_capability_assignments import editable_capabilities, replace_personnel_capability_overrides
from .personnel_page_editor import personnel_page_editor

SALT = "organization.permissions.v1"
DEPENDENCIES = {
    "aes.retail.sales.transactions.receipt_branch": "aes.retail.sales.transactions.view_branch",
    "aes.retail.sales.transactions.reprint": "aes.retail.sales.transactions.receipt_view",
    "aes.retail.sales.transactions.invoice_pdf": "aes.retail.sales.transactions.receipt_view",
    "aes.retail.sales.transactions.print_history": "aes.retail.sales.transactions.receipt_view",
    "aes.retail.customers.directory.discount": "aes.retail.customers.directory.update",
    "aes.retail.customers.directory.eligibility": "aes.retail.customers.directory.update",
    "aes.retail.suppliers.directory.link": "aes.retail.suppliers.directory.catalogue",
    "aes.retail.suppliers.directory.unlink": "aes.retail.suppliers.directory.catalogue",
    "aes.retail.sales.payment_proofs.approve": "aes.retail.sales.payment_proofs.view_image",
    "aes.retail.sales.payment_proofs.reject": "aes.retail.sales.payment_proofs.view_image",
    "aes.retail.catalog.products.update_cost": "aes.retail.catalog.products.view_cost",
    "aes.retail.inventory.counts.apply": "aes.retail.inventory.counts.update",
}


def application(module):
    if module.startswith("aes.retail.") or module == "aes.platform.dashboard":
        return "Store Management"
    return next((app.label for app in APPLICATIONS if module in app.modules), "Business Administration")


def capabilities():
    result = {}
    for cap in ResourceCapability.objects.select_related("resource", "action").order_by("pk"):
        contract = action_for(cap.resource.module_id, cap.resource.code, cap.action.code)
        if contract and page_for_action(contract.key):
            result[contract.key] = cap
    return result


def reviewed_actions():
    from apps.core import store_inventory, store_sales, store_purchasing, store_customers, store_expenses, store_promotions
    keys = set()
    if settings.ERP_CATALOG_PRODUCTS_PILOT_ENABLED:
        keys.update(f"{CATALOG}.products.{code}" for code in (
            "view", "create", "update", "view_cost", "update_cost", "activate", "deactivate"))
    if settings.ERP_INVENTORY_OVERVIEW_PILOT_ENABLED:
        keys.add(f"{INVENTORY}.stock.view")
    if store_inventory.enabled():
        keys.update(store_inventory.reviewed_keys())
    from apps.core import catalog_config
    if catalog_config.enabled():
        keys.update(c.key for c in catalog_config.variant_contracts())
        keys.update(c.key for c in catalog_config.tool_contracts())
        keys.update(c.key for c in catalog_config.CONFIG_ACTIONS)
    from apps.core import store_reports
    if store_reports.enabled():
        keys.update(contract.key for contract in store_reports.REPORT_ACTIONS)
    if store_promotions.enabled():
        keys.update(contract.key for contract in store_promotions.PROMOTION_ACTIONS)
    if store_expenses.enabled():
        keys.update(contract.key for contract in store_expenses.EXPENSE_ACTIONS)
    if store_customers.enabled():
        keys.update(contract.key for contract in store_customers.CUSTOMER_ACTIONS)
    if store_purchasing.enabled():
        keys.update(contract.key for contract in store_purchasing.PURCHASING_ACTIONS)
    if store_sales.enabled():
        keys.update(contract.key for contract in SALES_ACTIONS if contract not in HELD_ACTIONS)
    if store_pos.ready():
        keys.update(contract.key for contract in store_pos.POS_ACTIONS + HELD_ACTIONS)
    from apps.core import store_treasury, store_obligations
    # Finance actions already have reviewed runtime guards. Offer them for
    # explicit assignment only when their feature and exact page routes are ready.
    for provider, contracts in ((store_treasury, store_treasury.TREASURY_ACTIONS),
                                (store_obligations, store_obligations.OBLIGATION_ACTIONS)):
        if provider.enabled():
            for page_key in provider.PAGES:
                if provider.synchronized(page_key):
                    keys.update(c.key for c in contracts if page_for_action(c.key) == page_key)
    from apps.core import store_commerce
    if store_commerce.enabled() and store_commerce.synchronized():
        keys.update(contract.key for contract in (store_commerce.VIEW, store_commerce.REVIEW))
    from apps.core import store_fulfillment
    if store_commerce.enabled():
        for area, (_, contracts) in store_fulfillment.PAGES.items():
            if store_fulfillment.synchronized(area):
                keys.update(c.key for c in contracts)
    return keys


def make_rows(business, pages, caps, active, inherited, overrides, personal):
    from apps.core import store_reports
    snapshot = subscription_snapshot(business.pk)
    reviewed = reviewed_actions()
    statuses = {}
    rows = []
    for key, page in BY_KEY.items():
        if page.module not in statuses:
            statuses[page.module] = module_status(
                business_id=business.pk, key=page.module, snapshot=snapshot)
        status = statuses[page.module]
        reason = ""
        if pc.security_classification(key) == pc.PageSecurity.OWNER_CONTROLLED:
            reason = "Owner only"
        elif status.reason == "outside_plan":
            reason = "Upgrade required"
        elif key not in pages or pc.security_classification(key) == pc.PageSecurity.REVIEW_REQUIRED:
            reason = "Unavailable"
        actions = []
        for name in sorted(actions_for_page(key)):
            contract = ACTIONS[name]
            cap = caps.get(name)
            risk = ac.security_classification(name)
            selectable = bool(cap and cap.pk in active and risk in (
                ac.ActionSecurity.OPERATIONAL, ac.ActionSecurity.SENSITIVE)
                and name in reviewed)
            label = contract.label
            if page.module == store_reports.REPORTS and (
                    page.slug in store_reports.EXPENSE_SLUGS or page.slug == store_reports.PROFIT):
                label += " (requires View branch expenses)"
                sources = [(store_reports.store_expenses, store_reports.EXPENSES)]
                if page.slug == store_reports.PROFIT:
                    label += " (requires branch-wide Transactions and Sales returns)"
                    sources.append((store_reports.store_sales, store_reports.SALES))
                for provider, module in sources:
                    if not provider.enabled():
                        selectable = False
                    if module not in statuses:
                        statuses[module] = module_status(business_id=business.pk, key=module, snapshot=snapshot)
                    if statuses[module].reason == "outside_plan":
                        reason = "Upgrade required"
                        selectable = False
            if page.module == store_reports.REPORTS and (
                    page.slug in store_reports.INVENTORY_SLUGS or page.slug == store_reports.PROFIT):
                route, _ = store_reports.source_for(page.slug)
                source = store_reports.page_for_route(route).label
                requirement = "Export" if contract.action == "export" else "View"
                if page.slug in {"inventory-valuation", store_reports.PROFIT}:
                    requirement += " and View stock valuation"
                label += f" (requires {source} · {requirement})"
                if not store_reports.store_inventory.enabled():
                    selectable = False
                if "aes.retail.inventory" not in statuses:
                    statuses["aes.retail.inventory"] = module_status(
                        business_id=business.pk, key="aes.retail.inventory", snapshot=snapshot)
                if statuses["aes.retail.inventory"].reason == "outside_plan":
                    reason = "Upgrade required"
                    selectable = False
            if page.module == store_reports.REPORTS and page.slug in store_reports.PURCHASE_SOURCES:
                source = store_reports.page_for_route(store_reports.PURCHASE_SOURCES[page.slug])
                label += f" (requires {source.label} · View)"
                if not store_reports.store_purchasing.enabled():
                    selectable = False
                if source.module not in statuses:
                    statuses[source.module] = module_status(
                        business_id=business.pk, key=source.module, snapshot=snapshot)
                if statuses[source.module].reason == "outside_plan":
                    reason = "Upgrade required"
                    selectable = False
            if contract == store_pos.SELECT_CUSTOMER and not module_status(
                    business_id=business.pk, key="aes.retail.customers", snapshot=snapshot).ready:
                selectable = False
                label += " (requires Customers)"
            requires = DEPENDENCIES.get(name, "")
            if key == store_pos.PAGE:
                # Receiving assigned cash happens in the workspace, without a terminal lease.
                if contract.action == "collect_cash":
                    requires = f"{store_pos.POS}.terminal.receive_cash"
                elif contract != store_pos.OPEN and contract.action not in ("receive_cash", "branch_history"):
                    requires = store_pos.OPEN.key
            actions.append(dict(key=name, label=label, base=contract.action == "view" and key != store_pos.PAGE,
                                sensitive=risk == ac.ActionSecurity.SENSITIVE, available=selectable,
                                requires=requires))
        if not reason:
            if key == "dashboard.home":
                if not settings.PAGE_DASHBOARD_PILOT_ENABLED:
                    reason = "Awaiting activation"
            elif not actions:
                reason = "Coming soon"
            elif not any(a["available"] for a in actions) or any(
                    a["base"] and not a["available"] for a in actions):
                reason = "Awaiting activation"
        row = dict(key=key, label=page.label, app=application(page.module),
                   module="Overview" if key == "dashboard.home" else module_title(page.module),
                   actions=actions, reason=reason, sensitive=pc.security_classification(key) == pc.PageSecurity.SENSITIVE)
        for item in [row, *actions]:
            name = item["key"]
            item["inherited"] = name in inherited
            item["value"] = overrides.get(name, "inherit") if personal else (
                "allow" if name in inherited else "deny")
        rows.append(row)
    return sorted(rows, key=lambda r: (r["app"] != "Store Management", r["app"],
                                        r["module"] != "Overview", r["module"], r["label"]))


def state(actor, business_id, position_id, membership_id):
    if actor.is_staff or actor.is_superuser or not actor.is_active:
        raise PermissionDenied
    business = lock_owned_business(actor, business_id)
    if business.primary_owner_id != actor.pk:
        raise PermissionDenied
    common = dict(actor=actor, business_id=business_id)
    personal = membership_id is not None
    overrides, exceptions, assignments = {}, defaultdict(list), []
    if personal:
        model = personnel_page_editor(**common, membership_id=membership_id)
        from apps.accounts.models import BusinessEntityStaffMembership
        target = BusinessEntityStaffMembership.objects.get(pk=membership_id, business_entity=business)
        if validated_personnel_membership(target.user).pk != membership_id:
            raise PermissionDenied
        appointment = PersonnelPositionAssignment.objects.select_for_update().filter(
            membership=target, ended_at__isnull=True, position__business_entity=business,
            position__is_active=True).first() if model["position_title"] else None
        position = appointment.position if appointment else None
        if position:
            assignments = [(appointment.pk, position.pk)]
        overrides.update(target.page_overrides.values_list("page_id", "decision"))
    else:
        model = position_page_editor(**common, position_id=position_id)
        position = target = JobPosition.objects.get(pk=position_id, business_entity=business)
        assignments = list(PersonnelPositionAssignment.objects.filter(
            position=position, membership__business_entity=business, ended_at__isnull=True,
        ).order_by("pk").values_list("pk", "membership_id"))
    caps = capabilities()
    names = {cap.pk: key for key, cap in caps.items()}
    inherited = set()
    if position:
        inherited.update(position.page_grants.filter(is_allowed=True).values_list("page_id", flat=True))
        inherited.update(names[i] for i in position.capability_grants.filter(
            is_active=True).values_list("capability_id", flat=True) if i in names)
    active = editable_capabilities(business_id)
    previous = {}
    if personal:
        previous = dict(target.capability_overrides.values_list("capability_id", "decision"))
        overrides.update({names[i]: v for i, v in previous.items() if i in names})
    else:
        members = [m for _, m in assignments]
        for key, user, decision in PersonnelPageOverride.objects.filter(
                membership_id__in=members).values_list("page_id", "membership__user__username", "decision"):
            exceptions[key].append(f"{user} · page {decision}")
        for i, user, decision in PersonnelCapabilityOverride.objects.filter(
                membership_id__in=members).values_list("capability_id", "membership__user__username", "decision"):
            if i in names:
                exceptions[page_for_action(names[i])].append(f"{user} · {ACTIONS[names[i]].label} · {decision}")
    pages = set(model["expected_editable"])
    rows = make_rows(business, pages, caps, active, inherited, overrides, personal)
    for row in rows:
        row["exceptions"] = sorted(exceptions[row["key"]])
    data = [actor.pk, business_id, position_id, membership_id, assignments, rows, sorted(names.items()),
            sorted(pages), sorted(active), model["position_title"], model.get("user_name")]
    revision = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    return dict(business=business, target=target, model=model, personal=personal, caps=caps, active=active,
                previous=previous, rows=rows, count=len(assignments), revision=revision)


def allowed(item, decision):
    return decision == "allow" or (decision == "inherit" and item["inherited"])


def validate(rows, changes, personal):
    """Accept complete decisions for changed pages only. Never infer grants from omitted fields."""
    choices = ("allow", "deny", "inherit") if personal else ("allow", "deny")
    editable = {row["key"]: row for row in rows if not row["reason"]}
    if not isinstance(changes, dict) or not changes or not changes.keys() <= editable.keys():
        raise ValidationError("Choose available pages only.")
    result = {}
    for key, values in changes.items():
        row = editable[key]
        actions = [a for a in row["actions"] if a["available"]]
        if (not isinstance(values, dict) or set(values) != {key, *(a["key"] for a in actions)}
                or any(v not in choices for v in values.values())):
            raise ValidationError("Review the decisions on each changed page.")
        on = allowed(row, values[key])
        result[key] = values[key]
        for item in row["actions"]:
            name = item["key"]
            value = values.get(name, item["value"])
            if not on or not allowed(row, row["value"]) and not item["available"]:
                # Preserve individual denials. Remove dormant allows on explicit page removal.
                if value == "allow" or not personal:
                    result[name] = "inherit" if personal else "deny"
                else:
                    result[name] = value
                continue
            if not item["available"]:
                continue
            if item["base"] and not allowed(item, value):
                raise ValidationError("Page access requires its basic view action.")
            result[name] = value
        enabled = {a["key"] for a in actions if allowed(a, result[a["key"]])}
        if on and (any(a["key"] in enabled and a["requires"] and a["requires"] not in enabled for a in actions)
                   or actions and not enabled):
            raise ValidationError("Select the required actions or turn off this page.")
    return result


@transaction.atomic
def save(actor, ctx, changes):
    model, target = ctx["model"], ctx["target"]
    values = validate(ctx["rows"], changes, ctx["personal"])
    common = dict(actor=actor, business_id=ctx["business"].pk)
    page_args = dict(common, expected_editable=model["expected_editable"])
    ids = {ctx["caps"][k].pk: v for k, v in values.items() if k in ctx["caps"]}
    if ctx["personal"]:
        pages = dict(model["expected_overrides"])
        pages.update({k: v for k, v in values.items() if k in BY_KEY})
        replace_personnel_page_overrides(
            **page_args, membership_id=target.pk, expected_overrides=model["expected_overrides"],
            overrides={k: v for k, v in pages.items() if v != "inherit"})
        previous = {i: v for i, v in ctx["previous"].items() if i in ctx["active"]}
        desired = {**previous, **{i: v for i, v in ids.items() if i in ctx["active"]}}
        replace_personnel_capability_overrides(
            **common, membership_id=target.pk, expected_overrides=previous, expected_editable=ctx["active"],
            overrides={i: v for i, v in desired.items() if v != "inherit"})
        inactive = [i for i, v in ids.items() if i not in ctx["active"] and v == "inherit"
                    and ctx["previous"].get(i) == "allow"]
        if inactive:
            target.capability_overrides.filter(capability_id__in=inactive, decision="allow").delete()
            record(Action.PERMISSION_CHANGE, "organization", user=actor, instance=target,
                   old={"inactive_allows": inactive}, new={"inactive_allows": []},
                   message="Removed dormant employee action exceptions.")
    else:
        pages = set(model["expected_selected"])
        for key in changes:
            if values[key] == "allow":
                pages.add(key)
            else:
                pages.discard(key)
        replace_position_pages(**page_args, position_id=target.pk, page_keys=pages,
                               expected_selected=model["expected_selected"])
        previous = set(target.capability_grants.filter(is_active=True).values_list("capability_id", flat=True))
        desired = (previous - ids.keys()) | {i for i, v in ids.items() if v == "allow"}
        for i in sorted(previous ^ desired):
            set_position_capability(business_id=common["business_id"], position_id=target.pk,
                                    capability_id=i, is_active=i in desired)
        if previous != desired:
            record(Action.PERMISSION_CHANGE, "organization", user=actor, instance=target,
                   old={"capability_ids": sorted(previous)},
                   new={"business_entity_id": common["business_id"], "capability_ids": sorted(desired)},
                   message="Position actions updated with page access.")


def sources(ctx):
    positions = JobPosition.objects.filter(business_entity=ctx["business"], is_active=True).exclude(
        pk=ctx["target"].pk).order_by("title", "pk")
    source = {p.pk: {"label": p.title, "keys": []} for p in positions}
    names = {cap.pk: key for key, cap in ctx["caps"].items()}
    for i, key in JobPositionCapability.objects.filter(position_id__in=source, is_active=True).values_list(
            "position_id", "capability_id"):
        if key in names:
            source[i]["keys"].append(names[key])
    from .models import JobPositionPageAccess
    for i, key in JobPositionPageAccess.objects.filter(position_id__in=source, is_allowed=True).values_list(
            "position_id", "page_id"):
        source[i]["keys"].append(key)
    return list(source.values())


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def editor(request, business_id, position_id=None, membership_id=None):
    ctx = state(request.user, business_id, position_id, membership_id)
    if request.method == "POST":
        try:
            if any(len(request.POST.getlist(k)) != 1 for k in ("snapshot", "changes", "confirm")):
                raise ValidationError("Review your changes before saving.")
            if signing.loads(request.POST["snapshot"], salt=SALT, max_age=3600) != ctx["revision"]:
                raise ValidationError("Permissions changed since you opened this page. Review the latest settings.")
            if request.POST["confirm"] != "yes":
                raise ValidationError("Confirm the changes before saving.")
            save(request.user, ctx, json.loads(request.POST["changes"]))
        except (signing.BadSignature, ValueError, RecursionError):
            ctx["error"] = "The form expired or was invalid. Review the current permissions and try again."
        except ValidationError as exc:
            ctx["error"] = " ".join(exc.messages)
        else:
            messages.success(request, "Permissions saved.")
            return redirect(request.path)
    target = ctx["target"]
    ctx["history"] = AuditLog.objects.filter(
        module="organization", action=Action.PERMISSION_CHANGE, record_type=target._meta.label,
        record_id=str(target.pk)).order_by("-created_at", "-pk")[:8]
    ctx["snapshot"] = signing.dumps(ctx["revision"], salt=SALT)
    ctx["payload"] = dict(rows=ctx["rows"], personal=ctx["personal"],
                          sources=[] if ctx["personal"] else sources(ctx))
    return render(request, "organization/unified_permissions.html", ctx, status=400 if "error" in ctx else 200)

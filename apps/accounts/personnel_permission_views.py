from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from apps.core.decorators import access_required
from django.views.decorators.cache import never_cache
from apps.core.utils import listing_pagination
from .business_access import business_administration_role
from .operational_access import ACTIONS, available, edit_version, resolve
from .branch_permissions import appointment_for, branches_for, branch_review, decide
from .personnel_middleware import validated_personnel_membership
from .personnel import personnel_for_user
from .roles import MODULE_PERMISSIONS, PERMISSION_SECTIONS
from .staff_permissions import ELIGIBLE_CODES, replace_staff_overrides, editable_override_codes, role_defaults


@access_required()
@never_cache
@require_http_methods(["GET", "POST"])
def manage(request, pk):
    member = get_object_or_404(personnel_for_user(request.user), pk=pk)
    editable = editable_override_codes(request.user, member.business_entity)
    if member.restricted_login and member.is_active:
        eligible, _ = available(member.business_entity_id)
        editable = editable.intersection(eligible)
    else:
        editable = editable.intersection(dict(MODULE_PERMISSIONS))
    owner = business_administration_role(request.user, member.business_entity) == "owner"
    if not editable and (not owner or request.method != "GET"):
        raise PermissionDenied
    if member.lifecycle_status not in ("pending", "active"):
        raise PermissionDenied
    query = request.GET.copy()
    for key in list(query):
        if key not in ("q", "business", "position", "role", "status", "page", "per_page"):
            del query[key]
    destination = reverse("accounts:personnel_list")
    if query:
        destination += "?" + query.urlencode()
    current = dict(member.permission_overrides.values_list("code", "decision"))
    if request.method == "POST":
        try:
            action = request.POST.get("action")
            if action in ("approve", "revoke"):
                appointment = appointment_for(member)
                if appointment and appointment.position.access_policy:
                    raise PermissionDenied
                decide(request.user, member, request.POST)
                messages.success(request, "Branch approval saved." if action == "approve" else "Branch role revoked.")
                return redirect(request.get_full_path())
            if request.GET.get("branch") and request.GET["branch"] != str(member.user.store_id):
                raise PermissionDenied
            if action == "reset":
                desired = {code: decision for code, decision in current.items() if code not in editable}
            elif action == "save":
                desired = {code: decision for code, decision in current.items() if code not in editable}
                for code in editable:
                    values = request.POST.getlist(code)
                    if len(values) != 1 or values[0] not in ("inherit", "allow", "deny"):
                        raise ValidationError("Choose one valid decision for every permission.")
                    if values[0] != "inherit":
                        desired[code] = values[0]
            else:
                raise ValidationError("Invalid action.")
            replace_staff_overrides(actor=request.user, business_entity=member.business_entity,
                                    membership_id=member.pk, overrides=desired,
                                    expected_version=request.POST.get("version", ""), publish=True)
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(request, "Personnel permission configuration saved.")
            return redirect(destination if action == "reset" else request.get_full_path())
    context = summary(request, member, owner)
    state = context["state"]
    return render(request, "accounts/personnel_permissions.html", {
        **context, "destination": destination, "primary": member.user.store,
        "secondary": bool(context["branch"] and context["branch"].pk != member.user.store_id),
        "groups": permission_rows(member, current, editable, state), "decisions": ("inherit", "allow", "deny"),
        "read_only": not editable, "full_reset": editable == ELIGIBLE_CODES, "version": edit_version(member, current, request.user),
    })


def permission_rows(member, current, editable=(), state=None):
    defaults = state["inherited"] if state else (set() if member.restricted_login else role_defaults(member.role))
    labels = dict(MODULE_PERMISSIONS)
    groups = []
    sections = PERMISSION_SECTIONS
    if member.restricted_login and member.is_active:
        from apps.core.module_manifests import PLUGINS
        sections = {}
        eligible, _ = available(member.business_entity_id)
        for plugin in PLUGINS:
            for module in plugin.modules:
                prefix = f"{plugin.key}.{module.key}."
                sections[module.label] = [code for code, (key, _) in ACTIONS.items() if key.startswith(prefix) and (code in eligible or code in current)]
        labels = {code: label for code, (_, label) in ACTIONS.items()}
    for title, codes in sections.items():
        rows = []
        for code in codes:
            if member.restricted_login and member.is_active and code not in ACTIONS:
                continue
            if code not in ELIGIBLE_CODES:
                continue
            decision = current.get(code, "inherit")
            rows.append(dict(code=code, label=labels[code], connected=code in ACTIONS, default=code in defaults,
                             decision=decision, editable=code in editable,
                             configured=decision == "allow" or (decision == "inherit" and code in defaults)))
        if rows:
            groups.append({"label": title, "rows": rows})
    return groups


def summary(request, member, owner=False, *, default_branch_id=None):
    appointment = appointment_for(member)
    branches = list(branches_for(member))
    key = request.GET.get("branch")
    if key is None:
        branch = next((b for b in branches if b.pk == (default_branch_id or member.user.store_id)), branches[0] if branches else None)
    else:
        branch = next((b for b in branches if str(b.pk) == key), None)
        if not branch:
            raise PermissionDenied
    cards = branch_review(member, branch, appointment) if branch else []
    state = None
    if branch:
        try:
            state = resolve(member, branch)
        except PermissionDenied:
            pass
    return dict(member=member, appointment=appointment, branches=branches, branch=branch, state=state,
                cards=cards, reads=state["reads"] if state else {}, owner=owner)


@access_required()
@never_cache
@require_http_methods(["GET"])
def my_permissions(request):
    from apps.core.reviewed_branch_reads import reviewed_branch_reads
    from apps.stores.business_workspace_session import current_workspace

    member = validated_personnel_membership(request.user)
    reviewed = reviewed_branch_reads()
    workspace = current_workspace(request.user, request.session) if reviewed else None
    default_branch_id = (
        workspace.branch_id
        if workspace is not None and workspace.business_id == member.business_entity_id
        else None
    )
    context = summary(request, member, default_branch_id=default_branch_id)
    context.pop("cards")
    if context["branch"] and context["branch"].pk == member.user.store_id:
        context["primary_tools"] = getattr(request, "operational_access", ())
    context["reads"] = {
        module: label for module, label in context["reads"].items()
        if module not in reviewed
    }
    context["reviewed_tools"] = []
    branch = context["branch"]
    if reviewed and branch:
        if (
            workspace is None or workspace.branch_id != branch.pk
            or workspace.business_id != member.business_entity_id
        ):
            context["select_operational_branch"] = True
        else:
            context["reviewed_tools"] = [
                {"label": label, "href": reverse(route)}
                for route, label, visible in reviewed.values()
                if visible(request.user, workspace)
            ]
    return render(request, "accounts/my_permissions.html", context)


@access_required()
@never_cache
@require_http_methods(["GET"])
def branch_records(request, module):
    member = validated_personnel_membership(request.user)

    from apps.core.reviewed_branch_reads import reviewed_branch_reads
    from apps.stores.business_workspace_session import current_workspace

    reviewed = reviewed_branch_reads().get(module)
    if reviewed is not None:
        # Old bookmarks do not confer any access. Only redirect in the exact
        # explicit workspace, using the new resolver, never legacy read grants.
        route, _, visible = reviewed
        workspace = current_workspace(request.user, request.session)
        if (
            workspace is None or workspace.branch_id is None
            or workspace.business_id != member.business_entity_id
            or request.GET.getlist("branch") != [str(workspace.branch_id)]
            or not visible(request.user, workspace)
        ):
            raise PermissionDenied("Select the authorized operational branch and page.")
        return redirect(route)

    from apps.catalog.models import ProductVariant
    from apps.inventory.models import StockLevel
    from apps.sales.models import Sale

    context = summary(request, member)
    branch = context["branch"]
    if not request.GET.get("branch") or module not in context["reads"]:
        raise PermissionDenied
    live = context["state"]["live"]
    if module == "sales":
        rows = Sale.objects.filter(store=branch, warehouse__store=branch).values(
            "number", "created_at", "status", "total").order_by("-created_at", "-pk")
    elif module == "inventory":
        rows = StockLevel.objects.filter(warehouse__store=branch, warehouse__is_active=True).values(
            "variant__sku", "variant__product__name", "warehouse__name", "quantity").order_by("variant__sku", "pk")
    elif module == "catalog":
        extra = ["cost_price"] if "view_cost_price" in live else []
        rows = ProductVariant.objects.filter(
            stock_levels__warehouse__store=branch, stock_levels__warehouse__is_active=True, is_active=True,
        ).values("sku", "product__name", "name", "selling_price", *extra).distinct().order_by("sku")
    else:
        from .branch_operations import listing
        return listing(request, branch, module, live)
    return render(request, "accounts/branch_records.html", {
        "live": live,
        **listing_pagination(request, rows), "branch": branch, "module": module,
    })


@access_required()
@never_cache
@require_http_methods(["GET", "POST"])
def staff_expense(request, pk=None):
    from apps.core import store_expenses
    if store_expenses.enabled():
        raise PermissionDenied("Use the expense page in your selected branch.")
    from .branch_operations import expense
    context = summary(request, validated_personnel_membership(request.user))
    if not request.GET.get("branch") or "expenses" not in context["reads"]:
        raise PermissionDenied
    return expense(request, context["branch"], context["state"]["live"], pk)


@access_required()
@never_cache
@require_http_methods(["GET", "POST"])
def staff_stock(request, operation):
    from .branch_operations import stock_operation
    context = summary(request, validated_personnel_membership(request.user))
    if not request.GET.get("branch") or "inventory" not in context["reads"]:
        raise PermissionDenied
    return stock_operation(request, context["branch"], context["state"]["live"], operation)


@access_required()
@never_cache
@require_http_methods(["GET", "POST"])
def staff_order(request, pk):
    from .branch_operations import order
    context = summary(request, validated_personnel_membership(request.user))
    if not request.GET.get("branch") or "purchases" not in context["reads"]:
        raise PermissionDenied
    return order(request, context["branch"], context["state"]["live"], pk)

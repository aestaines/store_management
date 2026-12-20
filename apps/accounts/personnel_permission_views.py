from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from apps.core.decorators import access_required
from django.views.decorators.cache import never_cache
from apps.core.utils import listing_pagination
from .business_access import business_administration_role
from .cashier_access import apply_review, review
from .branch_permissions import appointment_for, branches_for, branch_review, decide, live_reads
from .personnel_middleware import validated_personnel_membership
from .personnel import personnel_for_user
from .roles import MODULE_PERMISSIONS, PERMISSION_SECTIONS
from .staff_permissions import ELIGIBLE_CODES, replace_staff_overrides, editable_override_codes, configuration_version, role_defaults


@access_required()
@never_cache
@require_http_methods(["GET", "POST"])
def manage(request, pk):
    member = get_object_or_404(personnel_for_user(request.user), pk=pk)
    editable = editable_override_codes(request.user, member.business_entity)
    if not editable:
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
            if action in ("apply_cashier", "revoke_cashier"):
                apply_review(request.user, member, request.POST.get("cashier_review"), action == "revoke_cashier")
                messages.success(request, "Cashier access updated. Check the live status for each action.")
                return redirect(request.get_full_path())
            if action in ("approve", "revoke"):
                decide(request.user, member, request.POST)
                messages.success(request, "Branch approval saved." if action == "approve" else "Branch role revoked.")
                return redirect(request.get_full_path())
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
                                    expected_version=request.POST.get('version', ''))
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(request, "Personnel permission configuration saved.")
            return redirect(destination if action == "reset" else request.get_full_path())
    owner = business_administration_role(request.user, member.business_entity) == "owner"
    return render(request, "accounts/personnel_permissions.html", {
        **summary(request, member, owner), "destination": destination,
        "groups": permission_rows(member, current, editable), "decisions": ("inherit", "allow", "deny"),
        "full_reset": editable == ELIGIBLE_CODES, "version": configuration_version(member.role, current),
    })


def permission_rows(member, current, editable=()):
    defaults = role_defaults(member.role)
    labels = dict(MODULE_PERMISSIONS)
    groups = []
    for title, codes in PERMISSION_SECTIONS.items():
        rows = []
        for code in codes:
            if code not in ELIGIBLE_CODES:
                continue
            decision = current.get(code, "inherit")
            rows.append(dict(code=code, label=labels[code], default=code in defaults,
                             decision=decision, editable=code in editable,
                             configured=decision == "allow" or (decision == "inherit" and code in defaults)))
        if rows:
            groups.append({"label": title, "rows": rows})
    return groups


def summary(request, member, owner=False):
    appointment = appointment_for(member)
    branches = list(branches_for(member))
    key = request.GET.get("branch")
    if key is None:
        branch = next((b for b in branches if b.pk == member.user.store_id), branches[0] if branches else None)
    else:
        branch = next((b for b in branches if str(b.pk) == key), None)
        if not branch:
            raise PermissionDenied
    cards = branch_review(member, branch, appointment) if branch else []
    reads = live_reads(member, branch, cards) if branch else {}
    cashier = None
    if owner and branch and branch.pk == member.user.store_id and member.restricted_login and member.is_active:
        try:
            cashier = review(member)
        except PermissionDenied:
            pass
    return dict(member=member, appointment=appointment, branches=branches, branch=branch, cashier=cashier,
                cards=cards, reads=reads, owner=owner)


@access_required()
@never_cache
@require_http_methods(["GET"])
def my_permissions(request):
    member = validated_personnel_membership(request.user)
    context = summary(request, member)
    context.pop("cards")
    if context["branch"] and context["branch"].pk == member.user.store_id:
        context["cashier_tools"] = getattr(request, "cashier_access", ())
    return render(request, "accounts/my_permissions.html", context)


@access_required()
@never_cache
@require_http_methods(["GET"])
def branch_records(request, module):
    from apps.catalog.models import ProductVariant
    from apps.inventory.models import StockLevel
    from apps.sales.models import Sale

    member = validated_personnel_membership(request.user)
    context = summary(request, member)
    branch = context["branch"]
    if not request.GET.get("branch") or module not in context["reads"]:
        raise PermissionDenied
    if module == "sales":
        rows = Sale.objects.filter(store=branch, warehouse__store=branch).values(
            "number", "created_at", "status", "total").order_by("-created_at", "-pk")
    elif module == "inventory":
        rows = StockLevel.objects.filter(warehouse__store=branch, warehouse__is_active=True).values(
            "variant__sku", "variant__product__name", "warehouse__name", "quantity").order_by("variant__sku", "pk")
    elif module == "catalog":
        rows = ProductVariant.objects.filter(
            stock_levels__warehouse__store=branch, stock_levels__warehouse__is_active=True, is_active=True,
        ).values("sku", "product__name", "name", "selling_price").distinct().order_by("sku")
    else:
        raise PermissionDenied
    return render(request, "accounts/branch_records.html", {
        **listing_pagination(request, rows), "branch": branch, "module": module,
    })

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from apps.core.decorators import access_required
from .business_access import can_manage_business_administrators
from .personnel import personnel_for_user
from .roles import MODULE_PERMISSIONS, ROLE_PERMISSIONS
from .staff_permissions import ELIGIBLE_CODES, replace_staff_overrides, editable_override_codes, configuration_version


@access_required()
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
            return redirect(destination)
    from apps.organization.models import PersonnelPositionAssignment
    from apps.core.functional_roles import suggested_roles
    appointment = PersonnelPositionAssignment.objects.filter(
        membership=member, ended_at__isnull=True, position__is_active=True,
        position__business_entity=member.business_entity,
    ).select_related("position").first()
    suggestions = ()
    if (appointment and member.user.store_id and member.is_active and not request.user.is_superuser
            and member.business_entity.primary_owner_id == request.user.pk):
        suggestions = suggested_roles(actor=request.user, business_id=member.business_entity_id,
                                      member_id=member.pk, branch_id=member.user.store_id)
    defaults = ROLE_PERMISSIONS.get(member.role, ())
    rows = [{"code": code, "label": label, "default": code in defaults,
             "decision": current.get(code, "inherit"), "editable": code in editable}
            for code, label in MODULE_PERMISSIONS if code in ELIGIBLE_CODES]
    categories = [
        ("Dashboard and reports", ("view_dashboard", "view_reports", "view_financial_reports")),
        ("Sales and customers", ("use_pos", "apply_discounts", "manage_customers", "view_sales", "manage_sales_returns", "verify_payment_proofs")),
        ("Catalog and inventory", ("view_products", "manage_products", "view_cost_price", "view_inventory", "manage_inventory")),
        ("Purchasing and expenses", ("receive_stock", "manage_suppliers", "manage_purchases", "approve_purchases", "manage_expenses")),
    ]
    groups = [{"label": label, "rows": [row for row in rows if row["code"] in codes]}
              for label, codes in categories]
    remaining = [row for row in rows if not any(row["code"] in codes for _, codes in categories)]
    if remaining:
        groups.append({"label": "Other permissions", "rows": remaining})
    return render(request, "accounts/personnel_permissions.html",
                  {"member": member, "appointment": appointment, "suggestions": suggestions, "groups": groups, "destination": destination, "full_reset": editable == ELIGIBLE_CODES, "version": configuration_version(member.role, current)})

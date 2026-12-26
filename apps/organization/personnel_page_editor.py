"""Read model for individual page exceptions, not effective authorization."""
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q

from apps.accounts.business_access import business_administration_role
from apps.accounts.models import BusinessEntityStaffMembership
from apps.core.models import RegisteredPage
from .models import PersonnelPositionAssignment
from .page_assignments import editable_pages, lock_owned_business


@transaction.atomic
def personnel_page_editor(*, actor, business_id, membership_id):
    business = lock_owned_business(actor, business_id)
    member = BusinessEntityStaffMembership.objects.select_for_update().filter(
        pk=membership_id, business_entity=business, is_active=True,
        lifecycle_status="active", user__is_active=True,
        user__is_superuser=False, user__is_staff=False,
    ).first()
    if member is None or business_administration_role(member.user, business) is not None:
        raise PermissionDenied("Choose active operational personnel in this business.")
    if member.user.groups.exists() or member.user.user_permissions.exists():
        raise PermissionDenied("Resolve legacy global permissions before assigning exceptions.")
    editable = editable_pages(business.pk)
    previous = dict(member.page_overrides.values_list("page_id", "decision"))
    appointments = list(PersonnelPositionAssignment.objects.filter(
        membership=member, ended_at__isnull=True, position__is_active=True,
        position__business_entity=business,
    ).filter(Q(unit__isnull=True) | Q(unit__business_entity=business, unit__is_active=True))[:2])
    position = appointments[0].position if len(appointments) == 1 else None
    inherited = set(position.page_grants.filter(is_allowed=True).values_list("page_id", flat=True)) if position else set()
    groups = {}
    for page in RegisteredPage.objects.filter(pk__in=editable).order_by("module_id", "label", "pk"):
        groups.setdefault(page.module_id, []).append({
            "key": page.pk, "label": page.label,
            "decision": previous.get(page.pk, "inherit"),
            "inherited": page.pk in inherited if position else None,
        })
    return {
        "membership_id": member.pk,
        "business_name": business.registered_name,
        "legacy_override_count": member.permission_overrides.count(),
        "user_name": member.user.get_full_name() or member.user.get_username(),
        "position_title": position.title if position else None,
        "groups": [{"module": key, "pages": pages} for key, pages in groups.items()],
        "expected_editable": sorted(editable),
        "expected_overrides": {key: value for key, value in previous.items() if key in editable},
        "hidden_grant_count": len(set(previous) - editable),
    }

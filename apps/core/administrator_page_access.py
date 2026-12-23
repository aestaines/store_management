"""Shadow-mode administrator page configuration; no live enforcement."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.accounts.models import BusinessEntityMembership
from apps.audit_logs.services import Action, record
from apps.organization.page_assignments import editable_pages, lock_owned_business
from .models import AdministratorPageGrant

# Start with the dashboard pilot only. Expand after each page's scope review.
DELEGABLE_PAGES = frozenset({"dashboard.home"})


@transaction.atomic
def replace_administrator_pages(*, actor, business_id, membership_id, page_keys,
                                expected_selected, expected_editable):
    business = lock_owned_business(actor, business_id)
    member = BusinessEntityMembership.objects.select_for_update().filter(
        pk=membership_id, business_entity=business, is_active=True,
        role=BusinessEntityMembership.Role.ADMINISTRATOR,
        user__is_active=True, user__is_superuser=False, user__is_staff=False,
    ).exclude(user_id=business.primary_owner_id).first()
    if member is None:
        raise PermissionDenied("Choose an active delegated administrator in this business.")
    editable = editable_pages(business.pk) & DELEGABLE_PAGES
    requested = set(page_keys)
    previous = set(member.page_grants.values_list("page_id", flat=True))
    if not requested <= editable:
        raise PermissionDenied("A requested page is unavailable or not delegable.")
    if set(expected_editable) != editable or set(expected_selected) != previous & editable:
        raise ValidationError("Page access changed. Reload and review before saving.")
    desired = (previous - editable) | requested
    member.page_grants.filter(page_id__in=previous - desired).delete()
    for key in sorted(desired - previous):
        AdministratorPageGrant.objects.create(membership=member, page_id=key)
    if previous != desired:
        record(Action.PERMISSION_CHANGE, "accounts", user=actor, instance=member,
               old={"page_keys": sorted(previous)},
               new={"business_entity_id": business.pk, "page_keys": sorted(desired)},
               message="Administrator page access replaced.")
    return member

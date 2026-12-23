"""Read model for delegated administrator page configuration."""
from django.core.exceptions import PermissionDenied
from django.db import transaction

from apps.accounts.models import BusinessEntityMembership
from apps.organization.page_assignments import editable_pages, lock_owned_business
from .administrator_page_access import DELEGABLE_PAGES
from .models import RegisteredPage


@transaction.atomic
def administrator_page_editor(*, actor, business_id, membership_id):
    business = lock_owned_business(actor, business_id)
    member = BusinessEntityMembership.objects.select_for_update().filter(
        pk=membership_id, business_entity=business, is_active=True,
        role=BusinessEntityMembership.Role.ADMINISTRATOR,
        user__is_active=True, user__is_superuser=False, user__is_staff=False,
    ).exclude(user_id=business.primary_owner_id).first()
    if member is None:
        raise PermissionDenied("Choose an active delegated administrator in this business.")
    editable = editable_pages(business.pk) & DELEGABLE_PAGES
    selected = set(member.page_grants.values_list("page_id", flat=True))
    groups = {}
    for page in RegisteredPage.objects.filter(pk__in=editable).order_by("module_id", "label", "pk"):
        groups.setdefault(page.module_id, []).append({
            "key": page.pk, "label": page.label, "selected": page.pk in selected,
        })
    return {
        "membership_id": member.pk,
        "administrator_name": member.user.get_full_name() or member.user.get_username(),
        "groups": [{"module": key, "pages": pages} for key, pages in groups.items()],
        "expected_editable": sorted(editable),
        "expected_selected": sorted(selected & editable),
        "hidden_grant_count": len(selected - editable),
    }

"""Read model for the unified position page editor; no live permission changes."""
from django.core.exceptions import PermissionDenied
from django.db import transaction

from apps.core.models import RegisteredPage
from .models import JobPosition
from .page_assignments import editable_pages, lock_owned_business


@transaction.atomic
def position_page_editor(*, actor, business_id, position_id):
    business = lock_owned_business(actor, business_id)
    position = JobPosition.objects.select_for_update().filter(
        pk=position_id, business_entity=business, is_active=True,
    ).first()
    if position is None:
        raise PermissionDenied("Choose an active position in this business.")
    editable = editable_pages(business.pk)
    selected = set(position.page_grants.filter(is_allowed=True).values_list("page_id", flat=True))
    groups = {}
    for page in RegisteredPage.objects.filter(pk__in=editable).order_by("module_id", "label", "pk"):
        groups.setdefault(page.module_id, []).append({
            "key": page.pk, "label": page.label, "selected": page.pk in selected,
        })
    return {
        "position_id": position.pk,
        "position_title": position.title,
        "groups": [{"module": key, "pages": pages} for key, pages in groups.items()],
        "expected_editable": sorted(editable),
        "expected_selected": sorted(selected & editable),
        "hidden_grant_count": len(selected - editable),
    }

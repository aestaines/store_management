"""Page grant configuration only; never an effective authorization decision."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.accounts.business_access import business_administration_role
from apps.audit_logs.services import Action, record
from apps.core.entitlements import module_status, subscription_snapshot
from apps.core.models import RegisteredPage
from apps.core.page_registry import BY_KEY
from apps.stores.models import BusinessEntity
from .models import JobPosition, JobPositionPageAccess


def lock_owned_business(actor, business_id):
    business = BusinessEntity.objects.select_for_update().filter(pk=business_id, is_active=True).first()
    if business is None or business_administration_role(actor, business) != "owner":
        raise PermissionDenied("Only the primary business owner may configure page access.")
    return business


def editable_pages(business_id):
    snapshot = subscription_snapshot(business_id)
    return {
        page.pk for page in RegisteredPage.objects.filter(is_active=True)
        if page.pk in BY_KEY
        and BY_KEY[page.pk].module == page.module_id
        and module_status(business_id=business_id, key=page.module_id, snapshot=snapshot).entitled
    }


@transaction.atomic
def replace_position_pages(*, actor, business_id, position_id, page_keys,
                           expected_selected, expected_editable):
    business = lock_owned_business(actor, business_id)
    position = JobPosition.objects.select_for_update().filter(
        pk=position_id, business_entity=business, is_active=True,
    ).first()
    if position is None:
        raise ValidationError("Choose an active position in this business.")
    editable = editable_pages(business.pk)
    requested = set(page_keys)
    previous = set(position.page_grants.filter(is_allowed=True).values_list("page_id", flat=True))
    if not requested <= editable:
        raise PermissionDenied("A requested page is unavailable to this business.")
    if set(expected_editable) != editable or set(expected_selected) != previous & editable:
        raise ValidationError("Page access changed. Reload and review before saving.")
    desired = (previous - editable) | requested
    for key in sorted(previous - desired):
        JobPositionPageAccess.objects.filter(position=position, page_id=key).update(is_allowed=False)
    for key in sorted(desired - previous):
        JobPositionPageAccess.objects.update_or_create(
            position=position, page_id=key, defaults={"is_allowed": True},
        )
    if previous != desired:
        record(Action.PERMISSION_CHANGE, "organization", user=actor, instance=position,
               old={"page_keys": sorted(previous)},
               new={"business_entity_id": business.pk, "page_keys": sorted(desired)},
               message="Job position page access replaced.")
    return position


@transaction.atomic
def replace_personnel_page_overrides(*, actor, business_id, membership_id,
                                     overrides, expected_overrides, expected_editable):
    """Replace visible exceptions; omitted keys inherit the position policy."""
    from apps.accounts.models import BusinessEntityStaffMembership
    from .models import PersonnelPageOverride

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
    from apps.accounts.personnel_middleware import validated_personnel_membership
    validated = validated_personnel_membership(member.user)
    if validated.pk != member.pk:
        raise PermissionDenied("Invalid personnel scope.")
    editable = editable_pages(business.pk)
    requested = dict(overrides)
    if not set(requested) <= editable:
        raise PermissionDenied("A requested page is unavailable to this business.")
    if any(value not in PersonnelPageOverride.Decision.values for value in requested.values()):
        raise ValidationError("Choose allow or deny; omit inherited pages.")
    previous = dict(member.page_overrides.values_list("page_id", "decision"))
    visible = {key: value for key, value in previous.items() if key in editable}
    if set(expected_editable) != editable or dict(expected_overrides) != visible:
        raise ValidationError("Page exceptions changed. Reload and review before saving.")
    desired = {key: value for key, value in previous.items() if key not in editable}
    desired.update(requested)
    member.page_overrides.filter(page_id__in=set(previous) - set(desired)).delete()
    for key, value in sorted(desired.items()):
        if previous.get(key) != value:
            PersonnelPageOverride.objects.update_or_create(
                membership=member, page_id=key, defaults={"decision": value},
            )
    if previous != desired:
        record(Action.PERMISSION_CHANGE, "organization", user=actor, instance=member,
               old={"page_overrides": previous},
               new={"business_entity_id": business.pk, "page_overrides": desired},
               message="Personnel page exceptions replaced.")
    return member

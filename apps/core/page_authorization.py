"""Shadow authorization: not wired to production views or navigation."""
from django.core.exceptions import PermissionDenied
from django.db.models import Q

from apps.accounts.business_access import business_administration_role
from apps.accounts.models import User, UserStoreAssignment
from apps.accounts.personnel_middleware import validated_personnel_membership
from apps.organization.models import PersonnelPositionAssignment
from apps.stores.models import BusinessEntity, Store
from .effective_permissions import GrantDecision
from .entitlements import module_status
from .models import AdministratorPageGrant, RegisteredPage
from .administrator_page_access import DELEGABLE_PAGES
from .page_registry import BY_KEY
from .authorization_scope import valid_scope_id
from .page_security_policy import PageSecurity, security_classification


def resolve_page_access(*, actor, business_id, page_key, branch_id=None):
    """Evaluate a tenant page grant; callers must still enforce object/workflow scope.

    Branch identifiers must originate from trusted context. No legacy fallback.
    Administrative delegation is limited to reviewed pilot pages.
    """
    if not business_id or not getattr(actor, "is_authenticated", False):
        return GrantDecision(False, "missing_scope_or_actor")
    if not valid_scope_id(business_id):
        return GrantDecision(False, "invalid_business_scope")
    if branch_id is not None and not valid_scope_id(branch_id):
        return GrantDecision(False, "invalid_branch_scope")
    if not isinstance(page_key, str):
        return GrantDecision(False, "unavailable_page")
    current = User.objects.filter(
        pk=actor.pk,
        is_active=True,
        is_superuser=False,
        is_staff=False,
    ).first()
    if current is None:
        return GrantDecision(False, "inactive_or_platform")
    if not BusinessEntity.objects.filter(pk=business_id, is_active=True).exists():
        return GrantDecision(False, "inactive_business")
    definition = BY_KEY.get(page_key)
    if definition is None or not RegisteredPage.objects.filter(
        pk=page_key, module_id=definition.module, is_active=True,
        module__available=True, module__enabled=True,
    ).exists():
        return GrantDecision(False, "unavailable_page")
    role = business_administration_role(current, business_id)
    if role not in (None, "owner", "administrator"):
        return GrantDecision(False, "unsupported_administration")
    classification = security_classification(page_key)
    if classification == PageSecurity.REVIEW_REQUIRED:
        return GrantDecision(False, "page_requires_review")
    if classification == PageSecurity.OWNER_CONTROLLED and role != "owner":
        return GrantDecision(False, "owner_controlled_page")
    if branch_id is not None:
        if not Store.objects.filter(pk=branch_id, business_entity_id=business_id, is_active=True).exists():
            return GrantDecision(False, "invalid_branch")
        if role != "owner" and not UserStoreAssignment.objects.filter(
            user=current, store_id=branch_id, is_active=True,
        ).exists():
            return GrantDecision(False, "branch_not_assigned")
    status = module_status(business_id=business_id, key=definition.module,
                           branch_id=branch_id, operator_id=current.pk)
    if not status.entitled:
        return GrantDecision(False, status.reason)
    if not status.ready:
        return GrantDecision(False, "setup_incomplete")
    if role == "owner":
        return GrantDecision(True, "owner_page")
    if role == "administrator":
        if page_key not in DELEGABLE_PAGES or current.is_staff:
            return GrantDecision(False, "nondelegable_page")
        allowed = AdministratorPageGrant.objects.filter(
            membership__business_entity_id=business_id,
            membership__user=current, membership__is_active=True,
            membership__role="administrator", page_id=page_key,
        ).exists()
        return GrantDecision(allowed, "administrator_grant" if allowed else "no_page_grant")
    try:
        member = validated_personnel_membership(current)
    except PermissionDenied:
        return GrantDecision(False, "invalid_personnel_scope")
    if member is None or member.business_entity_id != business_id:
        return GrantDecision(False, "invalid_personnel_scope")
    appointments = list(PersonnelPositionAssignment.objects.filter(
        membership=member, ended_at__isnull=True, position__is_active=True,
        position__business_entity_id=business_id,
    ).filter(Q(unit__isnull=True) | Q(unit__business_entity_id=business_id, unit__is_active=True))[:2])
    if len(appointments) != 1:
        return GrantDecision(False, "invalid_position")
    override = member.page_overrides.filter(page_id=page_key).values_list("decision", flat=True).first()
    if override is not None:
        return GrantDecision(override == "allow", "individual_" + override)
    allowed = appointments[0].position.page_grants.filter(page_id=page_key, is_allowed=True).exists()
    return GrantDecision(allowed, "position_grant" if allowed else "no_page_grant")

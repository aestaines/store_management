"""Tenant membership selectors and ownership administration services."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Exists, F, Q, QuerySet

from apps.audit_logs.services import Action, record
from apps.stores.models import BusinessEntity

from .models import BusinessEntityMembership, User


def business_entities_for_user(user) -> QuerySet:
    """Return businesses the user is explicitly authorized to administer."""
    entities = BusinessEntity.objects.filter(is_active=True)
    if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return entities.none()
    if getattr(user, "is_superuser", False):
        return entities.filter(Exists(User.objects.filter(pk=user.pk, is_active=True, is_superuser=True)))
    memberships = _administrative_memberships(user)
    return entities.filter(pk__in=memberships.values("business_entity_id"))


def _administrative_memberships(user):
    """An owner row is valid only while the business still names that owner."""
    roles = BusinessEntityMembership.Role
    return BusinessEntityMembership.objects.filter(
        Q(role=roles.ADMINISTRATOR)
        | Q(role=roles.OWNER, business_entity__primary_owner_id=F("user_id")),
        user_id=user.pk, user__is_active=True, is_active=True,
        business_entity__is_active=True,
    )


def can_administer_business_entity(user, business_entity) -> bool:
    """Check tenant administration independently of branch assignments."""
    return business_administration_role(user, business_entity) is not None


def business_administration_role(user, business_entity):
    """Resolve authority for one tenant, never from global Django groups."""
    entity_id = getattr(business_entity, "pk", business_entity)
    if not entity_id or not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return None
    if user.is_superuser:
        if business_entities_for_user(user).filter(pk=entity_id).exists():
            return "platform"
        return None
    return _administrative_memberships(user).filter(
        business_entity_id=entity_id,
    ).values_list("role", flat=True).first()


def can_manage_business_administrators(user, business_entity):
    """Delegated administrators cannot grant or revoke administrative authority."""
    return business_administration_role(user, business_entity) in ("platform", "owner")


def _require_actor(actor, business_entity):
    if not getattr(actor, "is_authenticated", False):
        raise PermissionDenied("Sign in before managing a business.")
    if not can_administer_business_entity(actor, business_entity):
        raise PermissionDenied("You are not authorized to administer this business.")


@transaction.atomic
def claim_existing_business_entity(*, actor, business_entity, owner):
    """Explicitly claim an unowned legacy business for an active user.

    Only an active platform superuser may perform this recovery/onboarding
    action. Ownership is never inferred from a legacy Store Owner role,
    User.store value, or branch assignment.
    """
    if (
        not getattr(actor, "is_authenticated", False)
        or not getattr(actor, "is_active", False)
        or not getattr(actor, "is_superuser", False)
    ):
        raise PermissionDenied("Only an active platform Super Administrator may claim an existing business.")

    if not getattr(owner, "pk", None) or not getattr(owner, "is_active", False):
        raise ValidationError("Choose an active, saved user as the business owner.")

    entity_id = getattr(business_entity, "pk", business_entity)
    if not entity_id:
        raise ValidationError("Choose an existing business entity.")

    locked_entity = (
        BusinessEntity.objects.select_for_update()
        .filter(pk=entity_id, is_active=True)
        .first()
    )
    if locked_entity is None:
        raise ValidationError("The selected business does not exist or is inactive.")
    if locked_entity.primary_owner_id is not None:
        raise ValidationError("This business already has a primary owner.")

    # The primary_owner FK is authoritative. An OWNER membership without that
    # FK indicates inconsistent legacy/manual data and must not be overwritten.
    if BusinessEntityMembership.objects.filter(
        business_entity=locked_entity,
        role=BusinessEntityMembership.Role.OWNER,
    ).exists():
        raise ValidationError("This business has an owner membership but no primary owner; resolve the inconsistency first.")

    existing = BusinessEntityMembership.objects.select_for_update().filter(
        business_entity=locked_entity,
        user=owner,
    ).first()

    if existing is not None:
        _clear_delegated_grants(
            actor=actor,
            membership=existing,
            reason="Historical delegated grants cleared on business ownership claim.",
        )

    membership, created = BusinessEntityMembership.objects.update_or_create(
        business_entity=locked_entity,
        user=owner,
        defaults={
            "role": BusinessEntityMembership.Role.OWNER,
            "is_active": True,
        },
    )
    locked_entity.primary_owner = owner
    locked_entity.save(update_fields=["primary_owner", "updated_at"])

    record(
        Action.UPDATE,
        "stores",
        user=actor,
        instance=locked_entity,
        old={"primary_owner_id": None},
        new={"primary_owner_id": owner.pk, "primary_owner": owner.get_username()},
        message="Existing business explicitly claimed and assigned to its primary owner.",
    )
    record(
        Action.CREATE if created else Action.UPDATE,
        "accounts",
        user=actor,
        instance=membership,
        new={
            "business_entity_id": locked_entity.pk,
            "user_id": owner.pk,
            "role": membership.role,
            "is_active": membership.is_active,
        },
        message="Primary-owner membership established for an existing business.",
    )
    return locked_entity


@transaction.atomic
def create_business_entity(*, owner, **entity_fields):
    """Create a tenant and its primary-owner membership as one transaction."""
    if not getattr(owner, "pk", None) or not getattr(owner, "is_authenticated", False):
        raise ValidationError("A saved, authenticated user is required as the business owner.")
    if not getattr(owner, "is_active", False):
        raise ValidationError("An inactive user cannot own a business.")

    entity = BusinessEntity.objects.create(primary_owner=owner, **entity_fields)
    BusinessEntityMembership.objects.create(
        business_entity=entity,
        user=owner,
        role=BusinessEntityMembership.Role.OWNER,
        is_active=True,
    )
    record(
        Action.CREATE,
        "stores",
        user=owner,
        instance=entity,
        new={"primary_owner_id": owner.pk, "primary_owner": owner.get_username()},
        message="Business entity created with its primary owner.",
    )
    return entity


@transaction.atomic
def add_business_administrator(*, actor, business_entity, user):
    """Add or reactivate an administrator without changing the primary owner."""
    locked_entity = BusinessEntity.objects.select_for_update().filter(
        pk=getattr(business_entity, "pk", business_entity),
        is_active=True,
    ).first()
    if locked_entity is None:
        raise ValidationError("The selected business does not exist or is inactive.")
    _require_actor(actor, locked_entity)
    if not actor.is_superuser and locked_entity.primary_owner_id != actor.pk:
        raise PermissionDenied("Only the primary owner or platform Super Administrator may manage administrator memberships.")
    if not getattr(user, "pk", None) or not user.is_active:
        raise ValidationError("An active, saved user is required.")
    existing = BusinessEntityMembership.objects.select_for_update().filter(
        business_entity=locked_entity,
        user=user,
    ).first()

    if existing is not None and (
        not existing.is_active
        or existing.role != BusinessEntityMembership.Role.ADMINISTRATOR
        or locked_entity.primary_owner_id == user.pk
    ):
        _clear_delegated_grants(
            actor=actor,
            membership=existing,
            reason="Historical delegated grants cleared before membership appointment.",
        )

    if locked_entity.primary_owner_id == user.pk:
        membership, _ = BusinessEntityMembership.objects.update_or_create(
            business_entity=locked_entity,
            user=user,
            defaults={"role": BusinessEntityMembership.Role.OWNER, "is_active": True},
        )
        return membership

    membership, created = BusinessEntityMembership.objects.update_or_create(
        business_entity=locked_entity,
        user=user,
        defaults={"role": BusinessEntityMembership.Role.ADMINISTRATOR, "is_active": True},
    )
    record(
        Action.CREATE if created else Action.UPDATE,
        "accounts",
        user=actor,
        instance=membership,
        new={"business_entity_id": locked_entity.pk, "user_id": user.pk, "role": membership.role, "is_active": True},
        message="Business administrator membership granted or reactivated.",
    )
    return membership



def _clear_delegated_grants(*, actor, membership, reason):
    capability_ids = sorted(
        membership.capability_grants.values_list(
            "capability_id", flat=True,
        )
    )
    if capability_ids:
        membership.capability_grants.all().delete()
        record(
            Action.PERMISSION_CHANGE,
            "accounts",
            user=actor,
            instance=membership,
            old={"capability_ids": capability_ids},
            new={
                "capability_ids": [],
                "business_entity_id": membership.business_entity_id,
            },
            message=reason,
        )

    page_keys = sorted(membership.page_grants.values_list("page_id", flat=True))
    if page_keys:
        membership.page_grants.all().delete()
        record(
            Action.PERMISSION_CHANGE, "accounts", user=actor, instance=membership,
            old={"page_keys": page_keys},
            new={"page_keys": [], "business_entity_id": membership.business_entity_id},
            message=reason,
        )
    previous = sorted(membership.permission_grants.values_list("code", flat=True))
    if previous:
        membership.permission_grants.all().delete()
        record(
            Action.PERMISSION_CHANGE, "accounts", user=actor, instance=membership,
            old={"permissions": previous},
            new={"permissions": [], "business_entity_id": membership.business_entity_id},
            message=reason,
        )


@transaction.atomic
def deactivate_business_membership(*, actor, business_entity, user):
    """Deactivate an administrator; the primary owner cannot be removed this way."""
    locked_entity = BusinessEntity.objects.select_for_update().filter(
        pk=getattr(business_entity, "pk", business_entity),
        is_active=True,
    ).first()
    if locked_entity is None:
        raise ValidationError("The selected business does not exist or is inactive.")
    _require_actor(actor, locked_entity)
    if not actor.is_superuser and locked_entity.primary_owner_id != actor.pk:
        raise PermissionDenied("Only the primary owner or platform Super Administrator may manage administrator memberships.")
    if locked_entity.primary_owner_id == getattr(user, "pk", None):
        raise ValidationError("Transfer primary ownership before deactivating the owner.")
    membership = BusinessEntityMembership.objects.select_for_update().filter(
        business_entity=locked_entity,
        user=user,
        is_active=True,
    ).first()
    if membership is None:
        raise ValidationError("No active membership exists for this user.")
    _clear_delegated_grants(actor=actor, membership=membership,
                            reason="Delegated permissions cleared on administrator removal.")
    membership.is_active = False
    membership.save(update_fields=["is_active", "updated_at"])
    record(
        Action.UPDATE,
        "accounts",
        user=actor,
        instance=membership,
        old={"is_active": True},
        new={"is_active": False},
        message="Business administrator membership deactivated.",
    )
    return membership


def _require_primary_owner(actor, business_entity):
    if not getattr(actor, "is_authenticated", False) or not getattr(actor, "is_active", False):
        raise PermissionDenied("An active signed-in user is required to transfer business ownership.")
    if getattr(actor, "is_superuser", False):
        return
    if business_entity.primary_owner_id != actor.pk:
        raise PermissionDenied("Only the primary owner may transfer business ownership.")


@transaction.atomic
def transfer_business_ownership(*, actor, business_entity, new_owner):
    """Transfer primary ownership explicitly and retain the former owner as admin."""
    locked_entity = BusinessEntity.objects.select_for_update().filter(
        pk=getattr(business_entity, "pk", business_entity),
        is_active=True,
    ).first()
    if locked_entity is None:
        raise ValidationError("The selected business does not exist or is inactive.")
    _require_primary_owner(actor, locked_entity)
    if not getattr(new_owner, "pk", None) or not new_owner.is_active:
        raise ValidationError("An active, saved user is required as the new owner.")
    if locked_entity.primary_owner_id == new_owner.pk:
        raise ValidationError("The selected user is already the primary owner.")

    old_owner_id = locked_entity.primary_owner_id
    # Neither incoming nor outgoing owner inherits historical delegated grants.
    for membership in BusinessEntityMembership.objects.select_for_update().filter(
        business_entity=locked_entity, user_id__in=[old_owner_id, new_owner.pk],
    ):
        _clear_delegated_grants(actor=actor, membership=membership,
                                reason="Delegated permissions cleared on ownership transfer.")
    old_owner = None
    if old_owner_id:
        from django.contrib.auth import get_user_model
        old_owner = get_user_model().objects.get(pk=old_owner_id)

    BusinessEntityMembership.objects.update_or_create(
        business_entity=locked_entity,
        user=new_owner,
        defaults={"role": BusinessEntityMembership.Role.OWNER, "is_active": True},
    )
    if old_owner:
        BusinessEntityMembership.objects.update_or_create(
            business_entity=locked_entity,
            user=old_owner,
            defaults={"role": BusinessEntityMembership.Role.ADMINISTRATOR, "is_active": True},
        )

    locked_entity.primary_owner = new_owner
    locked_entity.save(update_fields=["primary_owner", "updated_at"])
    record(
        Action.UPDATE,
        "stores",
        user=actor,
        instance=locked_entity,
        old={"primary_owner_id": old_owner_id},
        new={"primary_owner_id": new_owner.pk},
        message="Business primary ownership transferred.",
    )
    return locked_entity


@transaction.atomic
def remove_business_administrator(*, actor, business_entity, user):
    """Remove only an inactive administrator assignment, never the user."""
    entity = BusinessEntity.objects.select_for_update().filter(
        pk=getattr(business_entity, "pk", business_entity), is_active=True,
    ).first()
    if entity is None or not can_manage_business_administrators(actor, entity):
        raise PermissionDenied("Only the owner or platform administrator may remove administrators.")
    if entity.primary_owner_id == user.pk:
        raise ValidationError("The primary owner cannot be removed.")
    membership = BusinessEntityMembership.objects.select_for_update().filter(
        business_entity=entity, user=user, role=BusinessEntityMembership.Role.ADMINISTRATOR,
    ).first()
    if membership is None or membership.is_active:
        raise ValidationError("Deactivate the administrator before removing the assignment.")
    _clear_delegated_grants(actor=actor, membership=membership,
                            reason="Delegated grants cleared before administrator removal.")
    record(Action.UPDATE, "accounts", user=actor, instance=membership,
           old={"business_entity_id": entity.pk, "user_id": user.pk,
                "role": membership.role, "is_active": False},
           new={"removed": True},
           message="Inactive administrator assignment removed; user account retained.")
    membership.delete()

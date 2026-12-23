"""Account-wide OTP policy independent of the selected business workspace."""
from django.core.exceptions import PermissionDenied

from apps.stores.models import BusinessEntity
from .models import BusinessEntityMembership, User
from .authentication_policy import OTPPolicy, requires_otp


def account_policy(user):
    """Evaluate a freshly loaded account; ambiguous legacy privileges require OTP."""
    if not user.is_active:
        raise PermissionDenied("Inactive account.")
    if user.is_superuser or user.is_staff:
        return OTPPolicy.REQUIRED
    if BusinessEntity.objects.filter(primary_owner_id=user.pk, is_active=True).exists():
        return OTPPolicy.REQUIRED
    if BusinessEntityMembership.objects.filter(
        user_id=user.pk, is_active=True, business_entity__is_active=True,
    ).exists():
        return OTPPolicy.REQUIRED
    # Until legacy authorization is retired, any global grants are privileged.
    if user.groups.exclude(name="User").exists() or user.user_permissions.exists():
        return OTPPolicy.REQUIRED
    if user.groups.filter(permissions__isnull=False).exists():
        return OTPPolicy.REQUIRED
    return OTPPolicy.OPTIONAL


def resolve_account_otp(actor):
    """Return policy and effective requirement using current database state."""
    if not getattr(actor, "is_authenticated", False):
        raise PermissionDenied("Authentication required.")
    user = User.objects.filter(pk=actor.pk, is_active=True).first()
    if user is None:
        raise PermissionDenied("Inactive account.")
    policy = account_policy(user)
    return policy, requires_otp(policy, opted_in=user.otp_enabled)

from django.contrib.auth.models import AbstractUser
from django.db import models

from . import roles


class User(AbstractUser):
    email = models.EmailField("email address", unique=True)
    phone = models.CharField(max_length=30, blank=True)
    otp_enabled = models.BooleanField(default=False, help_text="Require email OTP at login when optional.")
    store = models.ForeignKey(
        "stores.Store", null=True, blank=True, on_delete=models.SET_NULL, related_name="staff",
        help_text="The store this user normally works in.",
    )

    class Meta:
        ordering = ["username"]

    def save(self, *args, **kwargs):
        if self.email:
            self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    @property
    def role_name(self):
        if self.is_superuser:
            return roles.SUPER_ADMIN
        names = [g.name for g in self.groups.all()]
        return names[0] if names else "No role"


class Access(models.Model):
    """Holds the module-level permissions. Has no database table."""

    class Meta:
        managed = False
        default_permissions = ()
        permissions = roles.MODULE_PERMISSIONS


class LoginHistory(models.Model):
    class Event(models.TextChoices):
        LOGIN = "login", "Signed in"
        LOGOUT = "logout", "Signed out"
        FAILED = "failed", "Failed attempt"

    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="login_events")
    username = models.CharField(max_length=150, blank=True)
    event = models.CharField(max_length=10, choices=Event.choices)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name_plural = "login history"
        indexes = [models.Index(fields=["event", "created_at"])]

    def __str__(self):
        return f"{self.username} {self.event} {self.created_at:%Y-%m-%d %H:%M}"


class UserSession(models.Model):
    """Tracks a signed-in browser session so users can review and end their own sessions."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="tracked_sessions")
    session_key = models.CharField(max_length=40, unique=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class UserStoreAssignment(models.Model):
    """An explicit store/branch assignment granted to a user."""

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="store_assignments",
    )
    store = models.ForeignKey(
        "stores.Store",
        on_delete=models.PROTECT,
        related_name="user_assignments",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Inactive assignments do not grant operational access.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["store__name", "store_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "store"],
                name="uniq_user_store_assignment",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "is_active"], name="user_store_active_idx"),
            models.Index(fields=["store", "is_active"], name="store_user_active_idx"),
        ]

    def __str__(self):
        status = "active" if self.is_active else "inactive"
        return f"{self.user} - {self.store} ({status})"

class BusinessEntityMembership(models.Model):
    """A user's explicit administrative membership in a business tenant."""

    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        ADMINISTRATOR = "administrator", "Administrator"

    business_entity = models.ForeignKey(
        "stores.BusinessEntity",
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="business_memberships",
    )
    role = models.CharField(max_length=20, choices=Role.choices)
    is_active = models.BooleanField(
        default=True,
        help_text="Inactive memberships do not grant business administration access.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["business_entity__registered_name", "user__username"]
        constraints = [
            models.UniqueConstraint(
                fields=["business_entity", "user"],
                name="uniq_business_entity_member",
            ),
            models.CheckConstraint(
                condition=models.Q(role__in=["owner", "administrator"]),
                name="biz_member_valid_role",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "is_active"], name="biz_member_user_active_idx"),
            models.Index(fields=["business_entity", "is_active"], name="biz_member_entity_active_idx"),
        ]

    def __str__(self):
        status = "active" if self.is_active else "inactive"
        return f"{self.user} - {self.business_entity} ({self.get_role_display()}, {status})"


class BusinessEntityStaffMembership(models.Model):
    """Explicit personnel association; not an administrative membership."""
    PERSONNEL = "Personnel"

    business_entity = models.ForeignKey(
        "stores.BusinessEntity", on_delete=models.PROTECT, related_name="staff_memberships",
    )
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="staff_memberships")
    created_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="created_staff_memberships",
    )
    employee_id = models.CharField(max_length=50, null=True, blank=True)
    role = models.CharField(max_length=40, default=PERSONNEL, choices=[[PERSONNEL, PERSONNEL], ["Store Manager","Store Manager"],["Cashier","Cashier"],["Inventory Staff","Inventory Staff"],["Purchasing Staff","Purchasing Staff"],["Accountant / Finance Staff","Accountant / Finance Staff"]])
    invitation_last_sent_at = models.DateTimeField(null=True, blank=True, editable=False)
    restricted_login = models.BooleanField(default=False, editable=False)
    lifecycle_status = models.CharField(max_length=10, choices=[("pending", "Pending"), ("active", "Active"), ("inactive", "Inactive")], default="active")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["business_entity", "user"], name="uniq_business_staff_member"),
            models.UniqueConstraint(fields=["business_entity", "employee_id"], name="uniq_business_employee_id"),
            models.CheckConstraint(condition=models.Q(role__in=["Personnel", "Store Manager","Cashier","Inventory Staff","Purchasing Staff","Accountant / Finance Staff"]), name="biz_staff_valid_role"),
        ]
        indexes = [
            models.Index(fields=["user", "is_active"], name="biz_staff_user_active_idx"),
            models.Index(fields=["business_entity", "is_active"], name="biz_staff_entity_active_idx"),
        ]


class RetiredEmployeeId(models.Model):
    """An identifier retired by a personnel correction; never reassigned."""
    business_entity = models.ForeignKey("stores.BusinessEntity", on_delete=models.PROTECT)
    membership = models.ForeignKey(BusinessEntityStaffMembership, on_delete=models.PROTECT)
    employee_id = models.CharField(max_length=50)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["business_entity", "employee_id"], name="uniq_retired_employee_id"),
        ]


class PersonnelPhoto(models.Model):
    membership = models.OneToOneField(BusinessEntityStaffMembership, on_delete=models.CASCADE, related_name="photo")
    content = models.BinaryField(editable=False)
    updated_at = models.DateTimeField(auto_now=True)


class BusinessPermissionGrant(models.Model):
    """Explicit capability for one administrative membership; no implicit grants."""

    membership = models.ForeignKey(
        BusinessEntityMembership, on_delete=models.CASCADE, related_name="permission_grants",
    )
    code = models.CharField(max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["membership", "code"], name="uniq_business_permission_grant"),
        ]
        ordering = ["membership_id", "code"]

    def clean(self):
        from django.core.exceptions import ValidationError
        from .business_permissions import is_delegable_business_permission

        if not is_delegable_business_permission(self.code):
            raise ValidationError({"code": "Unknown or non-delegable business permission."})
        if self.membership_id and self.membership.role != BusinessEntityMembership.Role.ADMINISTRATOR:
            raise ValidationError({"membership": "Only delegated administrator memberships receive grants."})


class AdministratorInvitation(models.Model):
    """Pending invitations only. Consumed and cancelled invitations leave an audit record."""

    business = models.ForeignKey("stores.BusinessEntity", on_delete=models.CASCADE)
    invited_by = models.ForeignKey(User, on_delete=models.CASCADE)
    email = models.EmailField()
    code_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["business", "email"], name="unique_admin_invite_email"),
        ]


class PersonnelInvitation(models.Model):
    """One outstanding invitation per pending personnel membership.

    Store only a digest, never the plaintext invitation credential.
    This record does not confer login or operational access.
    """

    membership = models.OneToOneField(
        BusinessEntityStaffMembership, on_delete=models.CASCADE,
        related_name="invitation",
    )
    invited_by = models.ForeignKey(User, on_delete=models.PROTECT)
    email = models.EmailField()
    code_hash = models.CharField(max_length=64, unique=True, editable=False)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)


class PersonnelAcceptanceThrottle(models.Model):
    """Database-backed attempt window shared across application workers."""
    key = models.CharField(max_length=64, primary_key=True)
    attempts = models.PositiveIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)


class PersonnelTemporaryCredential(models.Model):
    """Pending assisted setup; does not enable authentication."""
    membership = models.OneToOneField(
        BusinessEntityStaffMembership, on_delete=models.CASCADE,
        related_name="temporary_credential",
    )
    issued_by = models.ForeignKey(User, on_delete=models.PROTECT)
    password_hash = models.CharField(max_length=128, editable=False)
    expires_at = models.DateTimeField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)


class AccountProfilePhoto(models.Model):
    """Private account portrait for identities without a personnel membership."""
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="account_profile_photo")
    content = models.BinaryField(editable=False)
    updated_at = models.DateTimeField(auto_now=True)


class PersonnelPermissionOverride(models.Model):
    """Explicit personnel override; absence means inherit. Not a global grant."""
    class Decision(models.TextChoices):
        ALLOW = "allow", "Allow"
        DENY = "deny", "Deny"

    membership = models.ForeignKey(
        BusinessEntityStaffMembership, on_delete=models.CASCADE,
        related_name="permission_overrides",
    )
    code = models.CharField(max_length=80)
    decision = models.CharField(max_length=5, choices=Decision.choices)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["membership", "code"], name="uniq_staff_permission_override"),
            models.CheckConstraint(condition=models.Q(decision__in=["allow", "deny"]), name="staff_override_valid_decision"),
        ]
        ordering = ["membership_id", "code"]


from django.conf import settings


class AccountAppearance(models.Model):
    class Palette(models.TextChoices):
        SIGNATURE = "signature", "AESBizNiz Signature"
        MODERN = "modern", "Modern Light"
        EMERALD = "emerald", "Emerald Green"
        PURPLE = "purple", "Royal Purple"
        SLATE = "slate", "Slate Gray"

    class Mode(models.TextChoices):
        LIGHT = "light", "Light"
        DARK = "dark", "Dark"
        SYSTEM = "system", "System"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name="appearance")
    palette = models.CharField(max_length=16, choices=Palette.choices, default=Palette.SIGNATURE)
    mode = models.CharField(max_length=8, choices=Mode.choices, default=Mode.LIGHT)


class PersonnelImportHistory(models.Model):
    """Private business-scoped import receipt; correction data has bounded retention."""
    business_entity = models.ForeignKey("stores.BusinessEntity", on_delete=models.PROTECT)
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    filename = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)
    created_count = models.PositiveIntegerField(default=0)
    rejected_count = models.PositiveIntegerField(default=0)
    rejected_rows = models.JSONField(default=list)
    correction_expires_at = models.DateTimeField(db_index=True)
    confirmation_digest = models.CharField(max_length=64, unique=True, editable=False)

    class Meta:
        ordering = ["-created_at", "-pk"]


class OTPChallenge(models.Model):
    """Short-lived login challenge; never stores the plaintext code."""

    id = models.CharField(primary_key=True, max_length=43, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="otp_challenges")
    code_digest = models.CharField(max_length=64, editable=False)
    session_binding_digest = models.CharField(max_length=64, editable=False)
    credential_digest = models.CharField(max_length=64, editable=False, default="")
    purpose = models.CharField(max_length=16, choices=[("login", "Sign-in"), ("disable_otp", "Disable OTP")], default="login", editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)
    resend_after = models.DateTimeField()
    failed_attempts = models.PositiveSmallIntegerField(default=0)
    delivery_started_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    invalidated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        default_permissions = ()
        indexes = [models.Index(fields=["user", "created_at"], name="otp_user_created_idx")]
        constraints = [
            models.CheckConstraint(condition=models.Q(failed_attempts__lte=5), name="otp_attempts_max_five"),
            models.CheckConstraint(
                condition=models.Q(consumed_at__isnull=True) | models.Q(invalidated_at__isnull=True),
                name="otp_terminal_state_exclusive",
            ),
        ]


class OTPRateLimit(models.Model):
    """Shared database counters for OTP request throttling."""

    key = models.CharField(primary_key=True, max_length=64, editable=False)
    window_started_at = models.DateTimeField()
    expires_at = models.DateTimeField(db_index=True)
    count = models.PositiveIntegerField(default=0)

    class Meta:
        default_permissions = ()

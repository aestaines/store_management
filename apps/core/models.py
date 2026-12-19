from django.db import models


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class RegisteredModule(models.Model):
    """Deployment metadata only. Never use presence here as an access grant."""

    key = models.CharField(max_length=100, primary_key=True)
    plugin = models.CharField(max_length=80)
    definition = models.JSONField()
    available = models.BooleanField(default=False)
    label_override = models.CharField(max_length=120, blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    visible = models.BooleanField(default=False)

    class Meta:
        default_permissions = ()


class SubscriptionPlan(models.Model):
    """One revision. Publish a new revision to change the module set."""

    code = models.SlugField(max_length=50)
    version = models.PositiveIntegerField()
    modules = models.ManyToManyField(RegisteredModule, related_name="plans")
    is_active = models.BooleanField(default=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["code", "version"], name="core_unique_plan_revision"),
            models.CheckConstraint(condition=models.Q(version__gte=1), name="core_plan_version_positive"),
        ]


class BusinessSubscription(models.Model):
    business = models.OneToOneField("stores.BusinessEntity", on_delete=models.PROTECT)
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    suspended_modules = models.ManyToManyField(RegisteredModule, blank=True, related_name="+")
    compatibility = models.BooleanField(default=False)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ends_at__isnull=True) | models.Q(ends_at__gt=models.F("starts_at")),
                name="core_valid_subscription_dates",
            ),
        ]


class BusinessRole(TimeStampedModel):
    recommended_for = models.ManyToManyField("organization.JobPosition", blank=True, related_name="recommended_roles")
    business = models.ForeignKey("stores.BusinessEntity", on_delete=models.PROTECT)
    name = models.CharField(max_length=100)
    actions = models.JSONField(default=list)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["business", "name"], name="core_role_name_per_business"),
        ]


class BranchRoleAssignment(TimeStampedModel):
    role = models.ForeignKey(BusinessRole, on_delete=models.PROTECT)
    member = models.ForeignKey("accounts.BusinessEntityStaffMembership", on_delete=models.PROTECT)
    branch = models.ForeignKey("stores.Store", on_delete=models.PROTECT)
    is_active = models.BooleanField(default=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["member", "branch", "role"], name="core_member_branch_role"),
        ]

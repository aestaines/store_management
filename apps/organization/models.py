from django.core.exceptions import ValidationError
from django.db import models
from apps.core.models import TimeStampedModel


class OrganizationUnitType(TimeStampedModel):
    business_entity = models.ForeignKey("stores.BusinessEntity", on_delete=models.PROTECT)
    name = models.CharField(max_length=60)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["business_entity", "name"], name="org_type_business_name")]

    def __str__(self):
        return self.name


class OrganizationUnit(TimeStampedModel):
    business_entity = models.ForeignKey("stores.BusinessEntity", on_delete=models.PROTECT)
    code = models.SlugField(max_length=50)
    name = models.CharField(max_length=150)
    unit_type = models.ForeignKey(OrganizationUnitType, on_delete=models.PROTECT)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["business_entity", "code"], name="org_unit_business_code")]

    def clean(self):
        super().clean()
        if self.unit_type_id and not OrganizationUnitType.objects.filter(pk=self.unit_type_id, business_entity_id=self.business_entity_id, is_active=True).exists():
            raise ValidationError({"unit_type": "Choose an active type in the same business."})
        seen = {self.pk} if self.pk else set()
        parent_id = self.parent_id
        while parent_id:
            if parent_id in seen:
                raise ValidationError({"parent": "Organization hierarchy cannot contain cycles."})
            seen.add(parent_id)
            parent = OrganizationUnit.objects.filter(pk=parent_id).first()
            if parent is None or parent.business_entity_id != self.business_entity_id:
                raise ValidationError({"parent": "Choose a parent in the same business."})
            if self.is_active and not parent.is_active:
                raise ValidationError({"parent": "Active units require all ancestor units to be active."})
            parent_id = parent.parent_id

    def __str__(self):
        return self.name


class JobPosition(TimeStampedModel):
    access_policy = models.JSONField(default=dict, blank=True, editable=False)
    business_entity = models.ForeignKey("stores.BusinessEntity", on_delete=models.PROTECT)
    code = models.SlugField(max_length=50)
    title = models.CharField(max_length=150)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["business_entity", "code"], name="org_position_business_code")]

    def __str__(self):
        return self.title


class PersonnelPositionAssignment(TimeStampedModel):
    membership = models.ForeignKey("accounts.BusinessEntityStaffMembership", on_delete=models.PROTECT)
    position = models.ForeignKey(JobPosition, on_delete=models.PROTECT)
    unit = models.ForeignKey(OrganizationUnit, null=True, blank=True, on_delete=models.PROTECT)

    is_primary = models.BooleanField(default=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    current_member_key = models.GeneratedField(expression=models.Case(models.When(ended_at__isnull=True, then=models.F("membership_id")), default=models.Value(None)), output_field=models.BigIntegerField(), db_persist=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["current_member_key"], name="org_one_current_position")]

    def clean(self):
        super().clean()
        if not self.membership_id or not self.position_id:
            return
        entity_id = self.membership.business_entity_id
        if self.position.business_entity_id != entity_id or not self.position.is_active:
            raise ValidationError({"position": "Choose an active position in the same business."})
        if self.unit_id and (self.unit.business_entity_id != entity_id or not self.unit.is_active):
            raise ValidationError({"unit": "Choose an active unit in the same business."})


class ReportingRelationship(TimeStampedModel):
    membership = models.ForeignKey("accounts.BusinessEntityStaffMembership", on_delete=models.PROTECT, related_name="reporting_relationships")
    supervisor = models.ForeignKey("accounts.BusinessEntityStaffMembership", on_delete=models.PROTECT, related_name="direct_reports")

    is_primary = models.BooleanField(default=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    current_supervisor_key = models.GeneratedField(expression=models.Case(models.When(ended_at__isnull=True, then=models.F("supervisor_id")), default=models.Value(None)), output_field=models.BigIntegerField(), db_persist=True)
    primary_member_key = models.GeneratedField(expression=models.Case(models.When(ended_at__isnull=True, is_primary=True, then=models.F("membership_id")), default=models.Value(None)), output_field=models.BigIntegerField(), db_persist=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["membership", "current_supervisor_key"], name="org_unique_current_supervisor"), models.UniqueConstraint(fields=["primary_member_key"], name="org_one_primary_supervisor")]

    def clean(self):
        super().clean()
        if not self.membership_id or not self.supervisor_id:
            return
        from apps.accounts.models import BusinessEntityStaffMembership
        entity_id = self.membership.business_entity_id
        seen = set()
        pending = [self.supervisor_id]
        while pending:
            current = pending.pop()
            if current == self.membership_id:
                raise ValidationError({"supervisor": "Reporting relationships cannot contain cycles."})
            if current in seen:
                continue
            seen.add(current)
            if not BusinessEntityStaffMembership.objects.filter(pk=current, business_entity_id=entity_id).exists():
                raise ValidationError({"supervisor": "Choose a supervisor in the same business."})
            pending.extend(ReportingRelationship.objects.filter(membership_id=current, ended_at__isnull=True).exclude(pk=self.pk).values_list("supervisor_id", flat=True))


class JobPositionCapability(TimeStampedModel):
    """Explicit position grant; not an effective authorization decision."""

    position = models.ForeignKey(JobPosition, on_delete=models.PROTECT, related_name="capability_grants")
    capability = models.ForeignKey("core.ResourceCapability", on_delete=models.PROTECT, related_name="position_grants")
    is_active = models.BooleanField(default=True)

    class Meta:
        default_permissions = ()
        ordering = ("position_id", "capability_id")
        constraints = [
            models.UniqueConstraint(fields=["position", "capability"], name="org_position_capability_unique"),
        ]

    def __str__(self):
        return f"{self.position}: {self.capability}"

    def clean(self):
        super().clean()
        if self.pk is not None:
            identity = type(self).objects.filter(pk=self.pk).values_list("position_id", "capability_id").first()
            if identity is not None and identity != (self.position_id, self.capability_id):
                raise ValidationError("Position and capability cannot be changed.")
        if self.is_active and self.position_id and self.capability_id:
            if not self.position.is_active:
                raise ValidationError({"position": "Choose an active position."})
            capability = self.capability
            if not (capability.is_active and capability.resource.is_active and capability.action.is_active):
                raise ValidationError({"capability": "Choose an active resource capability."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class JobPositionPageAccess(TimeStampedModel):
    """Explicit page grant; absence means no inherited grant."""

    position = models.ForeignKey(JobPosition, on_delete=models.PROTECT, related_name="page_grants")
    page = models.ForeignKey("core.RegisteredPage", on_delete=models.PROTECT)
    is_allowed = models.BooleanField(default=False)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["position", "page"], name="org_position_page_unique"),
        ]


class PersonnelPageOverride(TimeStampedModel):
    """Tenant membership-specific exception; absence means inherit."""

    class Decision(models.TextChoices):
        ALLOW = "allow", "Allow"
        DENY = "deny", "Deny"

    membership = models.ForeignKey("accounts.BusinessEntityStaffMembership", on_delete=models.PROTECT,
                                   related_name="page_overrides")
    page = models.ForeignKey("core.RegisteredPage", on_delete=models.PROTECT)
    decision = models.CharField(max_length=5, choices=Decision.choices)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["membership", "page"], name="org_member_page_unique"),
            models.CheckConstraint(condition=models.Q(decision__in=["allow", "deny"]),
                                   name="org_page_override_valid"),
        ]


class PersonnelCapabilityOverride(TimeStampedModel):
    """Explicit individual action exception; absence means inherit."""

    class Decision(models.TextChoices):
        ALLOW = "allow", "Allow"
        DENY = "deny", "Deny"

    membership = models.ForeignKey(
        "accounts.BusinessEntityStaffMembership",
        on_delete=models.PROTECT,
        related_name="capability_overrides",
    )

    capability = models.ForeignKey(
        "core.ResourceCapability",
        on_delete=models.PROTECT,
        related_name="personnel_overrides",
    )

    decision = models.CharField(
        max_length=5,
        choices=Decision.choices,
    )

    class Meta:
        default_permissions = ()
        ordering = ("membership_id", "capability_id")
        constraints = [
            models.UniqueConstraint(
                fields=["membership", "capability"],
                name="org_member_capability_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    decision__in=["allow", "deny"],
                ),
                name="org_cap_override_valid",
            ),
        ]

    def clean(self):
        super().clean()

        if self.pk is not None:
            identity = type(self).objects.filter(
                pk=self.pk,
            ).values_list(
                "membership_id",
                "capability_id",
            ).first()

            if identity is not None and identity != (
                self.membership_id,
                self.capability_id,
            ):
                raise ValidationError(
                    "Membership and capability cannot be changed."
                )

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

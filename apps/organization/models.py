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
            parent_id = parent.parent_id

    def __str__(self):
        return self.name


class JobPosition(TimeStampedModel):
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

    class Meta:
        constraints = [models.UniqueConstraint(fields=["membership"], name="org_current_position_member")]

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
    membership = models.OneToOneField("accounts.BusinessEntityStaffMembership", on_delete=models.PROTECT, related_name="reporting_relationship")
    supervisor = models.ForeignKey("accounts.BusinessEntityStaffMembership", on_delete=models.PROTECT, related_name="direct_reports")

    def clean(self):
        super().clean()
        if not self.membership_id or not self.supervisor_id:
            return
        from apps.accounts.models import BusinessEntityStaffMembership
        entity_id = self.membership.business_entity_id
        seen = {self.membership_id}
        current = self.supervisor_id
        while current:
            if current in seen:
                raise ValidationError({"supervisor": "Reporting relationships cannot contain cycles."})
            seen.add(current)
            if not BusinessEntityStaffMembership.objects.filter(pk=current, business_entity_id=entity_id).exists():
                raise ValidationError({"supervisor": "Choose a supervisor in the same business."})
            current = ReportingRelationship.objects.filter(membership_id=current).values_list("supervisor_id", flat=True).first()

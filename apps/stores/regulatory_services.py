"""Audited lifecycle operations for taxpayer/branch/terminal regulatory approvals."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit_logs import services as audit

from .models import BusinessEntity, RegulatoryApproval

Action = audit.Action
AUDIT_FIELDS = (
    "business_entity", "scope", "store", "terminal", "approval_type",
    "reference_number", "issued_on", "valid_from", "valid_until",
    "document_reference", "status", "is_active", "verified_at",
    "verified_by", "verification_notes",
)
EDITABLE_FIELDS = {
    "business_entity", "scope", "store", "terminal", "approval_type",
    "reference_number", "issued_on", "valid_from", "valid_until",
    "document_reference", "verification_notes",
}
REVERIFICATION_FIELDS = {
    "business_entity", "scope", "store", "terminal", "approval_type",
    "reference_number", "issued_on", "valid_from", "valid_until",
    "document_reference",
}


def _require(user, codename):
    if not getattr(user, "is_authenticated", False) or not user.has_perm(f"accounts.{codename}"):
        raise PermissionDenied


def _audit(instance, user, request, old, message):
    new = audit.snapshot(instance, AUDIT_FIELDS)
    before, after = audit.changed_fields(old, new)
    audit.record(
        Action.CONFIG, "stores", request=request, user=user, instance=instance,
        old=before, new=after, message=message,
    )


@transaction.atomic
def create_regulatory_approval(*, user, data, request=None):
    _require(user, "manage_regulatory_approvals")
    values = {key: value for key, value in data.items() if key in EDITABLE_FIELDS}
    approval = RegulatoryApproval(**values)
    approval.full_clean()
    approval.save()
    _audit(approval, user, request, {}, "Regulatory approval created")
    return approval


@transaction.atomic
def update_regulatory_approval(*, approval_id, user, changes, request=None):
    _require(user, "manage_regulatory_approvals")
    current = RegulatoryApproval.objects.only("pk", "business_entity_id").get(pk=approval_id)
    BusinessEntity.objects.select_for_update().get(pk=current.business_entity_id)
    approval = RegulatoryApproval.objects.select_for_update().get(pk=approval_id)
    old = audit.snapshot(approval, AUDIT_FIELDS)
    supplied = set(changes)
    if supplied - EDITABLE_FIELDS:
        raise ValidationError("Approval status and activation must use their dedicated lifecycle actions.")
    for key, value in changes.items():
        setattr(approval, key, value)
    if supplied & REVERIFICATION_FIELDS:
        approval.status = RegulatoryApproval.Status.PENDING
        approval.is_active = False
        approval.verified_at = None
        approval.verified_by = None
    approval.full_clean()
    approval.save()
    _audit(approval, user, request, old, "Regulatory approval updated")
    return approval


@transaction.atomic
def verify_regulatory_approval(*, approval_id, user, notes="", request=None):
    _require(user, "verify_regulatory_approvals")
    current = RegulatoryApproval.objects.only("pk", "business_entity_id").get(pk=approval_id)
    BusinessEntity.objects.select_for_update().get(pk=current.business_entity_id)
    approval = RegulatoryApproval.objects.select_for_update().get(pk=approval_id)
    old = audit.snapshot(approval, AUDIT_FIELDS)
    if approval.status in {RegulatoryApproval.Status.REJECTED, RegulatoryApproval.Status.REVOKED}:
        raise ValidationError("Rejected or revoked approvals cannot be verified. Create a new approval record.")
    approval.status = RegulatoryApproval.Status.VERIFIED
    approval.is_active = False
    approval.verified_at = timezone.now()
    approval.verified_by = user
    approval.verification_notes = notes[:1000]
    approval.full_clean()
    approval.save()
    _audit(approval, user, request, old, "Regulatory approval verified")
    return approval


@transaction.atomic
def reject_regulatory_approval(*, approval_id, user, notes, request=None):
    _require(user, "verify_regulatory_approvals")
    if not notes or not notes.strip():
        raise ValidationError({"verification_notes": "Provide the reason for rejection."})
    current = RegulatoryApproval.objects.only("pk", "business_entity_id").get(pk=approval_id)
    BusinessEntity.objects.select_for_update().get(pk=current.business_entity_id)
    approval = RegulatoryApproval.objects.select_for_update().get(pk=approval_id)
    old = audit.snapshot(approval, AUDIT_FIELDS)
    if approval.status == RegulatoryApproval.Status.REVOKED:
        raise ValidationError("A revoked approval cannot be rejected.")
    approval.status = RegulatoryApproval.Status.REJECTED
    approval.is_active = False
    approval.verified_at = None
    approval.verified_by = None
    approval.verification_notes = notes[:1000]
    approval.full_clean()
    approval.save()
    _audit(approval, user, request, old, "Regulatory approval rejected")
    return approval


@transaction.atomic
def revoke_regulatory_approval(*, approval_id, user, notes, request=None):
    _require(user, "manage_regulatory_approvals")
    if not notes or not notes.strip():
        raise ValidationError({"verification_notes": "Provide the reason for revocation."})
    current = RegulatoryApproval.objects.only("pk", "business_entity_id").get(pk=approval_id)
    BusinessEntity.objects.select_for_update().get(pk=current.business_entity_id)
    approval = RegulatoryApproval.objects.select_for_update().get(pk=approval_id)
    old = audit.snapshot(approval, AUDIT_FIELDS)
    if approval.status != RegulatoryApproval.Status.VERIFIED:
        raise ValidationError("Only a verified approval can be revoked.")
    approval.status = RegulatoryApproval.Status.REVOKED
    approval.is_active = False
    approval.verification_notes = notes[:1000]
    approval.full_clean()
    approval.save()
    _audit(approval, user, request, old, "Regulatory approval revoked")
    return approval


@transaction.atomic
def set_regulatory_approval_active(*, approval_id, user, active, request=None):
    _require(user, "manage_regulatory_approvals")
    current = RegulatoryApproval.objects.only("pk", "business_entity_id").get(pk=approval_id)
    BusinessEntity.objects.select_for_update().get(pk=current.business_entity_id)
    approval = RegulatoryApproval.objects.select_for_update().get(pk=approval_id)
    old = audit.snapshot(approval, AUDIT_FIELDS)
    if active:
        if approval.status != RegulatoryApproval.Status.VERIFIED:
            raise ValidationError("Only a verified approval can be activated.")
        today = timezone.localdate()
        if approval.valid_from and approval.valid_from > today:
            raise ValidationError("This approval is not yet effective.")
        if approval.valid_until and approval.valid_until < today:
            raise ValidationError("This approval has expired.")
        if not approval.business_entity.is_active:
            raise ValidationError("The taxpayer is inactive.")
        if approval.store_id and not approval.store.is_active:
            raise ValidationError("The branch is inactive.")
        if approval.terminal_id and not approval.terminal.is_active:
            raise ValidationError("The POS terminal is inactive.")
    approval.is_active = bool(active)
    approval.full_clean()
    approval.save(update_fields=["is_active", "updated_at"])
    _audit(approval, user, request, old, "Regulatory approval activated" if active else "Regulatory approval deactivated")
    return approval

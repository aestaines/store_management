"""Audited lifecycle operations for taxpayer/branch/terminal regulatory approvals."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit_logs import services as audit

from .models import BusinessEntity, RegulatoryApproval
from .setup_scope import regulatory_entities

Action = audit.Action
AUDIT_FIELDS = (
    "prepared_by", "business_entity", "scope", "store", "terminal", "approval_type",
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


def _check_business(user, approval):
    if not regulatory_entities(user).filter(pk=approval.business_entity_id).exists():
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
    unknown = set(data) - EDITABLE_FIELDS
    if unknown:
        raise ValidationError(f"Unsupported approval fields: {', '.join(sorted(unknown))}.")
    approval = RegulatoryApproval(prepared_by=user, **data)
    _check_business(user, approval)
    approval.full_clean()
    approval.save()
    _audit(approval, user, request, {}, "Regulatory approval created")
    return approval


@transaction.atomic
def update_regulatory_approval(*, approval_id, user, changes, request=None):
    _require(user, "manage_regulatory_approvals")
    current = RegulatoryApproval.objects.only("pk", "business_entity_id").get(pk=approval_id)
    BusinessEntity.objects.select_for_update().get(pk=current.business_entity_id)
    from apps.sales.models import InvoiceSeries

    linked_series = list(
        InvoiceSeries.objects.select_for_update().filter(
            regulatory_approval_id=approval_id,
            status=InvoiceSeries.Status.ACTIVE,
        ).order_by("pk")
    )
    approval = RegulatoryApproval.objects.select_for_update().get(pk=approval_id)
    _check_business(user, approval)
    old = audit.snapshot(approval, AUDIT_FIELDS)
    supplied = set(changes)
    if supplied - EDITABLE_FIELDS:
        raise ValidationError("Approval status and activation must use their dedicated lifecycle actions.")
    identity_changed = any(getattr(approval, key) != value for key, value in changes.items()
                           if key in REVERIFICATION_FIELDS)
    for key, value in changes.items():
        setattr(approval, key, value)
    if not user.is_superuser and current.business_entity_id != approval.business_entity_id:
        raise PermissionDenied
    if identity_changed:
        approval.prepared_by = user
        approval.status = RegulatoryApproval.Status.PENDING
        approval.is_active = False
        approval.verified_at = None
        approval.verified_by = None
    approval.full_clean()
    approval.save()
    _audit(approval, user, request, old, "Regulatory approval updated")
    if identity_changed:
        for series in linked_series:
            series_fields = (
                "business_entity", "scope", "store", "terminal", "regulatory_approval",
                "document_type", "number_start", "number_end", "next_number", "status",
                "activated_at", "activated_by", "notes",
            )
            series_old = audit.snapshot(series, series_fields)
            series.status = InvoiceSeries.Status.SUSPENDED
            series.notes = (series.notes + "\n" if series.notes else "") + "Automatically suspended because its supporting approval details changed and require re-verification."
            series.notes = series.notes[-1000:]
            series.save(update_fields=["status", "notes", "updated_at"])
            new = audit.snapshot(series, series_fields)
            before, after = audit.changed_fields(series_old, new)
            audit.record(Action.CONFIG, "sales", request=request, user=user, instance=series,
                         old=before, new=after, message="Invoice series suspended after supporting approval changed")
    return approval


@transaction.atomic
def verify_regulatory_approval(*, approval_id, user, notes="", request=None):
    _require(user, "verify_regulatory_approvals")
    current = RegulatoryApproval.objects.only("pk", "business_entity_id").get(pk=approval_id)
    BusinessEntity.objects.select_for_update().get(pk=current.business_entity_id)
    approval = RegulatoryApproval.objects.select_for_update().get(pk=approval_id)
    _check_business(user, approval)
    return _verify_regulatory_approval(approval=approval, user=user, notes=notes, request=request)


def _verify_regulatory_approval(*, approval, user, notes, request):
    old = audit.snapshot(approval, AUDIT_FIELDS)
    if approval.status not in {RegulatoryApproval.Status.DRAFT, RegulatoryApproval.Status.PENDING}:
        raise ValidationError("Only draft or pending approvals can be verified. Rejected or revoked records require a new approval.")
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
    _check_business(user, approval)
    return _reject_regulatory_approval(approval=approval, user=user, notes=notes, request=request)


def _reject_regulatory_approval(*, approval, user, notes, request):
    if not notes.strip():
        raise ValidationError("A reason is required.")
    old = audit.snapshot(approval, AUDIT_FIELDS)
    if approval.status not in {RegulatoryApproval.Status.DRAFT, RegulatoryApproval.Status.PENDING}:
        raise ValidationError("Only draft or pending approvals can be rejected. Use revocation for a verified approval.")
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
    # Lock dependent series before the approval, matching invoice-series activation's
    # taxpayer -> series -> approval lock order and preventing deadlocks.
    from apps.sales.models import InvoiceSeries

    linked_series = list(
        InvoiceSeries.objects.select_for_update().filter(
            regulatory_approval_id=approval_id,
            status=InvoiceSeries.Status.ACTIVE,
        ).order_by("pk")
    )
    approval = RegulatoryApproval.objects.select_for_update().get(pk=approval_id)
    _check_business(user, approval)
    return _revoke_regulatory_approval(approval=approval, user=user, notes=notes, request=request, linked_series=linked_series)


def _revoke_regulatory_approval(*, approval, user, notes, request, linked_series):
    from apps.sales.models import InvoiceSeries
    if not notes.strip():
        raise ValidationError("A reason is required.")
    old = audit.snapshot(approval, AUDIT_FIELDS)
    if approval.status != RegulatoryApproval.Status.VERIFIED:
        raise ValidationError("Only a verified approval can be revoked.")
    approval.status = RegulatoryApproval.Status.REVOKED
    approval.is_active = False
    approval.verification_notes = notes[:1000]
    approval.full_clean()
    approval.save()
    _audit(approval, user, request, old, "Regulatory approval revoked")
    for series in linked_series:
        series_old = audit.snapshot(series, (
            "business_entity", "scope", "store", "terminal", "regulatory_approval",
            "document_type", "number_start", "number_end", "next_number", "status",
            "activated_at", "activated_by", "notes",
        ))
        series.status = InvoiceSeries.Status.SUSPENDED
        series.notes = (series.notes + "\n" if series.notes else "") + "Automatically suspended because its regulatory approval was revoked."
        series.notes = series.notes[-1000:]
        series.save(update_fields=["status", "notes", "updated_at"])
        new = audit.snapshot(series, tuple(series_old))
        before, after = audit.changed_fields(series_old, new)
        audit.record(Action.CONFIG, "sales", request=request, user=user, instance=series,
                     old=before, new=after, message="Invoice series suspended after approval revocation")
    return approval


@transaction.atomic
def set_regulatory_approval_active(*, approval_id, user, active, request=None):
    _require(user, "manage_regulatory_approvals")
    current = RegulatoryApproval.objects.only("pk", "business_entity_id").get(pk=approval_id)
    BusinessEntity.objects.select_for_update().get(pk=current.business_entity_id)
    from apps.sales.models import InvoiceSeries

    linked_series = []
    if not active:
        linked_series = list(
            InvoiceSeries.objects.select_for_update().filter(
                regulatory_approval_id=approval_id,
                status=InvoiceSeries.Status.ACTIVE,
            ).order_by("pk")
        )
    approval = RegulatoryApproval.objects.select_for_update().get(pk=approval_id)
    _check_business(user, approval)
    return _set_regulatory_approval_active(approval=approval, user=user, active=active, request=request, linked_series=linked_series)


def _set_regulatory_approval_active(*, approval, user, active, request, linked_series):
    from apps.sales.models import InvoiceSeries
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
    for series in linked_series:
        series_fields = (
            "business_entity", "scope", "store", "terminal", "regulatory_approval",
            "document_type", "number_start", "number_end", "next_number", "status",
            "activated_at", "activated_by", "notes",
        )
        series_old = audit.snapshot(series, series_fields)
        series.status = InvoiceSeries.Status.SUSPENDED
        series.notes = (series.notes + "\n" if series.notes else "") + "Automatically suspended because its regulatory approval was deactivated."
        series.notes = series.notes[-1000:]
        series.save(update_fields=["status", "notes", "updated_at"])
        new = audit.snapshot(series, series_fields)
        before, after = audit.changed_fields(series_old, new)
        audit.record(Action.CONFIG, "sales", request=request, user=user, instance=series,
                     old=before, new=after, message="Invoice series suspended after approval deactivation")
    return approval

@transaction.atomic
def expire_regulatory_approvals(*, today=None, request=None):
    """Deactivate expired verified approvals and suspend their active invoice series.

    This is an idempotent system operation intended to be run by a scheduled
    management command. It preserves the approval's VERIFIED status and all
    historical verification details.
    """
    today = today or timezone.localdate()
    candidates = RegulatoryApproval.objects.filter(
        status=RegulatoryApproval.Status.VERIFIED,
        is_active=True,
        valid_until__lt=today,
    ).order_by("business_entity_id", "pk").values_list("pk", "business_entity_id")

    approvals_deactivated = 0
    invoice_series_suspended = 0

    from apps.sales.models import InvoiceSeries

    series_fields = (
        "business_entity", "scope", "store", "terminal", "regulatory_approval",
        "document_type", "prefix", "suffix", "number_start", "number_end",
        "next_number", "status", "effective_from", "effective_until",
        "replaces_series", "warning_threshold_1", "warning_threshold_2",
        "warning_threshold_3", "activated_at", "activated_by", "notes",
    )

    for approval_id, entity_id in candidates:
        # Keep the same lock order used by activation/revocation services:
        # taxpayer -> linked series -> approval.
        BusinessEntity.objects.select_for_update().get(pk=entity_id)
        linked_series = list(
            InvoiceSeries.objects.select_for_update().filter(
                regulatory_approval_id=approval_id,
                status=InvoiceSeries.Status.ACTIVE,
            ).order_by("pk")
        )
        approval = RegulatoryApproval.objects.select_for_update().get(pk=approval_id)
        if (
            approval.status != RegulatoryApproval.Status.VERIFIED
            or not approval.is_active
            or not approval.valid_until
            or approval.valid_until >= today
        ):
            continue

        approval_old = audit.snapshot(approval, AUDIT_FIELDS)
        approval.is_active = False
        approval.save(update_fields=["is_active", "updated_at"])
        latest = audit.snapshot(approval, AUDIT_FIELDS)
        before, after = audit.changed_fields(approval_old, latest)
        audit.record(
            Action.CONFIG, "stores", request=request, username="system",
            instance=approval, old=before, new=after,
            message="Regulatory approval automatically deactivated after expiry",
        )

        approvals_deactivated += 1

        for series in linked_series:
            old = audit.snapshot(series, series_fields)
            series.status = InvoiceSeries.Status.SUSPENDED
            reason = (
                f"Automatically suspended because supporting regulatory approval "
                f"#{approval.pk} expired on {approval.valid_until.isoformat()}."
            )
            series.notes = (series.notes + "\n" if series.notes else "") + reason;
            series.notes = series.notes[-1000:]
            series.save(update_fields=["status", "notes", "updated_at"])
            new = audit.snapshot(series, series_fields)
            before, after = audit.changed_fields(old, new)
            audit.record(
                Action.CONFIG, "sales", request=request, username="system",
                instance=series, old=before, new=after,
                message="Invoice series automatically suspended after regulatory approval expiry",
            )
            invoice_series_suspended += 1

    return {
        "approvals_deactivated": approvals_deactivated,
        "invoice_series_suspended": invoice_series_suspended,
    }

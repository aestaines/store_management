"""Audited configuration and lifecycle operations for authorized invoice series.

Every activation locks the owning BusinessEntity row before checking overlapping
active ranges. All application activation paths must use this service.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit_logs import services as audit
from apps.stores.models import BusinessEntity, RegulatoryApproval

from .models import InvoiceSeries

Action = audit.Action
AUDIT_FIELDS = (
    "business_entity", "scope", "store", "terminal", "regulatory_approval",
    "document_type", "prefix", "suffix", "number_start", "number_end",
    "next_number", "status", "effective_from", "effective_until",
    "replaces_series", "warning_threshold_1", "warning_threshold_2",
    "warning_threshold_3", "activated_at", "activated_by", "notes",
)
EDITABLE_FIELDS = {
    "business_entity", "scope", "store", "terminal", "regulatory_approval",
    "document_type", "prefix", "suffix", "number_start", "number_end",
    "next_number", "effective_from", "effective_until", "replaces_series",
    "warning_threshold_1", "warning_threshold_2", "warning_threshold_3", "notes",
}


def _require(user):
    if not getattr(user, "is_authenticated", False) or not user.has_perm("accounts.manage_invoice_series"):
        raise PermissionDenied


def _audit(series, user, request, old, message):
    new = audit.snapshot(series, AUDIT_FIELDS)
    before, after = audit.changed_fields(old, new)
    audit.record(Action.CONFIG, "sales", request=request, user=user, instance=series,
                 old=before, new=after, message=message)


@transaction.atomic
def create_invoice_series(*, user, data, request=None):
    _require(user)
    return _save_draft(user=user, data=data, request=request)


def _save_draft(*, user, data, request):
    unknown = set(data) - EDITABLE_FIELDS
    if unknown:
        raise ValidationError(f"Unsupported invoice-series fields: {', '.join(sorted(unknown))}.")
    series = InvoiceSeries(**data)
    if series.status != InvoiceSeries.Status.DRAFT:
        raise ValidationError("New invoice series must start as a draft.")
    series.full_clean()
    series.save()
    _audit(series, user, request, {}, "Invoice series created")
    return series


@transaction.atomic
def update_invoice_series(*, series_id, user, changes, request=None):
    _require(user)
    current = InvoiceSeries.objects.only("pk", "business_entity_id").get(pk=series_id)
    BusinessEntity.objects.select_for_update().get(pk=current.business_entity_id)
    series = InvoiceSeries.objects.select_for_update().get(pk=series_id)
    if series.status != InvoiceSeries.Status.DRAFT:
        raise ValidationError("Only draft invoice series can be edited. Use suspend/close and create a replacement for changes.")
    if set(changes) - EDITABLE_FIELDS:
        raise ValidationError("Series lifecycle fields must use their dedicated actions.")
    old = audit.snapshot(series, AUDIT_FIELDS)
    for key, value in changes.items():
        setattr(series, key, value)
    series.full_clean()
    series.save()
    _audit(series, user, request, old, "Invoice series configuration updated")
    return series


@transaction.atomic
def activate_invoice_series(*, series_id, user, request=None):
    _require(user)
    return _activate(series_id=series_id, user=user, request=request)


def _activate(*, series_id, user, request):
    current = InvoiceSeries.objects.only("pk", "business_entity_id").get(pk=series_id)
    # This parent-row lock serializes activations, including when the competing
    # series rows do not yet exist or belong to different branches.
    BusinessEntity.objects.select_for_update().get(pk=current.business_entity_id)
    series = InvoiceSeries.objects.select_for_update().select_related(
        "business_entity", "store", "terminal", "regulatory_approval",
    ).get(pk=series_id)
    if series.status != InvoiceSeries.Status.DRAFT:
        raise ValidationError("Only a draft invoice series can be activated.")
    approval = RegulatoryApproval.objects.select_for_update().get(pk=series.regulatory_approval_id)
    if approval.status != RegulatoryApproval.Status.VERIFIED or not approval.is_active:
        raise ValidationError("The linked regulatory approval must be verified and active.")
    today = timezone.localdate()
    if series.effective_from and series.effective_from > today:
        raise ValidationError("This invoice series is not yet effective.")
    if series.effective_until and series.effective_until < today:
        raise ValidationError("This invoice series has expired.")
    old = audit.snapshot(series, AUDIT_FIELDS)
    series.status = InvoiceSeries.Status.ACTIVE
    series.activated_at = timezone.now()
    series.activated_by = user
    series.full_clean()
    series.save()
    _audit(series, user, request, old, "Invoice series activated")
    return series


@transaction.atomic
def suspend_invoice_series(*, series_id, user, reason, request=None):
    return _change_series_status(
        series_id=series_id, user=user, target=InvoiceSeries.Status.SUSPENDED,
        reason=reason, request=request,
    )


@transaction.atomic
def close_invoice_series(*, series_id, user, reason, request=None):
    return _change_series_status(
        series_id=series_id, user=user, target=InvoiceSeries.Status.CLOSED,
        reason=reason, request=request,
    )


def _change_series_status(*, series_id, user, target, reason, request):
    _require(user)
    return _transition(series_id=series_id, user=user, target=target, reason=reason, request=request)


def _transition(*, series_id, user, target, reason, request):
    if not reason or not reason.strip():
        raise ValidationError({"notes": "Provide a reason for this status change."})
    current = InvoiceSeries.objects.only("pk", "business_entity_id").get(pk=series_id)
    BusinessEntity.objects.select_for_update().get(pk=current.business_entity_id)
    series = InvoiceSeries.objects.select_for_update().get(pk=series_id)
    allowed = {
        InvoiceSeries.Status.SUSPENDED: {InvoiceSeries.Status.ACTIVE},
        InvoiceSeries.Status.CLOSED: {InvoiceSeries.Status.ACTIVE, InvoiceSeries.Status.SUSPENDED,
                                       InvoiceSeries.Status.EXHAUSTED},
    }
    if series.status not in allowed[target]:
        raise ValidationError(f"A {series.status} series cannot be changed to {target}.")
    old = audit.snapshot(series, AUDIT_FIELDS)
    series.status = target
    series.notes = (series.notes + "\n" if series.notes else "") + reason.strip()
    series.notes = series.notes[-1000:]
    series.full_clean()
    series.save(update_fields=["status", "notes", "updated_at"])
    _audit(series, user, request, old, f"Invoice series {target}")
    return series


@transaction.atomic
def create_replacement_invoice_series(*, prior_series_id, user, data, request=None):
    _require(user)
    current = InvoiceSeries.objects.only("pk", "business_entity_id").get(pk=prior_series_id)
    BusinessEntity.objects.select_for_update().get(pk=current.business_entity_id)
    prior = InvoiceSeries.objects.select_for_update().get(pk=prior_series_id)
    if prior.status not in {InvoiceSeries.Status.ACTIVE, InvoiceSeries.Status.SUSPENDED,
                            InvoiceSeries.Status.EXHAUSTED, InvoiceSeries.Status.CLOSED}:
        raise ValidationError("A replacement can only be created for an established prior series.")
    values = {
        "business_entity": prior.business_entity,
        "scope": prior.scope,
        "store": prior.store,
        "terminal": prior.terminal,
        "document_type": prior.document_type,
        "prefix": prior.prefix,
        "suffix": prior.suffix,
        "number_start": data.get("number_start"),
        "number_end": data.get("number_end"),
        "next_number": data.get("number_start"),
        "regulatory_approval": data.get("regulatory_approval"),
        "effective_from": data.get("effective_from"),
        "effective_until": data.get("effective_until"),
        "warning_threshold_1": prior.warning_threshold_1,
        "warning_threshold_2": prior.warning_threshold_2,
        "warning_threshold_3": prior.warning_threshold_3,
        "replaces_series": prior,
        "notes": data.get("notes", ""),
    }
    series = InvoiceSeries(**values)
    series.full_clean()
    series.save()
    _audit(series, user, request, {}, f"Replacement invoice series created for #{prior.pk}")
    return series

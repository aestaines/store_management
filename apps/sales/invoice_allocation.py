"""Allocate only inside checkout's transaction, after locking the taxpayer."""
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone

from apps.stores.models import BusinessEntity, RegulatoryApproval, Store
from .models import InvoiceSeries, SaleInvoice


class AllocationError(Exception):
    pass


def lock_issuer(store, terminal):
    if not terminal:
        raise AllocationError("Select a POS terminal before issuing an invoice.")
    issuer = BusinessEntity.objects.select_for_update().filter(pk=store.business_entity_id, is_active=True).first()
    if not issuer or not Store.objects.select_for_update().filter(
            pk=store.pk, business_entity=issuer, is_active=True).exists():
        raise AllocationError("The selected branch cannot issue invoices.")
    return issuer


def _resolve(issuer, sale, *, lock=True):
    # An established narrower assignment prevents silent fallback after exhaustion.
    series = InvoiceSeries.objects.select_for_update() if lock else InvoiceSeries.objects
    candidates = series.filter(
        business_entity=issuer, document_type="sales_invoice",
    ).exclude(status=InvoiceSeries.Status.DRAFT).filter(
        Q(scope="terminal", terminal_id=sale.terminal_id, store_id=sale.store_id)
        | Q(scope="branch", store_id=sale.store_id, terminal=None)
        | Q(scope="taxpayer", store=None, terminal=None)
    ).order_by("pk")
    for scope in ("terminal", "branch", "taxpayer"):
        rows = list(candidates.filter(scope=scope, status="active")[:2])
        if len(rows) > 1:
            raise AllocationError("Multiple active sales invoice ranges match. Ask the owner to resolve the conflict.")
        if rows:
            return rows[0]
        if candidates.filter(scope=scope).exists():
            raise AllocationError("The assigned invoice range is unavailable or exhausted. Ask the owner to review it.")
    raise AllocationError("No active sales invoice series covers this terminal.")


def _validated(issuer, sale, *, lock):
    series = _resolve(issuer, sale, lock=lock)
    approvals = RegulatoryApproval.objects.select_for_update() if lock else RegulatoryApproval.objects
    approval = approvals.get(pk=series.regulatory_approval_id)
    series.regulatory_approval = approval
    today = timezone.localdate()
    if ((series.effective_from and today < series.effective_from)
            or (series.effective_until and today > series.effective_until)):
        raise AllocationError("The invoice series is outside its effective dates.")
    if (approval.scope == "taxpayer" and (approval.store_id or approval.terminal_id)
            or approval.scope == "branch" and approval.terminal_id
            or approval.scope == "terminal" and approval.store_id != sale.store_id):
        raise AllocationError("The invoice approval does not match this branch.")
    try:
        series.clean()
    except ValidationError as exc:
        raise AllocationError("The invoice series or its approval is invalid. Ask the owner to review it.") from exc
    sequence = series.next_number
    number = f"{series.prefix}{sequence}{series.suffix}"
    if SaleInvoice.objects.filter(business_entity=issuer, number=number).exists():
        raise AllocationError("This invoice number has already been issued. Review the series prefix and range.")
    return series, sequence, number


def readiness(store, terminal):
    from types import SimpleNamespace
    from django.conf import settings
    if store.business_entity_id not in settings.ERP_INVOICE_BUSINESS_IDS:
        return None
    try:
        _validated(store.business_entity, SimpleNamespace(store_id=store.pk, terminal_id=terminal.pk), lock=False)
    except AllocationError as exc:
        return str(exc)
    return ""


def allocate(issuer, sale):
    series, sequence, number = _validated(issuer, sale, lock=True)
    invoice = SaleInvoice.objects.create(sale=sale, series=series, business_entity=issuer,
                                         sequence=sequence, number=number)
    series.next_number += 1
    if sequence == series.number_end:
        series.status = InvoiceSeries.Status.EXHAUSTED
    series.save(update_fields=["next_number", "status", "updated_at"])
    return invoice

"""Calendar-aware presentation for established invoice series.

Keep lifecycle status intact: expiration is derived, never a silent transition
or an authorization to reopen, renumber, or reuse a series.
"""
from django.db.models import Case, CharField, DateField, F, Q, Value, When
from django.utils import timezone

from .models import InvoiceSeries

DISPLAY_CHOICES = (*InvoiceSeries.Status.choices, ("expired", "Expired"),
                   ("upcoming", "Upcoming"), ("unavailable", "Unavailable"))


def with_effective_status(rows, *, today=None):
    today = today or timezone.localdate()
    return rows.annotate(
        effective_status=Case(
            When(~Q(status=InvoiceSeries.Status.ACTIVE), then=F("status")),
            When(Q(effective_until__lt=today) | Q(regulatory_approval__valid_until__lt=today),
                 then=Value("expired")),
            When(~Q(regulatory_approval__status="verified") | Q(regulatory_approval__is_active=False),
                 then=Value("unavailable")),
            When(Q(effective_from__gt=today) | Q(regulatory_approval__valid_from__gt=today),
                 then=Value("upcoming")),
            When(next_number__gt=F("number_end"), then=Value("exhausted")),
            default=F("status"), output_field=CharField(),
        ),
        valid_through=Case(
            When(Q(effective_until__isnull=True) | Q(regulatory_approval__valid_until__lt=F("effective_until")),
                 then=F("regulatory_approval__valid_until")),
            default=F("effective_until"), output_field=DateField(),
        ),
    )


def blocking_reason(series, *, today=None):
    """Explain date/approval blockers before the allocator's full validation."""
    today = today or timezone.localdate()
    approval = series.regulatory_approval
    if series.effective_until and series.effective_until < today:
        return "The invoice series has expired. Ask the owner to review its authorization and set up a replacement."
    if approval.valid_until and approval.valid_until < today:
        return "The linked regulatory approval has expired. Ask the owner to review its authorization."
    if approval.status != "verified" or not approval.is_active:
        return "The linked regulatory approval is not verified and active. Ask the owner to review it."
    if series.effective_from and series.effective_from > today:
        return "The invoice series is not yet effective."
    if approval.valid_from and approval.valid_from > today:
        return "The linked regulatory approval is not yet effective."
    if series.next_number > series.number_end:
        return "The invoice series is exhausted. Ask the owner to set up a replacement."
    return ""

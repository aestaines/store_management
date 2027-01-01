"""Tiny table/list toolkit used by the generic list template."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

STATUS_COLORS = {
    **dict.fromkeys(("active", "verified", "approved", "fully_received", "received", "completed", "paid", "paid_from_drawer",
                     "applied", "in_stock", "available", "posted", "settled", "confirmed"), "success"),
    **dict.fromkeys(("pending", "pending_approval", "partial", "partially_received", "partially_returned", "short_closed",
                     "low_stock", "due_today", "awaiting_cash_payout", "unpaid", "requested", "awaiting_approval"), "warning"),
    **dict.fromkeys(("cancelled", "canceled", "rejected", "returned", "expired", "voided", "revoked",
                     "overdue", "out_of_stock", "discrepancy", "failed", "suspended", "unavailable"), "danger"),
    **dict.fromkeys(("in_transit", "open", "upcoming", "scheduled", "submitted", "processing"), "info"),
}
STATUS_ICONS = {
    "success": "circle-check", "warning": "clock", "danger": "circle-xmark",
    "info": "circle-info", "secondary": "circle-minus",
    "low_stock": "triangle-exclamation", "out_of_stock": "box-open",
    "in_transit": "truck", "draft": "file-pen", "overdue": "calendar-xmark",
}


def status_badge(label, value=None):
    key = str(value or label).lower().replace(" ", "_")
    color = STATUS_COLORS.get(key, "secondary")
    icon = STATUS_ICONS.get(key, STATUS_ICONS[color])
    return format_html(
        '<span class="badge text-bg-{}"><i class="fa-solid fa-{} me-1" aria-hidden="true"></i>{}</span>',
        color, icon, label,
    )


@dataclass
class Column:
    label: str
    attr: str
    kind: str = "text"      # text, money, qty, date, datetime, bool, status, link, badge
    align: str = "start"
    link: str = ""          # url name taking obj.pk, used when kind == "link"
    suffix: str = ""        # attribute path appended after the value (e.g. a unit)


def resolve(obj, path):
    for part in path.split("."):
        if obj is None:
            return None
        obj = obj.get(part) if isinstance(obj, dict) else getattr(obj, part, None)
        if callable(obj):
            obj = obj()
    return obj


def format_qty(value):
    try:
        text = format(Decimal(value), "f")
    except (InvalidOperation, TypeError, ValueError):
        return str(value)
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def format_money(value):
    try:
        return f"{Decimal(value):,.2f}"
    except (InvalidOperation, TypeError, ValueError):
        return str(value)


def render_cell(obj, col):
    value = resolve(obj, col.attr)
    if col.kind == "image":
        if value and getattr(value, "name", ""):
            try:
                image_alt = resolve(obj, "name") or str(obj)
                return format_html(
                    '<button type="button" class="product-image-preview" '
                    'data-bs-toggle="modal" data-bs-target="#productImagePreviewModal" '
                    'data-image-url="{}" data-image-alt="{}" aria-label="Preview image of {}">'
                    '<img src="{}" alt="{}" class="table-product-image" loading="lazy">'
                    '</button>',
                    value.url,
                    image_alt,
                    image_alt,
                    value.url,
                    image_alt,
                )
            except (ValueError, OSError):
                pass

        return format_html(
            '<span class="table-product-image-placeholder">'
            '<i class="fa-solid fa-box-open"></i>'
            '</span>'
        )
    
    
    if col.kind == "bool":
        return format_html(
            '<span class="badge text-bg-{}">{}</span>',
            "success" if value else "secondary",
            "Active" if value else "Inactive",
        )
    if col.kind == "setting":
        return format_html(
            '<span class="badge text-bg-{}">{}</span>',
            "success" if value else "secondary",
            "On" if value else "Off",
        )
    if value is None or value == "":
        return "-"
    if col.kind == "money":
        return format_money(value)
    if col.kind == "promotion_money":
        return f"₱{format_money(value)}"
    if col.kind == "discount":
        discount_type = resolve(obj, "discount_type")

        if discount_type == "percent":
            return f"{format_qty(value)}%"

        if discount_type == "amount":
            return f"₱{format_money(value)}"

        return str(value)
    if col.kind == "qty":
        text = format_qty(value)
        suffix = resolve(obj, col.suffix) if col.suffix else ""
        return f"{text} {suffix}".strip()
    if col.kind == "date":
        return value.strftime("%b %d, %Y")
    if col.kind == "datetime":
        return timezone.localtime(value).strftime("%b %d, %Y %H:%M")
    if col.kind == "product_category":
        if obj.requires_batches:
            return format_html('{} <span class="badge text-bg-info">{}</span>', value,
                               "Expiry required" if obj.requires_expiry else "Batch only")
        return value
    if col.kind == "status":
        return status_badge(str(value).replace("_", " ").title())
    if col.kind == "status_label":
        return status_badge(value) if value != "—" else value
    if col.kind == "badge":
        return format_html('<span class="badge text-bg-light border text-secondary-emphasis">{}</span>', value)
    if col.kind == "stock":
        quantity = format_qty(value)
        reorder_level = resolve(obj, "reorder_level")
        try:
            numeric_value = Decimal(value)
            threshold = Decimal(reorder_level or 0)
        except (InvalidOperation, TypeError, ValueError):
            numeric_value = Decimal("0")
            threshold = Decimal("0")
        if numeric_value <= 0:
            color, icon = "text-bg-danger-subtle text-danger-emphasis", "fa-circle-xmark"
        elif numeric_value <= threshold:
            color, icon = "text-bg-warning-subtle text-warning-emphasis", "fa-triangle-exclamation"
        else:
            color, icon = "text-bg-success-subtle text-success-emphasis", "fa-circle-check"
        unit = resolve(obj, col.suffix) if col.suffix else ""
        return format_html(
            '<span class="badge rounded-pill {}"><i class="fa-solid {} me-1"></i>{}</span> '
            '<span class="badge text-bg-light border text-secondary-emphasis">{}</span>',
            color, icon, quantity, unit or "—",
        )
    if col.kind == "tax_type":
        key = str(resolve(obj, "tax_type") or "").lower()
        styles = {
            "vat": ("info", "fa-percent"),
            "exempt": ("success", "fa-leaf"),
            "zero": ("primary", "fa-circle-dot"),
        }
        color, icon = styles.get(key, ("secondary", "fa-tag"))
        return format_html(
            '<span class="badge text-bg-{}"><i class="fa-solid {} me-1"></i>{}</span>',
            color, icon, value,
        )
    if col.kind == "link":
        return format_html('<a href="{}" class="text-decoration-none fw-semibold">{}</a>',
                           reverse(col.link, args=[obj.pk]), value)
    
    if col.kind == "promotion_status":
        colors = {
            "active": "success",
            "scheduled": "info",
            "expiring_soon": "warning",
            "expired": "danger",
            "inactive": "secondary",
        }

        labels = {
            "active": "Active",
            "scheduled": "Scheduled",
            "expiring_soon": "Expiring Soon",
            "expired": "Expired",
            "inactive": "Inactive",
        }

        key = str(value).lower()

        return format_html(
            '<span class="badge text-bg-{}">{}</span>',
            colors.get(key, "secondary"),
            labels.get(key, key.title()),
        )

    return str(value)



def choice_filter(request, name, label, choices):
    """Build a <select> filter description for generic_list.html."""
    return {"name": name, "label": label, "options": list(choices), "selected": request.GET.get(name, "")}


def visible_actions(user, actions):
    return [a for a in actions if not a.get("perm") or user.has_perm(a["perm"])]

"""Presentation only: partition the actual authorized form without changing validation."""
from django import template
from django.forms import Textarea

register = template.Library()

REQUIRED_ORDER = (
    "name", "sku", "category", "base_unit", "selling_price", "cost_price",
    "wholesale_price", "tax_type", "min_stock_level", "reorder_level",
)
PRODUCT_TABS = (
    ("details", "Details", "fa-tag", "", ("subcategory", "brand", "description")),
    ("pricing", "Pricing & codes", "fa-barcode", "", ("sku", "barcode", "generate_barcode", "cost_price", "wholesale_price")),
    ("units", "Units", "fa-scale-balanced", "Set purchase and selling units only when they differ from the stock unit.",
     ("base_unit", "confirm_unit", "purchase_unit", "selling_unit")),
    ("inventory", "Inventory & POS", "fa-boxes-stacked", "", ("min_stock_level", "reorder_level", "track_expiry", "track_batches", "made_to_order", "featured", "is_active")),
    ("discounts", "Discounts", "fa-receipt", "Enable statutory discounts only for eligible products.",
     ("tax_type", "is_sc_pwd_20_eligible", "is_bnpc_5_eligible")),
    ("media", "Media", "fa-image", "", ("image",)),
)
VARIANT_TABS = (
    ("attributes", "Size & color", "fa-palette", "Leave blank for products without these options.", ("size", "color")),
    ("pricing", "Pricing & codes", "fa-barcode", "", ("cost_price", "wholesale_price", "barcode", "generate_barcode")),
    ("selling", "Selling & weighing", "fa-scale-balanced", "Standard suits most packaged goods, clothing and shoes. Configure measured sales and scale labels only when needed.",
     ("measure_mode", "pack_mode", "order_minutes", "pack_pricing", "prevent_repack", "scale_prefix", "scale_plu", "scale_value")),
    ("media", "Media", "fa-image", "", ("image",)),
    ("availability", "Availability", "fa-toggle-on", "", ("is_active",)),
)


def item(field):
    if isinstance(field.field.widget, Textarea):
        field.field.widget.attrs["rows"] = 3
    return {
        "field": field,
        "wide": field.name in {"name", "description", "image", "confirm_unit"}
                or isinstance(field.field.widget, Textarea),
    }


@register.simple_tag
def catalog_editor_layout(form, kind):
    """Every visible bound field appears exactly once, including future fields."""
    fields = {f.name: f for f in form.visible_fields()}
    required_names = [name for name in REQUIRED_ORDER if name in fields and fields[name].field.required]
    required_names += [name for name, field in fields.items()
                       if field.field.required and name not in required_names]
    required = [item(fields.pop(name)) for name in required_names]
    groups = VARIANT_TABS if kind == "variant" else PRODUCT_TABS
    tabs = []
    for key, label, icon, hint, names in groups:
        group = [item(fields.pop(name)) for name in names if name in fields]
        if group:
            tabs.append(dict(key=key, label=label, icon=icon, hint=hint, items=group,
                             errors=sum(len(entry["field"].errors) for entry in group)))
    if fields:
        group = [item(field) for field in fields.values()]
        tabs.append(dict(key="more", label="More settings", icon="fa-gear", hint="", items=group,
                         errors=sum(len(entry["field"].errors) for entry in group)))
    active = next((tab for tab in tabs if tab["errors"]), tabs[0] if tabs else None)
    return dict(required=required, tabs=tabs, active=active["key"] if active else "",
                errors=[field for field in form.visible_fields() if field.errors])

from django import template

from apps.core.tables import format_money, format_qty, render_cell as _render_cell, resolve

register = template.Library()


@register.simple_tag
def render_cell(obj, col):
    return _render_cell(obj, col)


@register.filter
def attr(obj, path):
    return resolve(obj, path)


@register.filter
def qty(value):
    return format_qty(value)


@register.simple_tag(takes_context=True)
def money(context, value):
    return f"{context.get('CURRENCY', '₱')}{format_money(value)}"


@register.filter
def cellfmt(value):
    """Format a report cell for display."""
    from decimal import Decimal

    if isinstance(value, Decimal):
        return format_money(value)
    if value is None:
        return "-"
    return value

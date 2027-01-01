from django import template

from apps.core.tables import format_money, format_qty, render_cell as _render_cell, resolve, status_badge

register = template.Library()
register.simple_tag(status_badge)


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


@register.simple_tag
def usage_blocker(obj):
    from apps.core.lifecycle import reason
    return reason(obj)


@register.filter
def mail_text(value):
    """Only produce fixed presentation tags. User-supplied HTML remains escaped."""
    import re
    from django.utils.html import format_html, format_html_join

    tags = {"**": "<strong>{}</strong>", "__": "<u>{}</u>", "~~": "<em>{}</em>"}
    tokens = re.split(r"(\*\*[^*\n]+\*\*|__[^_\n]+__|~~[^~\n]+~~|\n)", value)
    parts = []
    for i, token in enumerate(tokens):
        if i % 2 == 0:
            parts.append(token)
        elif token == "\n":
            parts.append(format_html("<br>{}", ""))
        else:
            parts.append(format_html(tags[token[:2]], token[2:-2]))
    return format_html_join("", "{}", ((part,) for part in parts))

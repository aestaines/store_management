from django import forms
from django.core.exceptions import PermissionDenied


def date_range(request, rows, field):
    options = {"date_filters": True}
    for key, lookup in (("from", "gte"), ("to", "lte")):
        raw = request.GET.get(key, "")
        options["date_" + key] = raw
        if raw:
            try:
                day = forms.DateField(input_formats=["%Y-%m-%d"]).clean(raw)
            except forms.ValidationError:
                rows = rows.none()
            else:
                rows = rows.filter(**{field + "__" + lookup: day})
    return rows, options


def selected_id(request, key, choices):
    value = request.GET.get(key)
    if not value:
        return None
    if len(request.GET.getlist(key)) != 1 or value not in {str(pk) for pk, _ in choices}:
        raise PermissionDenied("Selection unavailable in this workspace.")
    return int(value)

"""Helpers that keep simple create/edit views short and consistent."""
from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect, render

from apps.audit_logs import services as audit

Action = audit.Action


def save_form_with_audit(request, form, *, module, fields, old=None, label="Record"):
    created = form.instance.pk is None
    with transaction.atomic():
        obj = form.save()
        new = audit.snapshot(obj, fields)
        if created:
            audit.record(Action.CREATE, module, request=request, instance=obj, new=new, message=f"{label} created")
        else:
            o, n = audit.changed_fields(old or {}, new)
            if n:
                audit.record(Action.UPDATE, module, request=request, instance=obj, old=o, new=n,
                             message=f"{label} updated")
    return obj


def model_form_view(request, form_class, instance, *, module, fields, label, success_url, title,
                    back_url, submit_label="Save", subtitle="", **form_kwargs):
    """GET shows the form; a valid POST saves, audits, flashes a message and redirects."""
    old = audit.snapshot(instance, fields) if instance is not None and instance.pk else {}
    form = form_class(request.POST or None, request.FILES or None, instance=instance, **form_kwargs)
    if request.method == "POST" and form.is_valid():
        obj = save_form_with_audit(request, form, module=module, fields=fields, old=old, label=label)
        messages.success(request, f"{label} '{obj}' was saved.")
        return redirect(success_url(obj) if callable(success_url) else success_url)
    return render(request, "form_page.html", {
        "form": form, "title": title, "back_url": back_url, "submit_label": submit_label, "subtitle": subtitle,
    })


def list_context(request, **kwargs):
    base = {"icon": "fa-list", "create_url": None, "create_label": "Add", "actions": [], "filters": [],
            "q": request.GET.get("q", ""), "search_placeholder": "Search", "empty_text": "Nothing here yet.",
            "toolbar": [], "searchable": True, "footer": None}
    base.update(kwargs)
    return base


def apply_search(queryset, text, fields):
    from django.db.models import Q

    text = (text or "").strip()
    if not text:
        return queryset
    query = Q()
    for name in fields:
        query |= Q(**{f"{name}__icontains": text})
    return queryset.filter(query)



def render_list(request, queryset, **kwargs):
    """Paginate queryset and render generic_list.html."""
    
    template_name = kwargs.pop("template_name", "generic_list.html")
    
    from .tables import visible_actions
    from .utils import paginate

    default_per_page = kwargs.pop("per_page", 25)
    allowed_page_sizes = [10, 25, 50, 100]

    try:
        per_page = int(request.GET.get("per_page", default_per_page))
    except (TypeError, ValueError):
        per_page = default_per_page

    if per_page not in allowed_page_sizes:
        per_page = default_per_page

    from .lifecycle import annotate_usage
    if any(a.get("url", "").endswith("_toggle") for a in kwargs.get("actions", [])):
        queryset = annotate_usage(queryset)
    if any(a.get("url", "").endswith(("_delete", ":delete")) for a in kwargs.get("actions", [])):
        queryset = annotate_usage(queryset, deleting=True)
    page_obj, querystring = paginate(
        request,
        queryset,
        per_page=per_page,
    )

    ctx = list_context(request, **kwargs)
    ctx.update(
        page_obj=page_obj,
        querystring=querystring,
        per_page=per_page,
        per_page_options=allowed_page_sizes,
        page_range=page_obj.paginator.get_elided_page_range(
            page_obj.number,
            on_each_side=2,
            on_ends=1,
        ),
    )

    ctx["actions"] = visible_actions(request.user, ctx["actions"])

    return render(request, template_name, ctx)



def delete_with_audit(request, obj, *, module, label, fields=()):
    """Delete an object unless something still protects it. Returns True when deleted."""
    from django.db.models import ProtectedError, RestrictedError

    from .lifecycle import blocked
    if blocked(request, obj, deleting=True):
        return False
    text = str(obj)
    old = audit.snapshot(obj, fields) if fields else {}
    try:
        with transaction.atomic():
            audit.record(Action.DELETE, module, request=request, instance=obj, old=old,
                         message=f"{label} '{text}' deleted")
            obj.delete()
    except (ProtectedError, RestrictedError):
        messages.error(request, f"{label} '{text}' is in use and can't be deleted. Deactivate it instead.")
        return False
    messages.success(request, f"{label} '{text}' was deleted.")
    return True

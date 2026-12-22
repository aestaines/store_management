"""Administrator page configuration preview; no live authorization changes."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .administrator_page_editor import administrator_page_editor
from .administrator_page_forms import AdministratorPageAccessForm


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def editor(request, business_id, membership_id):
    context = administrator_page_editor(
        actor=request.user, business_id=business_id, membership_id=membership_id,
    )
    form = AdministratorPageAccessForm(
        request.POST if request.method == "POST" else None,
        actor=request.user, business_id=business_id, editor=context,
    )
    if request.method == "POST" and form.is_valid():
        try:
            form.save()
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Administrator page configuration saved.")
            return redirect("stores:administrator_pages", business_id, membership_id)
    selected = set(form["pages"].value() or [])
    for group in context["groups"]:
        for page in group["pages"]:
            page["selected"] = page["key"] in selected
    return render(request, "stores/administrator_page_editor.html", {
        "editor": context, "form": form, "business_id": business_id,
    })

"""Owner-only page editor preview; not wired into live navigation."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .page_editor import position_page_editor
from .page_editor_forms import PositionPageAccessForm


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def editor(request, business_id, position_id):
    context = position_page_editor(actor=request.user, business_id=business_id, position_id=position_id)
    form = PositionPageAccessForm(
        request.POST if request.method == "POST" else None,
        actor=request.user, business_id=business_id, editor=context,
    )
    if request.method == "POST" and form.is_valid():
        try:
            form.save()
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Position page configuration saved.")
            return redirect("organization:position_pages", business_id, position_id)
    selected = set(form["pages"].value() or [])
    for group in context["groups"]:
        for page in group["pages"]:
            page["selected"] = page["key"] in selected
    return render(request, "organization/page_editor.html", {
        "editor": context, "form": form, "business_id": business_id,
    })

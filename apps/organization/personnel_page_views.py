from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .personnel_page_editor import personnel_page_editor
from .personnel_page_forms import PersonnelPageAccessForm


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def editor(request, business_id, membership_id):
    model = personnel_page_editor(
        actor=request.user, business_id=business_id, membership_id=membership_id,
    )
    form = PersonnelPageAccessForm(
        request.POST if request.method == "POST" else None,
        actor=request.user, business_id=business_id, editor=model,
    )
    if request.method == "POST" and form.is_valid():
        try:
            form.save()
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Individual page access updated.")
            return redirect("organization:personnel_pages", business_id, membership_id)
    for group in model["groups"]:
        for page in group["pages"]:
            page["field"] = form[form.page_fields[page["key"]]]
    return render(request, "organization/personnel_page_editor.html", {
        "editor": model, "form": form, "business_id": business_id,
    })

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods
from .models import AccountAppearance


@login_required
@require_http_methods(["GET", "POST"])
def appearance(request):
    preference = AccountAppearance.objects.filter(user=request.user).first()
    if request.method == "POST":
        palette = request.POST.get("palette")
        mode = request.POST.get("mode")
        if request.POST.get("action") == "reset":
            palette, mode = AccountAppearance.Palette.SIGNATURE, AccountAppearance.Mode.LIGHT
        if palette not in AccountAppearance.Palette.values or mode not in AccountAppearance.Mode.values:
            messages.error(request, "Choose a valid appearance setting.")
            return redirect("accounts:appearance")
        AccountAppearance.objects.update_or_create(user=request.user, defaults={"palette": palette, "mode": mode})
        messages.success(request, "Appearance preferences saved.")
        return redirect("accounts:appearance")
    return render(request, "accounts/appearance.html", {
        "preference": preference or AccountAppearance(),
        "palettes": AccountAppearance.Palette.choices, "modes": AccountAppearance.Mode.choices,
    })

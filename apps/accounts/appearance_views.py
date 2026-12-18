from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
from .models import AccountAppearance


@login_required
@require_http_methods(["GET", "POST"])
def appearance(request):
    preference = AccountAppearance.objects.filter(user=request.user).first()
    if request.method == "POST":
        if request.POST.get("action") == "toggle":
            mode = request.POST.get("mode")
            if mode not in (AccountAppearance.Mode.LIGHT, AccountAppearance.Mode.DARK):
                return JsonResponse({"error": "Invalid mode"}, status=400)
            saved, _ = AccountAppearance.objects.update_or_create(user=request.user, defaults={"mode": mode})
            return JsonResponse({"mode": mode, "palette": saved.palette})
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

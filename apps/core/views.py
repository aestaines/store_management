from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render


def home(request):
    if request.user.is_authenticated:
        return redirect("dashboard:index")
    from .models import MarketApplication

    products = MarketApplication.objects.filter(visible=True, featured=True)[:6]
    return render(request, "landing.html", {"products": products, "show_demo": MarketApplication.objects.filter(visible=True, slug="pos").exists()})


@login_required
def help_center(request):
    """Show practical help for workflows currently available in the system."""
    from .context import app_context
    from .help_registry import help_context

    # Use the same request-local permission decisions as the sidebar.
    ctx = request._store_entry_context = app_context(request)
    return render(request, "core/help_center.html", help_context(request, ctx))

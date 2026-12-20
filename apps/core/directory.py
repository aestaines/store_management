"""Public application listings, independent of pricing and the runtime module registry."""
from django import forms
from django.contrib import messages
from django.db import transaction
from django.db.models import Case, Count, Q, Value, When
from django.forms.models import model_to_dict
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from apps.audit_logs.services import Action, record
from .models import MarketApplication
from .subscriptions import platform_only
from .utils import listing_pagination


def _listing(request, rows):
    q = request.GET.get("q", "").strip()[:100]
    category = request.GET.get("category", "")
    release = request.GET.get("release", "")
    if q:
        rows = rows.filter(Q(name__icontains=q) | Q(summary__icontains=q) | Q(features__icontains=q))
    if category in dict(MarketApplication.CATEGORIES):
        rows = rows.filter(category=category)
    if release in dict(MarketApplication.RELEASES):
        rows = rows.filter(release=release)
    order = ["position", "name", "pk"]
    if q:
        order.insert(0, Case(When(name__iexact=q, then=Value(0)), default=Value(1)))
    return rows.order_by(*order), {"q": q, "category": category, "release": release,
                  "categories": MarketApplication.CATEGORIES, "releases": MarketApplication.RELEASES}


@require_GET
def directory(request):
    rows, filters = _listing(request, MarketApplication.objects.filter(visible=True))
    return render(request, "public/directory.html", {**filters, "products": rows})


@require_GET
def detail(request, slug):
    public = MarketApplication.objects.filter(visible=True)
    product = get_object_or_404(public, slug=slug)
    related = public.filter(category=product.category).exclude(pk=product.pk)[:3]
    return render(request, "public/application.html", {"product": product, "related": related})


@platform_only
@require_GET
def manage(request):
    rows, filters = _listing(request, MarketApplication.objects.annotate(interest=Count("inquiries")))
    return render(request, "core/subscriptions/applications.html", {
        **filters, **listing_pagination(request, rows), "initialized": True,
    })


class ListingForm(forms.ModelForm):
    class Meta:
        model = MarketApplication
        fields = ("name", "slug", "category", "icon", "summary", "features", "release", "position", "featured", "visible")
        widgets = {"features": forms.Textarea(attrs={"rows": 5})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["slug"].disabled = True
        for field in self.fields.values():
            field.widget.attrs["class"] = ("form-check-input" if isinstance(field, forms.BooleanField)
                                           else "form-select" if isinstance(field.widget, forms.Select)
                                           else "form-control")


@platform_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def edit(request, pk=None):
    item = get_object_or_404(MarketApplication.objects.select_for_update(), pk=pk) if pk else None
    before = model_to_dict(item) if item else {}
    form = ListingForm(request.POST if request.method == "POST" else None, instance=item)
    if form.is_valid():
        item = form.save()
        record(Action.CONFIG, "core", request=request, instance=item, old=before, new=model_to_dict(item),
               message="Updated public application directory.")
        messages.success(request, "Application listing saved.")
        return redirect("core:applications")
    return render(request, "core/subscriptions/application_form.html", {"form": form, "editing": bool(pk)})

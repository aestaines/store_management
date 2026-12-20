"""Public ERP pages and manually reviewed registration requests."""
from django import forms
from django.contrib import messages
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.audit_logs.services import Action, record
from .models import MarketApplication, RegistrationRequest, SubscriptionPlan
from .subscriptions import platform_only
from .utils import listing_pagination


def offers():
    return SubscriptionPlan.objects.filter(is_public=True, is_active=True, price__gt=0).order_by("display_order", "price", "code", "-version")


def caption(plan):
    return f"{plan.public_name} · {plan.terms}"


class OfferChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return caption(obj)


class RequestForm(forms.Form):
    business = forms.CharField(label="Store or business name", max_length=150)
    contact = forms.CharField(label="Your name", max_length=100)
    email = forms.EmailField(label="Contact email", max_length=254)
    branches = forms.IntegerField(label="Number of branches", min_value=1, max_value=9999, initial=1)
    plan = OfferChoice(queryset=offers(), label="Preferred plan", empty_label="Help me choose", required=False)
    consent = forms.BooleanField(label="I agree that AESBizNiz may store these details and contact me about setup.")


@require_GET
def pricing(request):
    return render(request, "public/pricing.html", {"plans": offers().prefetch_related("modules")})


@never_cache
@require_http_methods(["GET", "POST"])
def register(request, slug=None):
    product = get_object_or_404(MarketApplication, slug=slug, visible=True) if slug else None
    form = RequestForm(request.POST if request.method == "POST" else None, initial={"plan": request.GET.get("plan")})
    if product:
        del form.fields["plan"]
        form.fields["consent"].label = "I agree that AESBizNiz may store these details and contact me about this application."
        form.fields["business"].label = "Business name"
    if request.method == "POST":
        key = "registration:" + request.META.get("REMOTE_ADDR", "unknown")
        cache.add(key, 0, 600)
        if cache.incr(key) > 10:
            return HttpResponse("Please wait ten minutes before trying again.", status=429)
        if form.is_valid():
            data = form.cleaned_data
            plan = data.get("plan")
            RegistrationRequest.objects.get_or_create(
                application=product, requested_release=product.release if product else "",
                business=data["business"], contact=data["contact"], email=data["email"].lower(),
                branches=data["branches"], requested_terms=(f"{product.name} · {product.action}" if product else caption(plan) if plan else ""),
                status="new")
            return redirect("interest_received" if product else "registration_received")
    return render(request, "public/register.html", {"form": form, "product": product})


@platform_only
@require_POST
@transaction.atomic
def visibility(request, pk):
    plan = get_object_or_404(SubscriptionPlan.objects.select_for_update(), pk=pk)
    action = request.POST.get("visibility")
    if action not in ("show", "hide"):
        return HttpResponseBadRequest()
    if action == "show" and not (plan.is_active and plan.price):
        messages.error(request, "Choose an active, priced plan for public pricing.")
    elif plan.is_public != (action == "show"):
        plan.is_public = action == "show"
        plan.save(update_fields=["is_public"])
        record(Action.CONFIG, "core", request=request, instance=plan, new={"is_public": plan.is_public},
               message="Updated public pricing visibility.")
        messages.success(request, "Public pricing updated.")
    return redirect("core:subscription_plans")


@platform_only
@require_GET
def requests(request):
    rows = RegistrationRequest.objects.order_by("-created_at", "-pk")
    application = request.GET.get("application", "")[:50]
    if application:
        rows = rows.filter(application__slug=application)
    q = request.GET.get("q", "").strip()[:150]
    status = request.GET.get("status", "")
    choices = RegistrationRequest._meta.get_field("status").choices
    if q:
        rows = rows.filter(Q(business__icontains=q) | Q(contact__icontains=q) | Q(email__icontains=q) | Q(requested_terms__icontains=q))
    if status in dict(choices):
        rows = rows.filter(status=status)
    return render(request, "core/subscriptions/requests.html", {
        **listing_pagination(request, rows), "q": q, "status": status, "choices": choices, "initialized": True,
        "application": application, "applications": MarketApplication.objects.all(),
    })


@platform_only
@require_POST
@transaction.atomic
def update_request(request, pk):
    lead = get_object_or_404(RegistrationRequest.objects.select_for_update(), pk=pk)
    status = request.POST.get("status")
    if status not in dict(RegistrationRequest._meta.get_field("status").choices):
        return HttpResponseBadRequest()
    before = lead.status
    lead.status = status
    lead.save(update_fields=["status", "updated_at"])
    record(Action.CONFIG, "core", request=request, instance=lead, old={"status": before}, new={"status": status},
           message="Updated registration request.")
    return redirect("core:requests")

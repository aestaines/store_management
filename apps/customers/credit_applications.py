"""Optional, documented credit applications; approval is an explicit owner operation."""
from contextlib import contextmanager
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.audit_logs import services as audit
from apps.core import store_customers, store_obligations
from apps.core.action_registry import CATALOG, CUSTOMERS, OBLIGATIONS
from apps.core.entitlements import module_status
from apps.core.forms import BootstrapFormMixin
from apps.core.notices import notify_business
from apps.core.operational_workspace import require_operational_workspace
from apps.core.runtime_authorization import authorized_runtime_transaction
from apps.core.runtime_module_security import coordinated_runtime_transaction
from apps.stores.business_workspace_session import current_workspace
from . import credit, discovery_policy, discovery_views, portal_policy, portal_uploads
from .models import (CreditApplication, Customer, CustomerCreditPolicy, CustomerPortalProfile,
                     CustomerRelationship, CustomerStorefront)


def open_for(actor, row):
    return bool(portal_policy.buyer_allowed(actor) and credit.enabled() and store_obligations.enabled()
                and store_obligations.synchronized("obligations.receivables")
                and row.accept_credit_applications and row.business.primary_owner_id != actor.pk
                and discovery_policy.eligible(row)
                and module_status(business_id=row.business_id, branch_id=row.branch_id, key=OBLIGATIONS).ready
                and not CustomerRelationship.objects.filter(business_id=row.business_id, profile__user=actor).filter(
                    Q(status="suspended") | Q(status="approved", customer__is_active=False)).exists())


class ApplicationForm(BootstrapFormMixin, forms.Form):
    name = forms.CharField(max_length=150, label="Your name or business name")
    requested_limit = forms.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
    requested_terms = forms.IntegerField(min_value=1, max_value=365, label="Requested payment term (days)")
    purpose = forms.CharField(max_length=500, widget=forms.Textarea(attrs={"rows": 3}))
    document = forms.FileField(label="Supporting document", help_text="One PDF (multiple pages allowed), JPEG, PNG or WebP, up to 10 MB.")


class ReviewForm(BootstrapFormMixin, forms.Form):
    customer = forms.ModelChoiceField(queryset=Customer.objects.none(), required=False,
                                     label="Link existing customer (leave blank to create a new one)")
    approved_limit = forms.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
    approved_terms = forms.IntegerField(min_value=1, max_value=365, label="Approved payment term (days)")
    note = forms.CharField(max_length=500, widget=forms.Textarea(attrs={"rows": 2}), required=False)

    def __init__(self, *args, business_id, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = Customer.objects.filter(business_entity_id=business_id,
            is_active=True, portal_relationship__isnull=True).order_by("name")


def strict_post(request, allowed, files=()):
    if (request.GET or set(request.POST) - (set(allowed) | {"csrfmiddlewaretoken"})
            or any(len(v) != 1 for _, v in request.POST.lists())
            or set(request.FILES) - set(files) or any(len(v) != 1 for _, v in request.FILES.lists())):
        raise PermissionDenied


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def apply(request, pk):
    discovery_views.buyer(request)
    initial = discovery_views.seller(request, pk)
    if not open_for(request.user, initial):
        raise PermissionDenied("Credit applications are not available for this storefront.")
    form = ApplicationForm(request.POST if request.method == "POST" else None,
                           request.FILES if request.method == "POST" else None,
                           initial={"name": request.user.display_name, "requested_terms": 30})
    if request.method == "POST":
        strict_post(request, {"name", "requested_limit", "requested_terms", "purpose"}, {"document"})
        if form.is_valid():
            key = None
            try:
                with coordinated_runtime_transaction(initial.business_id, (CATALOG, CUSTOMERS, OBLIGATIONS)) as business:
                    row = discovery_views.seller(request, pk)
                    if row.business_id != business.pk or not open_for(request.user, row):
                        raise PermissionDenied
                    if CreditApplication.objects.filter(storefront=row, buyer=request.user, status="pending").exists():
                        raise ValidationError("You already have an application under review.")
                    if CustomerRelationship.objects.filter(business=business, profile__user=request.user,
                            status="approved", customer__business_entity=business, customer__is_active=True,
                            customer__credit_policy__credit_enabled=True).exists():
                        raise ValidationError("An account already has credit. Contact the seller to review its terms.")
                    values = form.cleaned_data
                    data, ext = portal_uploads.validated(values["document"])
                    key = portal_uploads.save("credit", data, ext)
                    app = CreditApplication.objects.create(storefront=row, buyer=request.user, branch=row.branch,
                        currency=row.branch.currency_symbol, name=values["name"], requested_limit=values["requested_limit"],
                        requested_terms=values["requested_terms"], purpose=values["purpose"], document_key=key)
                    audit.record(audit.Action.CREATE, "customers", request=request, instance=app,
                                 new={"status": app.status}, message="Credit application submitted")
                    notify_business(business, "customer_credit", "New credit application", f"Credit application #{app.pk} requires review.")
                messages.success(request, "Credit application sent for seller review.")
                return redirect("customer_portal:credit_history")
            except ValidationError as exc:
                if key:
                    portal_uploads.storage().delete(key)
                form.add_error(None, exc)
            except Exception:
                if key:
                    portal_uploads.storage().delete(key)
                raise
    return render(request, "customer_portal/credit_apply.html", {"form": form, "storefront": initial,
        "portal_only": portal_policy.portal_only(request.user), "discovery": True})


@login_required
@never_cache
@require_GET
def history(request):
    if not portal_policy.buyer_allowed(request.user):
        raise PermissionDenied
    rows = CreditApplication.objects.filter(buyer=request.user).select_related("storefront")
    return render(request, "customer_portal/credit_history.html", {"page": Paginator(rows, 25).get_page(request.GET.get("page")),
        "portal_only": portal_policy.portal_only(request.user), "discovery": discovery_policy.enabled()})


@contextmanager
def owner_access(request):
    scope = current_workspace(request.user, request.session)
    if not credit.owner_allowed(request.user, scope) or not store_customers.visible(request.user, scope, store_customers.UPDATE):
        raise PermissionDenied
    with authorized_runtime_transaction(actor=request.user, business_id=scope.business_id, branch_id=scope.branch_id,
            page_key=store_customers.PAGE.key, contracts=(store_customers.VIEW, store_customers.UPDATE),
            additional_modules=(OBLIGATIONS, CATALOG)) as business:
        if (business.primary_owner_id != request.user.pk or not credit.owner_allowed(request.user, scope)
                or require_operational_workspace(request, revision=scope.revision) != scope):
            raise PermissionDenied
        if request.method == "POST" and request.POST.get("workspace_revision") != scope.revision:
            raise PermissionDenied
        yield scope, business


def applications(scope):
    return CreditApplication.objects.filter(storefront__business_id=scope.business_id,
        branch_id=scope.branch_id, branch__business_entity_id=scope.business_id).select_related("storefront", "buyer", "branch")


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def manage(request):
    with owner_access(request) as (scope, business):
        storefront = CustomerStorefront.objects.select_for_update().filter(business=business, branch_id=scope.branch_id).first()
        if request.method == "POST":
            strict_post(request, {"workspace_revision", "enabled", "offer"})
            if not storefront or len(request.POST.get("offer", "")) > 500:
                raise PermissionDenied
            storefront.accept_credit_applications = request.POST.get("enabled") == "on"
            storefront.credit_offer = request.POST.get("offer", "").strip()
            storefront.save(update_fields=["accept_credit_applications", "credit_offer", "updated_at"])
            audit.record(audit.Action.CONFIG, "customers", request=request, instance=storefront,
                         new={"accept_credit_applications": storefront.accept_credit_applications}, message="Credit application settings updated")
            messages.success(request, "Credit application settings saved.")
            return redirect("customer_portal:credit_manage")
        page = Paginator(applications(scope), 25).get_page(request.GET.get("page"))
        return render(request, "customer_portal/credit_manage.html", {"storefront": storefront, "page": page, "revision": scope.revision})


def approve(request, scope, business, app, form):
    if not portal_policy.buyer_allowed(app.buyer) or app.buyer_id == request.user.pk or app.currency != app.branch.currency_symbol:
        raise ValidationError("Buyer or original currency is unavailable.")
    if not app.document_key.startswith("credit/") or not portal_uploads.storage().exists(app.document_key):
        raise ValidationError("The supporting document is unavailable. Do not approve until it can be reviewed.")
    profile, _ = CustomerPortalProfile.objects.get_or_create(user=app.buyer)
    relation = CustomerRelationship.objects.select_for_update().filter(profile=profile, business=business).first()
    if relation and relation.status == "suspended":
        raise ValidationError("Review the suspended customer relationship first.")
    values = form.cleaned_data
    candidate = values["customer"]
    if relation and relation.status == "approved":
        if candidate:
            raise ValidationError("This buyer already has a linked customer. Leave the customer selector blank.")
        candidate = relation.customer
    if candidate:
        customer = Customer.objects.select_for_update().filter(pk=candidate.pk, business_entity=business, is_active=True).first()
        if not customer or CustomerRelationship.objects.filter(customer=customer).exclude(pk=relation.pk if relation else None).exists():
            raise ValidationError("Choose an active customer record not linked to another account.")
    else:
        if not store_customers.visible(request.user, scope, store_customers.CREATE):
            raise PermissionDenied
        customer = Customer.objects.create(business_entity=business, name=app.name)
    existing = CustomerCreditPolicy.objects.select_for_update().filter(customer=customer).first()
    if existing and (existing.currency_symbol != app.currency or existing.credit_enabled):
        raise ValidationError("This customer already has an active or different-currency credit policy. Review it separately.")
    try:
        credit.balances(customer, app.currency)
    except credit.CreditError as exc:
        raise ValidationError(str(exc))
    policy = existing or CustomerCreditPolicy(customer=customer, currency_symbol=app.currency)
    policy.credit_enabled = True
    policy.credit_limit = values["approved_limit"]
    policy.payment_terms_days = values["approved_terms"]
    policy.block_overdue = True
    policy.updated_by = request.user
    policy.full_clean()
    policy.save()
    if not relation:
        relation = CustomerRelationship(profile=profile, business=business, requested_name=app.name)
    relation.customer = customer
    relation.status = "approved"
    relation.reviewed_by = request.user
    relation.reviewed_at = timezone.now()
    relation.save()
    app.customer = customer
    app.approved_limit = policy.credit_limit
    app.approved_terms = policy.payment_terms_days
    app.status = "approved"
    audit.record(audit.Action.UPDATE, "customers", request=request, instance=policy,
                 new={"credit_enabled": True, "credit_limit": str(policy.credit_limit), "payment_terms_days": policy.payment_terms_days},
                 message="Credit policy approved from documented application")


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def review(request, pk):
    # Validation errors must leave customer creation, relationship and policy atomic.
    try:
        with owner_access(request) as (scope, business):
            app = get_object_or_404(applications(scope).select_for_update(), pk=pk)
            form = ReviewForm(request.POST if request.method == "POST" else None, business_id=business.pk,
                              initial={"approved_limit": app.requested_limit, "approved_terms": app.requested_terms})
            if request.method == "POST":
                strict_post(request, {"workspace_revision", "operation", "customer", "approved_limit", "approved_terms", "note"})
                if app.status != "pending":
                    raise ValidationError("This application has already been reviewed.")
                operation = request.POST.get("operation")
                if operation == "approve":
                    if not form.is_valid():
                        return render(request, "customer_portal/credit_review.html", {"app": app, "form": form, "revision": scope.revision})
                    approve(request, scope, business, app, form)
                    app.review_note = form.cleaned_data["note"]
                elif operation == "reject":
                    note = request.POST.get("note", "").strip()
                    if not note or len(note) > 500:
                        raise ValidationError("Enter a reason for declining the application.")
                    app.status, app.review_note = "rejected", note
                else:
                    raise PermissionDenied
                app.reviewed_by, app.reviewed_at = request.user, timezone.now()
                app.save()
                audit.record(audit.Action.UPDATE, "customers", request=request, instance=app,
                             new={"status": app.status}, message="Credit application reviewed")
                messages.success(request, "Credit application reviewed.")
                return redirect("customer_portal:credit_manage")
            return render(request, "customer_portal/credit_review.html", {"app": app, "form": form, "revision": scope.revision})
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect("customer_portal:credit_review", pk=pk)


@login_required
@never_cache
@require_GET
def document(request, pk):
    with owner_access(request) as (scope, _):
        app = get_object_or_404(applications(scope), pk=pk)
        return portal_uploads.serve(app.document_key, "credit", attachment=True)

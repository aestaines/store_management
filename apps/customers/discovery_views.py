"""Authenticated discovery and primary-owner publication controls."""
from urllib.parse import urlencode

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.audit_logs import services as audit
from apps.core import store_customers
from apps.core.action_registry import CATALOG, CUSTOMERS
from apps.core.authorization_scope import valid_scope_id
from apps.core.operational_workspace import require_operational_workspace
from apps.core.runtime_authorization import authorized_runtime_transaction
from apps.core.runtime_module_security import coordinated_runtime_transaction
from apps.stores.business_workspace_session import current_workspace
from apps.stores.models import Store, BusinessEntity
from apps.catalog.business_scope import business_variants
from apps.catalog.models import ProductVariant
from . import discovery_policy as policy, portal_policy, portal_services
from .models import CustomerCatalogListing, CustomerStorefront, CustomerRelationship

FIELDS = ("display_name", "description", "branch", "published", "accept_requests")
PAGE_SIZES = (25, 50, 100, 500, 1000)
MAX_SELECTION = max(PAGE_SIZES)
NAVIGATION_FIELDS = {"q", "status", "per_page", "page"}


def catalog_navigation(params):
    size = params.get("per_page", "")
    status = params.get("status", "")
    page = params.get("page", "")
    return {
        "q": params.get("q", "").strip()[:100],
        "status": status if status in {"published", "unpublished"} else "",
        "per_page": int(size) if size in {str(n) for n in PAGE_SIZES} else PAGE_SIZES[0],
        "page": page if page.isascii() and page.isdecimal() and len(page) <= 9 else "1",
    }



class StorefrontForm(forms.ModelForm):
    class Meta:
        model = CustomerStorefront
        fields = FIELDS
        labels = {"branch": "Catalog branch", "published": "Publish storefront to registered buyers",
                  "accept_requests": "Allow discovery connection requests"}
        widgets = {"description": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, business_id, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["branch"].queryset = Store.objects.filter(business_entity_id=business_id, is_active=True)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-check-input" if isinstance(field.widget, forms.CheckboxInput) else (
                "form-select" if isinstance(field.widget, forms.Select) else "form-control")


def buyer(request):
    if not policy.enabled() or not portal_policy.buyer_allowed(request.user):
        raise PermissionDenied


def seller(request, pk):
    if not valid_scope_id(pk):
        raise PermissionDenied
    row = get_object_or_404(policy.storefront_rows(), pk=pk)
    if not policy.eligible(row):
        from django.http import Http404
        raise Http404
    return row


def scope_for(request):
    scope = current_workspace(request.user, request.session)
    if not policy.owner_allowed(request.user, scope):
        raise PermissionDenied
    return scope


def fields(request, permitted, repeated=()):
    if (request.GET or request.FILES or set(request.POST) - (set(permitted) | {"csrfmiddlewaretoken"})
            or any(len(values) != 1 for k, values in request.POST.lists() if k not in repeated)):
        raise PermissionDenied


def version(scope, row):
    return signing.Signer(salt="customer-storefront").sign_object(
        [scope.revision, scope.business_id, row.updated_at.isoformat() if row.pk else None])


def verify(request, scope, row):
    if request.POST.get("workspace_revision") != scope.revision or request.POST.get("version") != version(scope, row):
        raise PermissionDenied("Reopen the catalog in the current workspace before making changes.")


def owner_context(request, scope):
    return authorized_runtime_transaction(
        actor=request.user, business_id=scope.business_id, branch_id=scope.branch_id,
        page_key=store_customers.PAGE.key, contracts=(store_customers.VIEW, store_customers.UPDATE),
        additional_modules=(CATALOG,),
    )


def checked_owner(request, scope, business):
    if (business.primary_owner_id != request.user.pk or not policy.owner_allowed(request.user, scope)
            or require_operational_workspace(request, revision=scope.revision) != scope):
        raise PermissionDenied


def owner_row(scope, lock=False):
    rows = CustomerStorefront.objects.filter(business_id=scope.business_id)
    if lock:
        rows = rows.select_for_update()
    return rows.first() or CustomerStorefront(business_id=scope.business_id, branch_id=scope.branch_id)


@login_required
@never_cache
@require_GET
def discover(request):
    buyer(request)
    query = request.GET.get("q", "").strip()[:100]
    rows = policy.storefront_rows()
    if query:
        rows = rows.filter(Q(display_name__icontains=query) | Q(description__icontains=query))
    visible = policy.visible_storefronts(rows)
    return render(request, "customer_portal/discover.html", {
        "page": Paginator(visible, 20).get_page(request.GET.get("page")),
        "q": query, "discovery": True, "portal_only": portal_policy.portal_only(request.user),
    })


@login_required
@never_cache
@require_GET
def catalog(request, pk):
    buyer(request)
    row = seller(request, pk)
    query = request.GET.get("q", "").strip()[:100]
    rows = policy.listings(row)
    if query:
        rows = rows.filter(Q(variant__product__name__icontains=query) | Q(variant__name__icontains=query))
    page = Paginator(rows.order_by("variant__product__name", "variant__name", "pk"), 24).get_page(request.GET.get("page"))
    relationship = CustomerRelationship.objects.filter(profile__user=request.user, business_id=row.business_id).first()
    trade = policy.approved_trade(request.user, row)
    return render(request, "customer_portal/catalog.html", {
        "storefront": row, "products": [policy.project(item, trade) for item in page],
        "page": page, "q": query, "currency": row.branch.currency_symbol,
        "relationship": relationship, "can_connect": (not relationship and row.business.primary_owner_id != request.user.pk
                                                         and policy.requests_open(row)),
        "portal_only": portal_policy.portal_only(request.user), "discovery": True,
        "default_name": request.user.display_name,
    })


@login_required
@never_cache
@require_POST
def connect(request, pk):
    buyer(request)
    fields(request, {"name"})
    row = seller(request, pk)
    with coordinated_runtime_transaction(row.business_id, (CATALOG, CUSTOMERS)) as business:
        current = seller(request, pk)
        if not policy.requests_open(current) or business.primary_owner_id == request.user.pk:
            raise PermissionDenied
        try:
            relationship = portal_services.request_connection(request.user, business, request.POST.get("name", ""))
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
        else:
            messages.success(request, "Connection status: " + relationship.get_status_display())
    return redirect("customer_portal:catalog", pk=pk)


@login_required
@never_cache
@require_GET
def manage(request):
    scope = scope_for(request)
    row = owner_row(scope)
    navigation = catalog_navigation(request.GET)
    query, status = navigation["q"], navigation["status"]
    if row.pk:
        rows = business_variants(ProductVariant.objects.all(), scope.business_id).select_related(
            "product__base_unit", "product__selling_unit").annotate(
            listed=Exists(CustomerCatalogListing.objects.filter(storefront=row, variant_id=OuterRef("pk"), published=True)),
            eligible=Exists(policy.variants(scope.business_id).filter(pk=OuterRef("pk"))))
        if query:
            rows = rows.filter(Q(product__name__icontains=query) | Q(name__icontains=query) | Q(sku__icontains=query))
        if status in {"published", "unpublished"}:
            rows = rows.filter(listed=status == "published")
        page = Paginator(rows.order_by("product__name", "name", "pk"), navigation["per_page"]).get_page(navigation["page"])
        modes = dict(CustomerCatalogListing.objects.filter(storefront=row, variant_id__in=[item.pk for item in page],
                       published=True).values_list("variant_id", "price_mode"))
        for item in page:
            item.current_prices = dict(CustomerCatalogListing.PriceMode.choices).get(modes.get(item.pk), "")
        count = policy.listings(row).count()
    else:
        page, count = None, 0
    initial_name = row.display_name or str(BusinessEntity.objects.get(pk=scope.business_id))[:150]
    return render(request, "customer_portal/storefront_manage.html", {
        "storefront": row, "form": StorefrontForm(instance=row, business_id=scope.business_id,
            initial={"display_name": initial_name}),
        "revision": scope.revision, "version": version(scope, row), "page": page,
        "q": query, "status": status, "count": count, "modes": CustomerCatalogListing.PriceMode.choices,
        "per_page": navigation["per_page"], "page_sizes": PAGE_SIZES,
        "visible": bool(row.pk and policy.eligible(row)), "requests_open": bool(row.pk and policy.requests_open(row)),
    })


@login_required
@never_cache
@require_POST
def settings_update(request):
    scope = scope_for(request)
    fields(request, {*FIELDS, "workspace_revision", "version"})
    with owner_context(request, scope) as business:
        checked_owner(request, scope, business)
        row = owner_row(scope, lock=True)
        verify(request, scope, row)
        form = StorefrontForm(request.POST, instance=row, business_id=business.pk)
        if not form.is_valid():
            messages.error(request, "Review the storefront name, description and active catalog branch.")
        else:
            saved = form.save()
            audit.record(audit.Action.CONFIG, "customers", request=request, user=request.user, instance=saved,
                         new={"published": saved.published, "accept_requests": saved.accept_requests,
                              "branch": saved.branch_id}, message="Buyer storefront settings updated")
            messages.success(request, "Storefront settings saved.")
    return redirect("customer_portal:storefront")


@login_required
@never_cache
@require_POST
def publish(request):
    scope = scope_for(request)
    fields(request, {"workspace_revision", "version", "items", "selected_items", "operation", "price_mode",
                     *NAVIGATION_FIELDS}, repeated={"items"})
    # Compact selections keep a 1,000-row page within Django's form-field limit.
    if "selected_items" in request.POST:
        compact = request.POST["selected_items"]
        if "items" in request.POST or len(compact) > MAX_SELECTION * 19:
            raise PermissionDenied("Invalid catalog selection.")
        selected = compact.split(",")
    else:
        selected = request.POST.getlist("items")
    operation = request.POST.get("operation")
    mode = request.POST.get("price_mode")
    if (operation not in {"publish", "unpublish"} or mode not in CustomerCatalogListing.PriceMode.values
            or not 1 <= len(selected) <= MAX_SELECTION
            or any(not item.isascii() or not item.isdecimal() or len(item) > 18 or not int(item) or item.startswith("0") for item in selected)):
        raise PermissionDenied(f"Select 1–{MAX_SELECTION:,} valid catalog items.")
    selected = [int(item) for item in selected]
    if len(set(selected)) != len(selected):
        raise PermissionDenied("Duplicate catalog selections.")
    with owner_context(request, scope) as business:
        checked_owner(request, scope, business)
        row = owner_row(scope, lock=True)
        verify(request, scope, row)
        if not row.pk:
            raise PermissionDenied
        # Existing publications that no longer qualify stay hidden; never republish foreign or inactive items.
        candidates = (policy.variants(business.pk) if operation == "publish" else
                      business_variants(ProductVariant.objects.all(), business.pk))
        allowed = set(candidates.filter(pk__in=selected).values_list("pk", flat=True))
        if allowed != set(selected):
            raise PermissionDenied("One or more selected products are unavailable in this business.")
        if operation == "publish":
            # The storefront lock serializes publication; split new and existing
            # listings so every supported database retains the same semantics.
            existing = {listing.variant_id: listing for listing in
                        CustomerCatalogListing.objects.filter(storefront=row, variant_id__in=selected)}
            now = timezone.now()
            for listing in existing.values():
                listing.published = True
                listing.price_mode = mode
                listing.updated_at = now
            CustomerCatalogListing.objects.bulk_update(
                existing.values(), ["published", "price_mode", "updated_at"], batch_size=200)
            CustomerCatalogListing.objects.bulk_create(
                [CustomerCatalogListing(storefront=row, variant_id=item, published=True, price_mode=mode)
                 for item in selected if item not in existing], batch_size=200)
        else:
            CustomerCatalogListing.objects.filter(storefront=row, variant_id__in=selected).update(
                published=False, updated_at=timezone.now())
        row.save(update_fields=["updated_at"])
        audit.record(audit.Action.CONFIG, "customers", request=request, user=request.user, instance=row,
                     new={"variants": selected, "operation": operation, "price_mode": mode},
                     message="Buyer catalog publication updated")
        messages.success(request, f"{len(selected)} catalog item(s) updated.")
    if NAVIGATION_FIELDS.intersection(request.POST):
        return redirect(reverse("customer_portal:storefront") + "?" + urlencode(catalog_navigation(request.POST)))
    return redirect("customer_portal:storefront")

"""Authenticated discovery and primary-owner publication controls."""
from io import BytesIO
from urllib.parse import urlencode

from PIL import Image, ImageOps

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.db.models import Count, Exists, OuterRef, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_safe

from apps.audit_logs import services as audit
from apps.core import store_customers
from apps.core.action_registry import CATALOG, CUSTOMERS
from apps.core.authorization_scope import valid_scope_id
from apps.core.operational_workspace import require_operational_workspace
from apps.core.runtime_authorization import authorized_runtime_transaction
from apps.core.runtime_module_security import coordinated_runtime_transaction
from apps.stores.business_workspace_session import current_workspace
from apps.stores.models import Store, BusinessEntity
from apps.catalog.business_scope import business_products, business_variants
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
                  "accept_requests": "Allow optional trade-account links"}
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
    page = Paginator(visible, 20).get_page(request.GET.get("page"))
    cards = [policy.storefront_card(row) for row in page]
    return render(request, "customer_portal/discover.html", {
        "page": page, "cards": cards,
        "q": query, "discovery": True, "portal_only": portal_policy.portal_only(request.user),
    })


CATALOG_BATCH = 24
MAX_PHOTO_BYTES = 10 * 1024 * 1024


def catalog_url(row, query, category_id="", page=1):
    params = {"q": query}
    if category_id:
        params["category"] = category_id
    if page != 1:
        params["page"] = page
    return reverse("customer_portal:catalog", args=[row.pk]) + "?" + urlencode(params)


@login_required
@never_cache
@require_GET
def catalog(request, pk):
    buyer(request)
    row = seller(request, pk)
    query = request.GET.get("q", "").strip()[:100]
    raw_category = request.GET.get("category", "")
    category_id = (int(raw_category) if raw_category.isascii() and raw_category.isdecimal()
                   and len(raw_category) <= 19 else None)
    if raw_category and not valid_scope_id(category_id):
        raise Http404
    published = policy.listings(row)
    rows = published
    if query:
        rows = rows.filter(Q(variant__product__name__icontains=query) | Q(variant__name__icontains=query)
                           | Q(variant__product__category__name__icontains=query) | Q(variant__size__icontains=query) | Q(variant__color__icontains=query))
    if category_id:
        rows = rows.filter(variant__product__category_id=category_id)
    product_rows = rows.order_by("variant__product__category__name", "variant__product__category_id",
                                 "variant__product__name", "variant__product_id").values(
        "variant__product_id", "variant__product__name", "variant__product__category_id",
        "variant__product__category__name").distinct()
    pager = Paginator(product_rows, CATALOG_BATCH)
    fragment = request.GET.get("fragment") == "1"
    raw_page = request.GET.get("page", "1")
    if fragment:
        try:
            page = pager.page(raw_page)
        except (EmptyPage, PageNotAnInteger, ValueError):
            return JsonResponse({"html": "", "next_url": None, "total": pager.count})
    else:
        page = pager.get_page(raw_page)
    trade = policy.approved_trade(request.user, row)
    from apps.commerce import policy as commerce_policy, services as commerce_services, capacity
    ordering, connection = commerce_policy.ordering(request.user, row)
    can_order = bool(ordering)
    # Render one card per product, aggregating only eligible published siblings.
    parents = list(page)
    grouped = {parent["variant__product_id"]: [] for parent in parents}
    listings = list(published.filter(variant__product_id__in=grouped).order_by(
            "variant__product_id", "-variant__is_default", "variant__name", "pk"))
    stock_data = capacity.specifications([listing.variant for listing in listings], capacity.location(row.branch)) if can_order else None
    prepared_products = {listing.variant.product_id for listing in listings if listing.variant.product.made_to_order}
    for listing in listings:
        option = policy.project(listing, trade)
        option["available"] = (capacity.maximum(listing.variant, None, stock_data)
                               if can_order and not option["has_menu_options"] else None)
        grouped[listing.variant.product_id].append(option)
    products = []
    for parent in parents:
        product_id = parent["variant__product_id"]
        options = grouped[product_id]
        if not options:  # Publication may change while a catalog is loading.
            continue
        retail = [item["retail"] + item["minimum_menu_extra"] for item in options if item["retail"] is not None]
        wholesale = [item["trade"] + item["minimum_menu_extra"] for item in options if item["trade"] is not None]
        cover = next((item["image_url"] for item in options if item["image_url"]), "")
        products.append({
            "id": product_id, "name": parent["variant__product__name"],
            "category_id": parent["variant__product__category_id"],
            "category": parent["variant__product__category__name"],
            "unit": options[0]["unit"], "image_url": cover, "has_video": options[0]["has_video"],
            "option_count": len(options), "has_menu_options": options[0]["has_menu_options"],
            "single_option": options[0] if len(options) == 1 else None,
            "available": (sum(item["available"] for item in options) if can_order
                          and all(item["available"] is not None for item in options)
                          and not (len(options) > 1 and product_id in prepared_products) else None),
            "retail": min(retail) if retail else None, "trade": min(wholesale) if wholesale else None,
            "retail_varies": len(set(retail)) > 1 or options[0]["has_menu_options"],
            "trade_varies": len(set(wholesale)) > 1 or options[0]["has_menu_options"],
            "some_unpriced": any(item["retail"] is None and item["trade"] is None for item in options),
            "url": reverse("customer_portal:catalog_product", args=[row.pk, product_id]),
        })
    next_url = catalog_url(row, query, category_id, page.next_page_number()) if page.has_next() else None
    content = {"products": products, "currency": row.branch.currency_symbol, "storefront": row, "can_order": can_order}
    if fragment:
        return JsonResponse({
            "html": render_to_string("customer_portal/_catalog_groups.html", content, request=request),
            "next_url": next_url, "total": pager.count,
        })
    categories = [
        {"id": item["variant__product__category_id"], "name": item["variant__product__category__name"],
         "count": item["count"],
         "url": catalog_url(row, query, item["variant__product__category_id"])}
        for item in published.values("variant__product__category_id", "variant__product__category__name")
            .annotate(count=Count("variant__product_id", distinct=True)).order_by("variant__product__category__name", "variant__product__category_id")
    ]
    relationship = CustomerRelationship.objects.filter(profile__user=request.user, business_id=row.business_id).first()
    # A seller may use the storefront name again as its description. Display real
    # descriptive information, but don't repeat the title just to fill the header.
    description = row.description.strip()
    if " ".join(description.split()).casefold() == " ".join(row.display_name.split()).casefold():
        description = ""
    from .credit_applications import open_for
    return render(request, "customer_portal/catalog.html", {
        "credit_available": open_for(request.user, row),
        **content, "storefront": row, "description": description, "page": page, "q": query, "category_id": category_id,
        "categories": categories, "all_count": sum(item["count"] for item in categories),
        "all_url": catalog_url(row, query), "next_url": next_url,
        "relationship": relationship, "can_connect": (not relationship and row.business.primary_owner_id != request.user.pk
                                                         and policy.requests_open(row)),
        "portal_only": portal_policy.portal_only(request.user), "discovery": True,
        "default_name": request.user.display_name,
        "ordering_available": bool(ordering), "cart_count": commerce_services.cart_count(request.user, row) if can_order else 0,
    })


@login_required
@never_cache
@require_safe
def catalog_product(request, pk, product_id):
    """Quick view and accessible standalone page; only published sellable variants."""
    buyer(request)
    row = seller(request, pk)
    if not valid_scope_id(product_id):
        raise Http404
    listings = list(policy.listings(row).filter(variant__product_id=product_id).order_by(
        "-variant__is_default", "variant__name", "pk"))
    if not listings:
        raise Http404
    product = listings[0].variant.product
    if request.GET.get("video") == "1":
        from apps.catalog.marketing_video import serve
        return serve(request, product.marketing_video_key)
    trade = policy.approved_trade(request.user, row)
    from apps.commerce import policy as commerce_policy, services as commerce_services, capacity
    ordering, connection = commerce_policy.ordering(request.user, row)
    can_order = bool(ordering)
    if request.GET.get("availability") == "1":
        if not can_order:
            raise PermissionDenied
        permitted = {"availability", "listing", "menu_revision", "menu_choice"}
        if set(request.GET) - permitted or any(len(values) != 1 for key, values in request.GET.lists() if key != "menu_choice"):
            raise PermissionDenied
        listing = next((item for item in listings if str(item.pk) == request.GET.get("listing")), None)
        if not listing:
            raise Http404
        try:
            selection, _ = commerce_services.read_menu_selection(product, request.GET.get("menu_revision"), request.GET.getlist("menu_choice"))
            available = capacity.add_capacity(request.user, row, listing.variant, selection, listing.pk)
        except ValidationError as exc:
            return JsonResponse({"error": "Choose valid product options."}, status=400)
        option = policy.project(listing, trade)
        quote = option["retail"] is None and option["trade"] is None
        return JsonResponse({"available": capacity.quantity_string(available), "quote": quote})
    options = []
    stock_data = capacity.specifications([listing.variant for listing in listings], capacity.location(row.branch)) if can_order else None
    for listing in listings:
        option = policy.project(listing, trade)
        price, kind = commerce_services.reference_price(option, "order")
        available = capacity.maximum(listing.variant, {}, stock_data) if can_order and not option["has_menu_options"] else None
        option.update(applied_price=price, price_label=kind.label, quantity_step=capacity.quantity_string(capacity.step(listing.variant)),
                      available=capacity.quantity_string(available) if available is not None else "")
        options.append(option)
    menu_groups = []
    menu_version = ""
    if product.made_to_order and product.menu_groups:
        from apps.catalog.menu import revision
        from decimal import Decimal
        menu_version = revision(product.menu_groups)
        show_prices = options[0]["applied_price"] is not None
        menu_groups = [{"name": group["name"], "mode": group["mode"],
                        "choices": [{"name": choice["name"], "token": f"{g}:{i}",
                                     "price": Decimal(choice["price"]) if show_prices else None}
                                    for i, choice in enumerate(group["choices"])]}
                       for g, group in enumerate(product.menu_groups)]
    context = {
        "menu_groups": menu_groups, "menu_revision": menu_version,
        "availability_url": reverse("customer_portal:catalog_product", args=[row.pk, product.pk]) + "?availability=1",
        "storefront": row, "product_name": product.name, "product_category": product.category.name,
        "variants": options, "initial_option": options[0], "currency": row.branch.currency_symbol,
        "video_url": reverse("customer_portal:catalog_product", args=[row.pk, product.pk]) + "?video=1"
            if product.marketing_video_key else "",
        "can_order": can_order, "ordering_available": bool(ordering),
        "discovery": True, "portal_only": portal_policy.portal_only(request.user),
        "cart_count": commerce_services.cart_count(request.user, row) if can_order else 0,
    }
    if request.GET.get("fragment") == "1":
        return JsonResponse({"html": render_to_string("customer_portal/_product_quick_view.html", context, request=request)})
    return render(request, "customer_portal/product.html", context)


@login_required
@never_cache
@require_GET
def catalog_image(request, pk, listing_id):
    """Return a bounded, metadata-free thumbnail only for a currently visible listing."""
    buyer(request)
    row = seller(request, pk)
    if not valid_scope_id(listing_id):
        raise Http404
    listing = get_object_or_404(policy.listings(row), pk=listing_id)
    for photo in (listing.variant.image, listing.variant.product.image):
        if not photo:
            continue
        try:
            with photo.storage.open(photo.name, "rb") as source:
                data = source.read(MAX_PHOTO_BYTES + 1)
            if len(data) > MAX_PHOTO_BYTES:
                continue
            with Image.open(BytesIO(data)) as image:
                if image.format not in {"JPEG", "PNG", "WEBP"} or image.width * image.height > 25_000_000:
                    continue
                image.thumbnail((640, 640))
                image = ImageOps.exif_transpose(image).convert("RGBA")
                # Re-create the raster without original EXIF, filenames or other metadata.
                clean = Image.new("RGBA", image.size)
                clean.paste(image)
                buffer = BytesIO()
                clean.save(buffer, format="WEBP", quality=83)
            response = HttpResponse(buffer.getvalue(), content_type="image/webp")
            response["X-Content-Type-Options"] = "nosniff"
            return response
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
    raise Http404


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



def product_publication(request, scope, product, variants):
    """Render the same explicit, owner-only publication workflow on product detail."""
    from apps.core.combined_authorization import resolve_combined_actions
    if not policy.owner_allowed(request.user, scope) or not resolve_combined_actions(
        actor=request.user, business_id=scope.business_id, branch_id=scope.branch_id,
        page_key=store_customers.PAGE.key, contracts=(store_customers.VIEW, store_customers.UPDATE),
    ).granted:
        return None
    row = owner_row(scope)
    if not row.pk:
        return {"needs_storefront": True}
    eligible = set(policy.variants(scope.business_id).filter(product=product).values_list("pk", flat=True))
    listings = dict(CustomerCatalogListing.objects.filter(storefront=row, variant__product=product,
        published=True).values_list("variant_id", "price_mode"))
    items = [{"variant": variant, "eligible": variant.pk in eligible, "listed": variant.pk in listings,
              "price_mode": CustomerCatalogListing.PriceMode(listings[variant.pk]).label
                  if variant.pk in listings else ""}
             for variant in variants]
    return {"storefront": row, "version": version(scope, row), "items": items,
            "configured_menu": bool(product.made_to_order and product.menu_groups),
            "published_count": sum(item["eligible"] and item["listed"] for item in items),
            "visible": policy.eligible(row), "modes": CustomerCatalogListing.PriceMode.choices}


def ordering_controls(request, scope, row):
    from apps.core import store_commerce
    from apps.commerce.models import StorefrontOrdering
    # Do not present branch-scoped ordering as editable from a different branch.
    # The existing commerce configure endpoint rechecks the permission on POST.
    if not row.pk:
        return {}
    if not store_commerce.enabled():
        return {"ordering_unavailable": True}
    if row.branch_id != scope.branch_id:
        return {"ordering_branch_mismatch": True}
    if not store_commerce.visible(request.user, scope, store_commerce.CONFIGURE):
        return {"ordering_unavailable": True}
    from apps.commerce.payments import config_rows
    ordering = StorefrontOrdering.objects.filter(storefront=row, branch_id=scope.branch_id).first()
    return {"can_configure": True, "ordering": ordering, "payment_rows": config_rows(ordering), "workspace_revision": scope.revision,
        "ordering_return": "storefront"}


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
    from . import branding, credit
    return render(request, "customer_portal/storefront_manage.html", {
        "can_brand": bool(row.pk and row.branch_id == scope.branch_id and branding.allowed(request.user, scope)),
        "can_manage_credit": credit.owner_allowed(request.user, scope),
        **ordering_controls(request, scope, row),
        "storefront": row, "form": StorefrontForm(instance=row, business_id=scope.business_id,
            initial={"display_name": initial_name}),
        "revision": scope.revision, "version": version(scope, row), "page": page,
        "q": query, "status": status, "count": count,
        "modes": [("retail", "Retail price"), ("both", "Retail + approved wholesale prices"),
                  ("trade", "Approved wholesale only"), ("quote", "Price on request")],
        "quote_count": policy.listings(row).filter(price_mode="quote").count() if row.pk else 0,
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
        previous_branch = row.branch_id
        form = StorefrontForm(request.POST, instance=row, business_id=business.pk)
        if not form.is_valid():
            messages.error(request, "Review the storefront name, description and active catalog branch.")
        else:
            saved = form.save()
            if saved.branch_id != previous_branch:
                saved.accept_credit_applications = False
                saved.save(update_fields=["accept_credit_applications", "updated_at"])
                from apps.commerce.models import StorefrontOrdering
                StorefrontOrdering.objects.filter(storefront=saved, enabled=True).update(enabled=False, updated_at=timezone.now())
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
    fields(request, {"workspace_revision", "version", "items", "selected_items", "operation", "price_mode", "product_id",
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
        product_id = request.POST.get("product_id")
        if product_id is not None:
            if (not product_id.isascii() or not product_id.isdecimal() or len(product_id) > 18
                    or not valid_scope_id(int(product_id)) or NAVIGATION_FIELDS.intersection(request.POST)
                    or not business_products(business.pk).filter(pk=int(product_id)).exists()):
                raise PermissionDenied("Invalid product selection.")
            candidates = candidates.filter(product_id=int(product_id))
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
    if product_id is not None:
        return redirect(reverse("catalog:product_detail", args=[int(product_id)]) + "#storefront-publication")
    if NAVIGATION_FIELDS.intersection(request.POST):
        return redirect(reverse("customer_portal:storefront") + "?" + urlencode(catalog_navigation(request.POST)))
    return redirect("customer_portal:storefront")

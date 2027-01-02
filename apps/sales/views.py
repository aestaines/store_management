from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone
import json
import time
import uuid
from decimal import Decimal, InvalidOperation
from apps.accounts import roles

import warnings

from django.conf import settings
from django.db import IntegrityError, transaction

from PIL import Image, UnidentifiedImageError

from apps.promotions.services import get_best_promotion
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db.models import Count, Q, Sum
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.catalog.models import ProductVariant
from apps.catalog.menu import configurable_variants, revision as menu_revision
from apps.catalog.business_scope import business_variants
from apps.catalog.services import ConversionError, conversion_factor, find_variant_by_code, search_variants
from apps.core.crud import render_list
from apps.core.decorators import access_any, access_required, personnel_or_legacy
from apps.core.scope import scope_store
from apps.core.tables import Column, choice_filter, format_qty
from apps.core.utils import day_start, next_day_start, parse_date
from apps.customers.models import Customer
from apps.inventory import services as stock
from apps.inventory.services import StockError
from apps.stores.selectors import get_active_store
from .terminal_views import get_owned_terminal, require_owned_terminal

from . import services
from .models import Payment, PaymentProof, Sale, SaleReturn, SuspendedSale
from .services import SaleError

from django.http import FileResponse, JsonResponse
from django.views.decorators.http import require_GET, require_POST

import mimetypes

from django.http import Http404
from apps.audit_logs import services as audit

from apps.audit_logs.models import AuditLog

User = get_user_model()
Action = audit.Action
USE_POS, VIEW_SALES, RETURNS = "accounts.use_pos", "accounts.view_sales", "accounts.manage_sales_returns"


# ================================================================== helpers
def pos_location(user, selected=None):
    """The store and warehouse this user sells from."""
    store = selected or get_active_store(user)
    if store is None:
        return None, None
    warehouse = (store.warehouses.filter(is_active=True, is_default=True).first()
                 or store.warehouses.filter(is_active=True).first())
    return store, warehouse


def sees_all_sales(user):
    return any(user.has_perm(p) for p in ("accounts.view_reports", RETURNS, "accounts.manage_settings"))


def visible_sales(user):
    qs = scope_store(Sale.objects.select_related("cashier", "customer", "store"), user, "store")
    return qs if sees_all_sales(user) else qs.filter(cashier=user)


def show_wholesale(request):
    return not hasattr(request, "pos_options") or "wholesale" in request.pos_options


def price_options(request):
    return {} if show_wholesale(request) else {"show_wholesale_price": False}


def variant_json(variant, store, warehouse, *, exclude_hold=None, show_wholesale_price=True):
    product = variant.product
    unit = product.unit_for_sale

    if not product.made_to_order:
        try:
            factor = conversion_factor(unit, product.base_unit, product)
            available = stock.available_for_sale(variant, warehouse, exclude_hold=exclude_hold) / factor
        except ConversionError:
            available = Decimal("0")

    promotion = get_best_promotion(
        variant=variant,
        store=store,
        unit_price=variant.selling_price,
    )

    return {
        "id": variant.pk,
        "name": variant.display_name,
        "sku": variant.sku,
        "barcode": variant.primary_barcode,
        "brand": product.brand.name if product.brand_id else "",
        "category": product.category.name,
        "price": str(variant.selling_price),
        "wholesale": str(variant.wholesale_price) if show_wholesale_price else "0",
        "unit": unit.abbreviation,
        "allow_decimal": unit.allow_decimal,
        "measure_mode": variant.measure_mode,
        "shelf_only": variant.measure_mode == "weight" and variant.pack_mode == "shelf",
        "tax": product.tax_type,
        "available": None if product.made_to_order else format_qty(available),
        "made_to_order": product.made_to_order,
        "featured": product.featured and not variant.measure_mode,
        "has_recipe": product.made_to_order and product.recipe.exists(),
        "menu_groups": product.menu_groups,
        "menu_revision": menu_revision(product.menu_groups),
        "promotion": {
            "name": promotion["promotion"].name,
            "discount": str(promotion["discount"]),
            "final_price": str(promotion["final_price"]),
        } if promotion else None,
    }

def _load_variants():
    return ProductVariant.objects.select_related("product", "product__base_unit", "product__selling_unit", "product__purchase_unit")


def can_discount(request):
    if hasattr(request, "operational_access"):
        return "apply_discounts" in request.operational_access
    return request.user.has_perm("accounts.apply_discounts")


def valid_hold_id(value):
    return str(value).isascii() and str(value).isdigit() and len(str(value)) <= 18


def own_holds(request, warehouse):
    carts = SuspendedSale.objects.filter(store=getattr(request, "pos_store", None) or request.user.store, warehouse=warehouse, cashier=request.user)
    if hasattr(request, "pos_options"):
        from apps.core.store_pos import held_filter
        return carts.filter(held_filter(request.pos_options, warehouse.store.business_entity_id))
    return carts.filter(customer__isnull=True)


def pos_customer(request, store, customer_id):
    if customer_id is None or customer_id == "":
        return None
    if hasattr(request, "operational_access") and "select_customer" not in getattr(request, "pos_options", ()):
        raise SaleError("Only walk-in sales are available.")
    value = str(customer_id)
    if value.isascii() and value.isdecimal() and len(value) <= 19 and 0 < int(value) < 2**63:
        customer = Customer.objects.filter(
            pk=int(value), business_entity_id=store.business_entity_id, is_active=True,
        ).first()
        if customer is not None:
            return customer
    raise SaleError("The selected customer was not found.")


def store_holds(store):
    if store is None:
        return SuspendedSale.objects.none()
    return SuspendedSale.objects.filter(store=store).filter(
        Q(customer__isnull=True) | Q(customer__business_entity_id=store.business_entity_id)
    ).select_related("customer")


def staff_cart(request, data, warehouse):
    if not hasattr(request, "operational_access"):
        return parse_cart(data, store=warehouse.store)
    if data.get("customer_id") and "select_customer" not in getattr(request, "pos_options", ()):
        raise SaleError("Only walk-in sales are available.")
    if data.get("hold_id") and ("resume_sale" not in request.operational_access
                                or not valid_hold_id(data["hold_id"])):
        raise SaleError("This held sale is unavailable.")
    if hasattr(request, "pos_revision"):
        request.hold_version = data.get("hold_version")
    return parse_cart(data, warehouse=warehouse, store=warehouse.store)


def parse_cart(data, warehouse=None, store=None):
    items = data.get("items") or []
    lines = []
    variants = _load_variants()
    if store is not None:
        variants = business_variants(variants, store.business_entity_id)
    if warehouse is not None:
        variants = variants.filter(Q(stock_levels__warehouse=warehouse) | Q(product__made_to_order=True), is_active=True,
                                   product__is_active=True).distinct()
    for it in items:
        try:
            qty = Decimal(str(it.get("quantity")))
            variant = variants.get(pk=int(it.get("variant_id")))
        except (InvalidOperation, TypeError, ValueError, ProductVariant.DoesNotExist):
            raise SaleError("The cart contains an item that could not be found.")
        package = it.get("package")
        if package is not None and (not isinstance(package, str) or len(package) != 13 or not package.isascii() or not package.isdigit()):
            raise SaleError("Invalid package barcode.")
        if not package and variant.measure_mode == "weight" and variant.pack_mode == "shelf":
            raise SaleError("This product requires a prepacked station barcode.")
        if package:
            from .weighing import WeighedPackage, check_package
            pack = WeighedPackage.objects.filter(warehouse=warehouse, variant=variant, code=package).first()
            try:
                if not (pack and pack.sale_item_id and str(pack.sale_item.sale.idempotency_key) == data.get("key")):
                    check_package(pack, warehouse, variant)
            except ValueError as exc:
                raise SaleError(str(exc)) from exc
            if qty != pack.kg:
                raise SaleError("Package weight changed. Scan again.")
            if not pack.current_price:
                variant.selling_price = pack.rate
            variant.wholesale_price = 0
        lines.append({"variant": variant, "quantity": qty, "selection": it.get("selection"), "package": package})
    return lines


# ================================================================== POS terminal
@personnel_or_legacy(access_required(USE_POS))
def pos(request):
    store, warehouse = pos_location(request.user, getattr(request, "pos_store", None))
    if store is None or warehouse is None:
        return render(request, "sales/pos_unavailable.html", status=200)
    online = {}
    if "online_order" in request.GET:
        if not hasattr(request, "pos_revision") or set(request.GET) != {"online_order"}:
            raise PermissionDenied
        from apps.commerce import posting
        try:
            online = posting.display(request, request.GET["online_order"])
            if online["order"].fulfillment_warehouse_id != warehouse.pk:
                raise ValidationError("Use the original online order sales location.")
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
            return redirect("commerce:queue")
    if request.GET.get("panel") == "holds":
        if not getattr(request, "pos_view_holds", False):
            raise PermissionDenied
        from django.core.paginator import Paginator
        holds = own_holds(request, warehouse).order_by("-created_at", "-pk")
        query = request.GET.get("q", "").strip()[:80]
        if query:
            holds = holds.filter(label__icontains=query)
        page = Paginator(holds, 12).get_page(request.GET.get("page"))
        return JsonResponse({"total": page.paginator.count, "page": page.number, "more": page.has_next(),
            "rows": [{"id": h.pk, "label": h.label, "lines": len(h.cart),
                      "date": timezone.localtime(h.created_at).strftime("%b %d, %H:%M"),
                      "version": h.updated_at.isoformat(),
                      "resume": reverse("sales:hold_resume", args=[h.pk]) if "resume_sale" in request.operational_access else "",
                      "discard": reverse("sales:hold_discard", args=[h.pk]) if request.pos_can_discard else ""}
                     for h in page]})
    initial = {"items": [], "customer": None, "price_type": "retail", "discount_type": "percent",
               "discount_value": "", "hold_id": None, "hold_label": ""}
    
    hold_id = request.GET.get("hold")
    if hold_id:
        holds = store_holds(store)
        variants = business_variants(_load_variants(), store.business_entity_id)
        if hasattr(request, "operational_access"):
            if "resume_sale" not in request.operational_access or not valid_hold_id(hold_id):
                raise Http404
            holds = own_holds(request, warehouse)
            variants = variants.filter(Q(stock_levels__warehouse=warehouse) | Q(product__made_to_order=True)).distinct()
        hold = get_object_or_404(holds, pk=hold_id, store=store)
        if hasattr(request, "pos_revision"):
            if not hold.cart or any(
                    not isinstance(c, dict) or type(c.get("variant_id")) is not int or "quantity" not in c
                    for c in hold.cart):
                raise Http404
            initial["hold_version"] = hold.updated_at.isoformat()
        variants = {v.pk: v for v in variants.filter(pk__in=[c["variant_id"] for c in hold.cart])}
        for c in hold.cart:
            v = variants.get(c["variant_id"])
            if v and v.is_active and v.product.is_active:
                entry = variant_json(v, store, warehouse, exclude_hold=hold.pk, **price_options(request))
                if c.get("package"):
                    from .models import WeighedPackage
                    pack = WeighedPackage.objects.filter(code=c["package"], warehouse=warehouse, variant=v).first()
                    if pack:
                        entry.update(available=str(pack.kg), wholesale="0",
                                     price=str(v.selling_price if pack.current_price else pack.rate))
                initial["items"].append({**entry, "quantity": c["quantity"], "selection": c.get("selection"),
                                         "package": c.get("package")})
        if hasattr(request, "pos_revision") and len(initial["items"]) != len(hold.cart):
            messages.error(request, "Some held products are unavailable. The original cart is still reserved.")
            return redirect("sales:hold_list")
        initial.update(
            customer={"id": hold.customer_id, "name": hold.customer.name, "discount": str(hold.customer.discount_percent)}
            if hold.customer_id else None,
            price_type=hold.price_type, discount_type=hold.discount_type or "percent",
            discount_value=str(hold.discount_value) if hold.discount_value else "", hold_id=hold.pk, hold_label=hold.label)
    config = {
        "urls": {"lookup": reverse("sales:api_lookup"), "search": reverse("sales:api_search"),
                 "customers": reverse("customers:api_search"), "preview": reverse("sales:api_preview"),
                 "checkout": reverse("sales:api_checkout"),
                 "hold": reverse("sales:api_hold"), "holds": reverse("sales:hold_list"),
                 "terminals": reverse("sales:api_terminal_options"),
                 "terminalAcquire": reverse("sales:api_terminal_acquire"),
                 "terminalHeartbeat": reverse("sales:api_terminal_heartbeat"),
                 "terminalRelease": reverse("sales:api_terminal_release")},
        "currency": store.currency_symbol, "vatRate": str(store.vat_rate), "includeTax": store.prices_include_tax,
        "canDiscount": can_discount(request),
        "requireDigitalPaymentProof": store.require_digital_payment_proof,
        "initial": initial,
        "methods": [[v, l] for v, l in Payment.Method.choices],
        "csrf": get_token(request),
        "paymentProofUpload": reverse("sales:api_payment_proof_upload"),
        
    }
    if hasattr(request, "pos_revision"):
        config["urls"]["shift"] = reverse("sales:api_shift")
        config["workspaceRevision"] = request.pos_revision
        config["canCustomer"] = "select_customer" in request.pos_options
        config["canWholesale"] = show_wholesale(request)
        config["canCheckout"] = request.pos_checkout
        config["canCredit"] = request.pos_can_credit
        config["creditToday"] = timezone.localdate().isoformat()
        config["creditPolicyRequired"] = settings.ERP_CUSTOMER_CREDIT_POLICY_ENABLED
        config["canCancelKiosk"] = request.pos_checkout and request.pos_can_discard
        config["canViewHolds"] = request.pos_view_holds
    if hasattr(request, "operational_access"):
        config["canHold"] = "hold_sale" in request.operational_access
        config["canResume"] = "resume_sale" in request.operational_access
    if online:
        config["onlineOrder"] = online["online_config"]
    return render(request, "sales/pos.html", {"store": store, "warehouse": warehouse, "config": config,
                                              "online_order": online.get("order"), "online_arrangement": online.get("arrangement"),
                                              "held_count": SuspendedSale.objects.filter(store=store, cashier=request.user).count(),
                                              **({"restricted_workspace": True} if hasattr(request, "pos_revision") else {})})


@personnel_or_legacy(access_required(USE_POS))
def api_lookup(request):
    store, warehouse = pos_location(request.user, getattr(request, "pos_store", None))
    if warehouse is None:
        return JsonResponse({"error": "No sales location is set up."}, status=400)
    code = request.GET.get("code", "").strip()
    variant = find_variant_by_code(code, business_entity=store.business_entity)
    from apps.catalog.scales import lookup
    try:
        variant, measured = lookup(code, store.business_entity_id, variant)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    package = None
    if len(code) == 13 and code.startswith("2") and code.isascii() and code.isdigit():
        from .weighing import WeighedPackage, catalogue, check_package
        package = WeighedPackage.objects.filter(code=code, warehouse=warehouse).first()
        if package:
            if variant:
                return JsonResponse({"error": "Package barcode conflict. Check the catalog."}, status=400)
            variant = catalogue(warehouse).filter(pk=package.variant_id).first()
            if variant:
                try:
                    check_package(package, warehouse, variant)
                except ValueError as exc:
                    return JsonResponse({"error": str(exc)}, status=400)
    if variant is not None and variant.product.business_entity_id != store.business_entity_id:
        variant = None
    if variant is None or (hasattr(request, "operational_access") and
                           not variant.product.made_to_order and not variant.stock_levels.filter(warehouse=warehouse).exists()):
        return JsonResponse({"error": f"No product found for '{code}'."}, status=404)
    result = variant_json(variant, store, warehouse, **price_options(request))
    if package:
        result.update(package=code, scale_quantity=str(package.kg), available=str(package.kg),
                      price=str(variant.selling_price if package.current_price else package.rate), wholesale="0")
    if not package and variant.measure_mode == "weight" and variant.pack_mode == "shelf":
        return JsonResponse({"error": "Scan the shelf package barcode."}, status=400)
    if measured:
        result.update(scale_quantity=measured, scale_value=variant.scale_value)
    return JsonResponse(result)


@personnel_or_legacy(access_required(USE_POS))
def api_search(request):
    store, warehouse = pos_location(request.user, getattr(request, "pos_store", None))
    if warehouse is None:
        return JsonResponse({"results": []})
    if request.GET.get("menu") == "1":
        from django.core.paginator import Paginator
        menu = business_variants(_load_variants(), store.business_entity_id).filter(
            Q(product__made_to_order=True) | Q(stock_levels__warehouse=warehouse),
            is_active=True, product__is_active=True, product__featured=True,
        ).distinct()
        menu = configurable_variants(menu)
        categories = list(menu.order_by("product__category__name", "product__category_id").values_list(
            "product__category_id", "product__category__name").annotate(items=Count("pk", distinct=True)))
        requested = {value for field in request.GET.getlist("category") for value in field.split(",") if value}
        if requested:
            menu = menu.filter(product__category_id__in=[pk for pk, _, _ in categories if str(pk) in requested])
        term = request.GET.get("q", "").strip()[:100]
        if term:
            menu = menu.filter(Q(product__name__icontains=term) | Q(name__icontains=term) | Q(sku__icontains=term))
        menu = menu.select_related("product__category", "product__brand").prefetch_related("barcodes", "product__recipe")
        page = Paginator(menu.order_by("product__name", "name", "pk"), 12).get_page(request.GET.get("page"))
        return JsonResponse({"categories": categories, "page": page.number, "more": page.has_next(),
            "results": [{**variant_json(v, store, warehouse, **price_options(request)),
                         "image": (v.image or v.product.image).url if v.image or v.product.image else ""}
                        for v in page]})
    field = request.GET.get("field", "all").strip().lower()
    scope = {"warehouse": warehouse} if hasattr(request, "operational_access") else {}
    scope["business_entity"] = store.business_entity
    return JsonResponse({
        "results": [
            variant_json(v, store, warehouse, **price_options(request))
            for v in search_variants(request.GET.get("q", ""), field=field, limit=10, pos_menu=True, **scope)
            if v.product.business_entity_id == store.business_entity_id
        ]
    })


DIGITAL_PAYMENT_METHODS = {
    Payment.Method.GCASH,
    Payment.Method.MAYA,
    Payment.Method.BANK,
}


def validate_payment_proof_image(upload):
    """Validate the actual image content, not the filename or MIME type."""

    if not upload:
        raise ValueError("Please select a payment screenshot.")

    max_bytes = getattr(settings, "UPLOAD_MAX_BYTES", 5 * 1024 * 1024)

    if upload.size > max_bytes:
        raise ValueError("Payment screenshot must not exceed 5 MB.")

    try:
        upload.seek(0)

        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)

            with Image.open(upload) as image:
                image_format = image.format
                image.verify()

        if image_format not in {"JPEG", "PNG", "WEBP"}:
            raise ValueError("Only JPEG, PNG, and WebP images are allowed.")

        upload.seek(0)

    except ValueError:
        raise
    except (
        UnidentifiedImageError,
        OSError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        raise ValueError("The uploaded file is not a valid supported image.")


@personnel_or_legacy(access_required(USE_POS))
@require_POST
def api_payment_proof_upload(request):
    store, warehouse = pos_location(request.user, getattr(request, "pos_store", None))

    if store is None or warehouse is None:
        return JsonResponse(
            {"error": "No sales location is set up."},
            status=400,
        )

    terminal_error = require_owned_terminal(request, store)
    if terminal_error:
        return terminal_error

    try:
        checkout_key = uuid.UUID(request.POST.get("checkout_key", ""))
        payment_key = uuid.UUID(request.POST.get("payment_key", ""))

        method = request.POST.get("method", "").strip()
        amount = Decimal(request.POST.get("amount", ""))

        reference = request.POST.get("reference", "").strip()
        image = request.FILES.get("image")

        if method not in DIGITAL_PAYMENT_METHODS:
            raise ValueError("Unsupported digital payment method.")

        if not amount.is_finite() or amount <= 0:
            raise ValueError("Payment amount must be greater than zero.")

        if amount > Decimal("999999999999.99") or amount.as_tuple().exponent < -2:
            raise ValueError("Payment amount must have at most 12 integer digits and 2 decimal places.")

        if len(reference) > 80:
            raise ValueError("Reference number cannot exceed 80 characters.")

        validate_payment_proof_image(image)

    except (ValueError, InvalidOperation, TypeError, AttributeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    old_image_name = None

    try:
        with transaction.atomic():
            proof = (
                PaymentProof.objects.select_for_update()
                .filter(
                    checkout_key=checkout_key,
                    payment_key=payment_key,
                )
                .first()
            )

            if proof:
                if (
                    proof.store_id != store.pk
                    or proof.uploaded_by_id != request.user.pk
                    or proof.payment_id is not None
                    or proof.status != PaymentProof.Status.PENDING
                ):
                    return JsonResponse(
                        {"error": "This payment proof cannot be replaced."},
                        status=409,
                    )

                old_image_name = proof.image.name if proof.image else None

                proof.image = image
                proof.method = method
                proof.amount = amount
                proof.reference = reference
                proof.save()

            else:
                proof = PaymentProof.objects.create(
                    store=store,
                    uploaded_by=request.user,
                    checkout_key=checkout_key,
                    payment_key=payment_key,
                    image=image,
                    method=method,
                    amount=amount,
                    reference=reference,
                )

    except IntegrityError:
        return JsonResponse(
            {"error": "A payment proof already exists for this payment. Please retry."},
            status=409,
        )

    if old_image_name and old_image_name != proof.image.name:
        proof.image.storage.delete(old_image_name)

    return JsonResponse(
        {
            "ok": True,
            "proof_id": proof.pk,
            "status": proof.status,
            "message": "Payment proof uploaded successfully.",
        },
        status=201,
    )


@personnel_or_legacy(access_required(USE_POS))
@require_POST
def api_preview(request):
    store, warehouse = pos_location(request.user, getattr(request, "pos_store", None))

    try:
        data = json.loads(request.body)

        if warehouse is None:
            raise SaleError("No sales location is set up.")

        if data.get("kiosk") in ("pair", "load", "queue", "renew", "release", "reduce", "cancel"):
            from .kiosk import cashier
            return cashier(request, data, warehouse)

        if "servings" in data:
            from .recipes import serving_counts
            hold_id = data.get("hold_id")
            if hold_id is not None:
                if hasattr(request, "pos_revision"):
                    from apps.core.store_pos import held_permissions
                    if "resume" not in held_permissions(request.user, request.shift_workspace):
                        raise PermissionDenied
                    request.operational_access.add("resume_sale")
                if (not valid_hold_id(hold_id) or not own_holds(request, warehouse).filter(
                        pk=hold_id, store=store).exists()):
                    raise SaleError("This held sale is unavailable.")
            items = data.get("items", [])
            if not isinstance(items, list) or any(not isinstance(i, dict) for i in items):
                raise SaleError("Invalid cart.")
            lines = staff_cart(request, data, warehouse)
            kiosk_id = None
            if data.get("kiosk_reference"):
                from .kiosk import checkout_order
                _, order = checkout_order(data, lines, warehouse, "retail", hold_id, lock=False)
                kiosk_id = order.pk
            counts = serving_counts(data["servings"], lines, store, warehouse,
                                    exclude_hold=hold_id, exclude_kiosk=kiosk_id)
            return JsonResponse({"ok": True, "servings": counts})

        customer = pos_customer(request, store, data.get("customer_id"))

        discount_value = Decimal(str(data.get("discount_value") or 0))

        if discount_value > 0 and not can_discount(request):
            raise SaleError("You are not allowed to give discounts.")

        lines = staff_cart(request, data, warehouse)

        prepared, totals = services.prepare_lines(
            store=store,
            lines=lines,
            price_type=data.get("price_type", "retail"),
            discount_type=data.get("discount_type", ""),
            discount_value=discount_value,
            customer=customer, standing=hasattr(request, "pos_options"),
        )

        results = []

        for p in prepared:
            results.append({
                "variant_id": p["variant"].pk,
                "name": p["variant"].display_name,
                "quantity": str(p["quantity"]),
                "unit": p["unit"].abbreviation,
                "unit_price": str(p["price"]),
                "gross": str(p["gross"]),
                "discount": str(p["discount"]),
                "discount_type": (
                    "promotion" if p["promotion_discount_amount"] > 0
                    else "manual" if p["manual_discount_amount"] > 0
                    else "customer" if p["customer_discount_amount"] > 0
                    else "bnpc" if p["bnpc_discount_amount"] > 0
                    else None
                ),
                "promotion_name": p["promotion_name"],
                "promotion_discount": str(p["promotion_discount_amount"]),
                "manual_discount": str(p["manual_discount_amount"]),
                "bnpc_discount": str(p["bnpc_discount_amount"]),
                "tax": str(p["tax"]),
                "net": str(p["net"]),
                "line_total": str(p["line_total"]),
            })

        return JsonResponse({
            "ok": True,
            "items": results,
            "totals": {
                key: str(value)
                for key, value in totals.items()
            },
        })

    except (SaleError, StockError, InvalidOperation, ValueError, TypeError) as exc:
        return JsonResponse(
            {"error": str(exc) or "Invalid cart preview request."},
            status=400,
        )


@personnel_or_legacy(access_required(USE_POS))
@require_POST
def api_checkout(request):
    store, warehouse = pos_location(request.user, getattr(request, "pos_store", None))
    try:
        data = json.loads(request.body)
        key = uuid.UUID(str(data.get("key")))
    except (ValueError, TypeError, AttributeError):
        return JsonResponse({"error": "Invalid request."}, status=400)

    terminal, terminal_error = get_owned_terminal(request, store)
    if terminal_error:
        return terminal_error

    try:
        if warehouse is None:
            raise SaleError("No sales location is set up.")
        if "online_order" in data:
            if not hasattr(request, "pos_revision"):
                raise PermissionDenied
            from apps.commerce import posting
            sale, created = posting.post_order(request, store, warehouse, terminal, data, key)
        else:
            customer = pos_customer(request, store, data.get("customer_id"))
            if "credit_due_on" in data and (not getattr(request, "pos_credit_authorized", False)
                                            or not isinstance(data["credit_due_on"], str)):
                raise SaleError("Customer credit is unavailable or the due date is invalid.")
            request.dining_request = data
            sale, created = services.checkout(
                user=request.user, store=store, warehouse=warehouse, lines=staff_cart(request, data, warehouse), payments=data.get("payments") or [],
                idempotency_key=key, customer=customer, price_type=data.get("price_type", "retail"),
                discount_type=data.get("discount_type", ""), discount_value=data.get("discount_value") or 0,
                hold_id=data.get("hold_id"), can_discount=can_discount(request), request=request,
                terminal=terminal, terminal_session_key=request.session.session_key,
                terminal_token=request.session.get("pos_terminal_token"), credit_due_on=data.get("credit_due_on"))
    except ValidationError as exc:
        return JsonResponse({"error": "; ".join(exc.messages)}, status=400)
    except (SaleError, StockError, InvalidOperation) as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    if created and hasattr(request, "pos_revision"):
        request.session["pos_latest_receipt"] = [sale.pk, str(request.pos_revision), time.time() + 300]
    cash_payments = list(sale.payments.filter(method=Payment.Method.CASH, amount__gt=0))
    cash_received = sum(p.tendered if p.tendered is not None else p.amount for p in cash_payments)
    printer = terminal.printer_settings()
    drawer_ticket = None
    if (created and cash_payments and sale.status == Sale.Status.COMPLETED
            and sale.terminal_id == terminal.pk and sale.store_id == terminal.store_id
            and printer.get("drawer_pin") and printer["receipt_format"].startswith("roll")):
        from apps.stores.drawer import issue_ticket
        drawer_ticket = issue_ticket(printer, sale.idempotency_key.hex, data.get("drawer_session"))
    credit = getattr(sale, "credit_receivable", None)
    return JsonResponse({"ok": True, "number": sale.number, "duplicate": not created,
                         "credit_due_on": credit.due_on.isoformat() if credit else None,
                         "pickup_number": sale.kitchen_ticket.number if hasattr(sale, "kitchen_ticket") else None,
                         "invoice_number": getattr(getattr(sale, "invoice", None), "number", None),
                         "cash_received": str(cash_received), "printer": printer, "drawer_ticket": drawer_ticket,
                         "print_job": sale.idempotency_key.hex,
                         "total": str(sale.total), "change": str(sale.change_given or 0),
                         "receipt_url": reverse("sales:receipt", args=[sale.pk]) + "?print=1"})


@personnel_or_legacy(access_required(USE_POS))
@require_POST
def api_hold(request):
    store, warehouse = pos_location(request.user, getattr(request, "pos_store", None))
    try:
        data = json.loads(request.body)
    except (ValueError, TypeError):
        return JsonResponse({"error": "Invalid request."}, status=400)

    terminal, terminal_error = get_owned_terminal(request, store)
    if terminal_error:
        return terminal_error

    try:
        if warehouse is None:
            raise SaleError("No sales location is set up.")
        lines = staff_cart(request, data, warehouse)
        hold = None
        if data.get("hold_id"):
            holds = own_holds(request, warehouse) if hasattr(request, "operational_access") else store_holds(store)
            hold = get_object_or_404(holds, pk=data["hold_id"], store=store)
        customer = pos_customer(request, store, data.get("customer_id"))
        discount_value = Decimal(str(data.get("discount_value") or 0))
        if discount_value > 0 and not can_discount(request):
            raise SaleError("You are not allowed to give discounts.")
        hold = services.hold_sale(user=request.user, store=store, warehouse=warehouse, lines=lines,
                                  customer=customer, label=str(data.get("label", "")), price_type=data.get("price_type", "retail"),
                                  discount_type=data.get("discount_type", ""), discount_value=discount_value, hold=hold,
                                  request=request, terminal=terminal)
    except (SaleError, StockError, InvalidOperation) as exc:
        return JsonResponse({"error": str(exc) or "Invalid discount."}, status=400)
    if hasattr(request, "pos_revision"):
        audit.record(Action.UPDATE if data.get("hold_id") else Action.CREATE, "sales", request=request,
                     user=request.user, instance=hold, new={"store_id": store.pk, "warehouse_id": warehouse.pk},
                     message="Cart held at POS.")
        messages.success(request, "Cart held. Stocked items are reserved until checkout or discard.")
        return JsonResponse({"ok": True, "hold_id": hold.pk, "url": reverse("sales:pos")})
    destination = "sales:hold_list"
    if hasattr(request, "operational_access") and "resume_sale" not in request.operational_access:
        destination = "sales:pos"
    return JsonResponse({"ok": True, "hold_id": hold.pk, "url": reverse(destination)})


def workspace_held_action(request, store, pk, action):
    """Called inside the verified POS transaction for an own eligible cart."""
    if not 0 < pk < 2**63:
        raise Http404
    warehouse = store.warehouses.get(is_active=True, is_default=True)
    hold = get_object_or_404(own_holds(request, warehouse).select_for_update(), pk=pk, store=store)
    if action == "resume" and request.method == "GET":
        return redirect(f"{reverse('sales:pos')}?hold={hold.pk}")
    if action != "discard" or request.method != "POST":
        raise Http404
    if request.POST.get("hold_version") != hold.updated_at.isoformat():
        if request.headers.get("Accept") == "application/json":
            return JsonResponse({"error": "Cart changed. Reopen Held sales."}, status=409)
        messages.warning(request, "This cart changed. Review the latest version before discarding.")
        return redirect("sales:hold_list")
    audit.record(Action.DELETE, "sales", request=request, user=request.user, instance=hold,
                 old={"store_id": store.pk, "warehouse_id": warehouse.pk},
                 message="Held cart discarded at POS.")
    services.discard_hold(hold)
    if request.headers.get("Accept") == "application/json":
        return JsonResponse({"ok": True})
    messages.success(request, "Held sale discarded and its stock released.")
    return redirect("sales:hold_list")


# ================================================================== held sales
@personnel_or_legacy(access_required(USE_POS))
def hold_list(request):
    store, warehouse = pos_location(request.user, getattr(request, "pos_store", None))
    if hasattr(request, "operational_access"):
        return render_list(request, own_holds(request, warehouse), title="My held sales", icon="fa-pause",
                           searchable=False, columns=[Column("Label", "label"), Column("Held at", "created_at", "datetime")],
                           actions=[{"label": "Resume", "url": "sales:hold_resume", "icon": "fa-play",
                                     "class": "btn-outline-success"}], empty_text="No held sales.")
    qs = store_holds(store).select_related("cashier")
    for h in qs:
        h.item_count = len(h.cart)
    return render_list(
        request, list(qs), title="Held sales", icon="fa-pause", searchable=False,
        subtitle="Carts put on hold at the POS. Their stock is reserved until you resume or discard them.",
        columns=[Column("Label", "label"), Column("Held at", "created_at", "datetime"), Column("Cashier", "cashier.username"),
                 Column("Customer", "customer.name"), Column("Items", "item_count", align="end")],
        actions=[{"label": "Resume", "url": "sales:hold_resume", "icon": "fa-play", "class": "btn-outline-success"},
                 {"label": "Discard", "url": "sales:hold_discard", "icon": "fa-trash", "post": True, "class": "btn-outline-danger",
                  "confirm": "Discard this held sale? Its reserved stock will be released."}],
        empty_text="No held sales.",
    )


@personnel_or_legacy(access_required(USE_POS))
def hold_resume(request, pk):
    if hasattr(request, "operational_access"):
        _, warehouse = pos_location(request.user, getattr(request, "pos_store", None))
        get_object_or_404(own_holds(request, warehouse), pk=pk)
    return redirect(f"{reverse('sales:pos')}?hold={pk}")


@access_required(USE_POS)
@require_POST
def hold_discard(request, pk):
    store, _ = pos_location(request.user, getattr(request, "pos_store", None))
    hold = get_object_or_404(SuspendedSale, pk=pk, store=store)
    services.discard_hold(hold)
    messages.success(request, "Held sale discarded and its stock released.")
    return redirect("sales:hold_list")


@access_required("accounts.verify_payment_proofs")
def payment_proof_list(request):
    user = request.user

    qs = PaymentProof.objects.select_related(
        "store",
        "uploaded_by",
        "payment__sale",
    )

    # Default to Pending. An empty status means All.
    selected_status = request.GET.get(
        "status",
        PaymentProof.Status.PENDING,
    )

    valid_statuses = {
        value for value, label in PaymentProof.Status.choices
    }

    if selected_status not in valid_statuses and selected_status != "":
        selected_status = PaymentProof.Status.PENDING

    if selected_status:
        qs = qs.filter(status=selected_status)

    status_filter = choice_filter(
        request,
        "status",
        "All statuses",
        PaymentProof.Status.choices,
    )
    status_filter["selected"] = selected_status

    # Only these roles have cross-store access.
    can_view_all_stores = (
        user.is_superuser
        or user.groups.filter(
            name__in=[roles.SUPER_ADMIN, roles.OWNER]
        ).exists()
    )

    if not can_view_all_stores:
        store_id = getattr(user, "store_id", None)

        if store_id:
            qs = qs.filter(store_id=store_id)
        else:
            qs = qs.none()

    return render_list(
        request,
        qs,
        title="Payment Proof Verification",
        icon="fa-file-circle-check",
        searchable=True,
        search_placeholder="Search receipt, store or uploader",
        columns=[
            Column("Receipt", "payment.sale.number"),
            Column("Store", "store.name"),
            Column("Payment Method", "get_method_display"),
            Column("Amount",  "amount", "money", "end"),
            Column("Status", "status", "status"),
            Column("Uploaded By", "uploaded_by.username"),
            Column("Uploaded At", "created_at", "datetime"),
        ],
        actions=[
            {
                "url": "sales:payment_proof_image",
                "label": "View Proof",
                "icon": "fa-paperclip",
                "class": "btn-outline-primary",
                "perm": "accounts.verify_payment_proofs",
            },
            {
                "url": "sales:payment_proof_approve",
                "label": "Approve",
                "icon": "fa-check",
                "class": "btn-outline-success",
                "perm": "accounts.verify_payment_proofs",
                "post": True,
                "confirm": "Are you sure you want to approve this payment proof?",
                "when": "is_pending",
            },
            {
                "url": "sales:payment_proof_reject",
                "label": "Reject",
                "icon": "fa-ban",
                "class": "btn-outline-danger",
                "perm": "accounts.verify_payment_proofs",
                "modal_post": True,
                "when": "is_pending",
            },
            {
                "label": "View Details",
                "icon": "fa-file-lines",
                "url": "sales:payment_proof_detail",
            }
        ],
        empty_text="No pending payment proofs.",
        rejection_modal=True,
        filters=[status_filter],
    )


@access_required("accounts.verify_payment_proofs")
@require_GET
def payment_proof_image(request, pk):
    user = request.user

    # Only the Owner and Super Administrator have cross-store access.
    can_view_all_stores = (
        user.is_superuser
        or user.groups.filter(
            name__in=[roles.SUPER_ADMIN, roles.OWNER]
        ).exists()
    )

    proofs = PaymentProof.objects.select_related("store")

    if not can_view_all_stores:
        store_id = getattr(user, "store_id", None)

        if not store_id:
            raise Http404

        proofs = proofs.filter(store_id=store_id)

    proof = get_object_or_404(proofs, pk=pk)

    image_file = proof.image.open("rb")

    content_type = mimetypes.guess_type(proof.image.name)[0]
    response = FileResponse(
        image_file,
        content_type=content_type or "application/octet-stream",
    )

    response["Content-Disposition"] = "inline"
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"

    return response



@access_required("accounts.verify_payment_proofs")
@require_GET
def payment_proof_detail(request, pk):
    user = request.user

    # Only Owner and Super Administrator have cross-store access.
    can_view_all_stores = (
        user.is_superuser
        or user.groups.filter(
            name__in=[roles.SUPER_ADMIN, roles.OWNER]
        ).exists()
    )

    proofs = PaymentProof.objects.select_related(
        "store",
        "uploaded_by",
        "payment__sale",
    )

    if not can_view_all_stores:
        store_id = getattr(user, "store_id", None)

        if not store_id:
            raise Http404

        proofs = proofs.filter(store_id=store_id)

    proof = get_object_or_404(proofs, pk=pk)

    review_log = None

    if proof.status in (
        PaymentProof.Status.VERIFIED,
        PaymentProof.Status.REJECTED,
    ):
        review_log = AuditLog.objects.filter(
            module="sales",
            record_type=PaymentProof._meta.label,
            record_id=str(proof.pk),
            new_values__status=proof.status,
        ).first()

    return render(
        request,
        "sales/payment_proof_detail.html",
        {
            "proof": proof,
            "review_log": review_log,
            "proof_image_url": reverse(
                "sales:payment_proof_image",
                args=[proof.pk],
            ),
            "title": f"Payment Proof #{proof.pk}",
        },
    )

@access_required("accounts.verify_payment_proofs")
@require_POST
def payment_proof_approve(request, pk):
    user = request.user

    can_view_all_stores = (
        user.is_superuser
        or user.groups.filter(
            name__in=[roles.SUPER_ADMIN, roles.OWNER]
        ).exists()
    )

    proofs = PaymentProof.objects.all()

    if not can_view_all_stores:
        store_id = getattr(user, "store_id", None)

        if not store_id:
            raise Http404

        proofs = proofs.filter(store_id=store_id)

    with transaction.atomic():
        proof = get_object_or_404(
            proofs.select_for_update(),
            pk=pk,
        )

        if proof.status != PaymentProof.Status.PENDING:
            messages.error(request, "This payment proof has already been reviewed.")
            return redirect("sales:payment_proof_list")

        old_status = proof.status
        proof.status = PaymentProof.Status.VERIFIED
        proof.save(update_fields=["status", "updated_at"])

        audit.record(
            Action.UPDATE,
            "sales",
            request=request,
            instance=proof,
            old={"status": old_status},
            new={"status": proof.status},
            message=f"Payment proof #{proof.pk} verified",
        )

    messages.success(request, "Payment proof verified successfully.")
    return redirect("sales:payment_proof_list")


@access_required("accounts.verify_payment_proofs")
@require_POST
def payment_proof_reject(request, pk):
    user = request.user
    reason = request.POST.get("reason", "").strip()

    if not reason:
        messages.error(request, "A rejection reason is required.")
        return redirect("sales:payment_proof_list")

    if len(reason) > 500:
        messages.error(request, "The rejection reason cannot exceed 500 characters.")
        return redirect("sales:payment_proof_list")

    can_view_all_stores = (
        user.is_superuser
        or user.groups.filter(
            name__in=[roles.SUPER_ADMIN, roles.OWNER]
        ).exists()
    )

    proofs = PaymentProof.objects.all()

    if not can_view_all_stores:
        store_id = getattr(user, "store_id", None)

        if not store_id:
            raise Http404

        proofs = proofs.filter(store_id=store_id)

    with transaction.atomic():
        proof = get_object_or_404(
            proofs.select_for_update(),
            pk=pk,
        )

        if proof.status != PaymentProof.Status.PENDING:
            messages.error(request, "This payment proof has already been reviewed.")
            return redirect("sales:payment_proof_list")

        old_status = proof.status
        proof.status = PaymentProof.Status.REJECTED
        proof.save(update_fields=["status", "updated_at"])

        audit.record(
            Action.UPDATE,
            "sales",
            request=request,
            instance=proof,
            old={"status": old_status},
            new={
                "status": proof.status,
                "rejection_reason": reason,
            },
            message=f"Payment proof #{proof.pk} rejected: {reason}",
        )

    messages.success(request, "Payment proof rejected.")
    return redirect("sales:payment_proof_list")

# ================================================================== transactions
@access_required(VIEW_SALES)
def sale_list(request):
    qs = visible_sales(request.user).select_related("credit_receivable")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(number__icontains=q) | Q(customer__name__icontains=q))
    if request.GET.get("status"):
        qs = qs.filter(status=request.GET["status"])
    if request.GET.get("cashier") and sees_all_sales(request.user):
        qs = qs.filter(cashier_id=request.GET["cashier"])
    if request.GET.get("method"):
        qs = qs.filter(pk__in=Payment.objects.filter(method=request.GET["method"]).values("sale_id"))
    start, end = parse_date(request.GET.get("from", "")), parse_date(request.GET.get("to", ""))
    if start:
        qs = qs.filter(created_at__gte=day_start(start))
    if end:
        qs = qs.filter(created_at__lt=next_day_start(end))
    totals = qs.aggregate(total=Sum("total"), count=Count("id"))
    currency = (get_active_store(request.user).currency_symbol if get_active_store(request.user) else "\u20b1")
    filters = [choice_filter(request, "status", "All statuses", Sale.Status.choices),
               choice_filter(request, "method", "Any payment", Payment.Method.choices)]
    if sees_all_sales(request.user):
        filters.append(choice_filter(request, "cashier", "All cashiers", User.objects.filter(sales__isnull=False).distinct().values_list("pk", "username")))
    return render_list(
        request, qs, title="Sales transactions", icon="fa-receipt", search_placeholder="Search receipt number or customer",
        date_filters=True, date_from=request.GET.get("from", ""), date_to=request.GET.get("to", ""), filters=filters, per_page=30,
        summary=[("Transactions", totals["count"]), ("Total billed", f"{currency}{(totals['total'] or 0):,.2f}")],
        create_url=reverse("sales:pos") if request.user.has_perm(USE_POS) else None, create_label="Open POS",
        columns=[Column("Receipt", "number", "link", link="sales:sale_detail"), Column("Date", "created_at", "datetime"),
                 Column("Cashier", "cashier.username"), Column("Customer", "customer.name"),
                 Column("Total", "total", "money", "end"), Column("Arrangement", "payment_arrangement"),
                 Column("Status", "status", "status")],
        actions=[{"label": "View", "url": "sales:sale_detail", "icon": "fa-eye"},
                 {"label": "Receipt", "url": "sales:receipt", "icon": "fa-print", "class": "btn-outline-secondary"}],
        empty_text="No sales match.",
    )


@access_required(VIEW_SALES)
def sale_detail(request, pk):
    sale = get_object_or_404(visible_sales(request.user), pk=pk)
    return render(request, "sales/sale_detail.html", {
        "sale": sale, "items": sale.items.all(), "payments": sale.payments.all(),
        "returns": sale.returns.select_related("created_by"), "can_return": request.user.has_perm(RETURNS) and sale.can_return,
    })


@personnel_or_legacy(access_any(VIEW_SALES, USE_POS))
def receipt(request, pk):
    if hasattr(request, "pos_revision") and settings.ERP_STORE_SALES_READ_ENABLED:
        latest = request.session.get("pos_latest_receipt", [])
        if latest[:2] != [pk, str(request.pos_revision)] or latest[2] < time.time():
            raise Http404
    selected = getattr(request, "pos_store", None)
    sales = Sale.objects.filter(store=selected, cashier=request.user) if selected else visible_sales(request.user)
    sale = get_object_or_404(sales.select_related("store", "store__business_entity"), pk=pk)
    store = sale.store
    if hasattr(request, "operational_access") and (
        sale.cashier_id != request.user.pk or store.pk != (selected.pk if selected else request.user.store_id)
        or sale.warehouse.store_id != store.pk
        or (sale.customer_id and ("select_customer" not in getattr(request, "pos_options", ())
                                 or sale.customer.business_entity_id != store.business_entity_id))
    ):
        raise Http404
    return render(request, "sales/receipt.html", receipt_context(sale))


def receipt_context(sale):
    store = sale.store
    entity = store.business_entity
    items = list(sale.items.select_related("variant__product"))
    total_quantity = sum((item.quantity for item in items), Decimal("0"))

    # Use tax classification captured at checkout. Older sales use a best-effort product fallback.
    vatable_sales = Decimal("0.00")
    zero_rated_sales = Decimal("0.00")
    vat_exempt_sales = Decimal("0.00")
    unclassified_sales = Decimal("0.00")
    unclassified_items = []
    vat_rates = set()
    for item in items:
        tax_type = item.tax_type or item.variant.product.tax_type
        if tax_type == "vat":
            vat_rates.add(item.tax_rate if item.tax_rate is not None else store.vat_rate)
            vatable_sales += item.net_amount
        elif tax_type == "zero":
            zero_rated_sales += item.net_amount
        elif tax_type == "exempt":
            vat_exempt_sales += item.net_amount
        else:
            # Never silently omit a line with an unknown tax classification.
            unclassified_sales += item.net_amount
            unclassified_items.append(item.product_name)

    vat_amount = sum((item.tax_amount for item in items), Decimal("0.00"))
    total_sales = sum((item.line_total for item in items), Decimal("0.00"))
    classified_total = (
        vatable_sales + vat_amount + zero_rated_sales
        + vat_exempt_sales + unclassified_sales
    )

    tax_summary = {
        "vatable_sales": vatable_sales,
        "vat_amount": vat_amount,
        "vat_rate_label": ", ".join(f"{rate:.2f}%" for rate in sorted(vat_rates)),
        "zero_rated_sales": zero_rated_sales,
        "vat_exempt_sales": vat_exempt_sales,
        "unclassified_sales": unclassified_sales,
        "unclassified_items": unclassified_items,
        "total_sales": total_sales,
        "reconciliation_difference": total_sales - classified_total,
    }

    # The registered taxpayer identity belongs to the Business Entity.
    # The store supplies the address and branch code for the location issuing
    # this document. Legacy store-level TIN remains a fallback for unassigned
    # entities while existing customer records are being migrated.
    seller = {
        "registered_name": entity.registered_name if entity else store.name,
        "business_name": entity.business_name if entity else "",
        "tax_registration_status": entity.tax_registration_status if entity else "",
        "tin": (entity.tin if entity and entity.tin else store.tin),
        "branch_code": store.branch_code or "",
        "registered_address": store.address,
        "city": store.city,
        "province": store.province,
        "postal_code": store.postal_code,
    }
    terminal = sale.terminal
    receipt_format = (terminal.printer_settings()["receipt_format"]
                      if terminal and terminal.store_id == sale.store_id else "roll80")
    return {
        "receipt_format": receipt_format,
        "sale": sale,
        "items": items,
        "total_quantity": total_quantity,
        "payments": sale.payments.all(),
        "credit": getattr(sale, "credit_receivable", None),
        "store": store,
        "seller": seller,
        "tax_summary": tax_summary,
        "prices_include_tax": (
            sale.prices_include_tax
            if sale.prices_include_tax is not None
            else store.prices_include_tax
        ),
    }


# ================================================================== returns
@access_required(RETURNS)
def return_list(request):
    qs = scope_store(SaleReturn.objects.select_related("sale", "created_by"), request.user, "sale__store")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(number__icontains=q) | Q(sale__number__icontains=q) | Q(reason__icontains=q))
    return render_list(
        request, qs, title="Sales returns", icon="fa-rotate-left", search_placeholder="Search return, receipt or reason",
        create_url=reverse("sales:return_start"), create_label="New return",
        columns=[Column("Return", "number", "link", link="sales:return_detail"), Column("Original sale", "sale.number"),
                 Column("Date", "created_at", "datetime"), Column("Reason", "reason"),
                 Column("Refund", "refund_amount", "money", "end"), Column("Method", "get_refund_method_display"),
                 Column("By", "created_by.username")],
        actions=[{"label": "Open", "url": "sales:return_detail", "icon": "fa-eye"}], empty_text="No returns yet.",
    )


@access_required(RETURNS)
def return_start(request):
    number = request.GET.get("number", "").strip()
    if number:
        sale = scope_store(Sale.objects.all(), request.user, "store").filter(number__iexact=number).first()
        if sale:
            return redirect("sales:return_create", pk=sale.pk)
        messages.error(request, f"No sale found with receipt number '{number}'.")
    return render(request, "sales/return_start.html", {"number": number})


@access_required(RETURNS)
def return_create(request, pk):
    sale = get_object_or_404(scope_store(Sale.objects.select_related("store"), request.user, "store"), pk=pk)
    items = [i for i in sale.items.all() if i.returnable_quantity > 0]
    if not items:
        messages.info(request, "Everything on this sale has already been returned.")
        return redirect("sales:sale_detail", pk=pk)
    error = None
    if request.method == "POST":
        entries = []
        try:
            for item in items:
                raw = request.POST.get(f"qty_{item.pk}", "").strip()
                if raw in ("", "0"):
                    continue
                try:
                    qty = Decimal(raw)
                except InvalidOperation:
                    raise SaleError(f"Enter a number for {item.product_name}.")
                entries.append({"sale_item_id": item.pk, "quantity": qty,
                                "condition": request.POST.get(f"condition_{item.pk}", "resellable"),
                                "restock": request.POST.get(f"restock_{item.pk}") == "on"})
            ret = services.process_return(sale=sale, user=request.user, items=entries, reason=request.POST.get("reason", ""),
                                          refund_method=request.POST.get("refund_method", ""), request=request)
        except (SaleError, StockError) as exc:
            error = str(exc)
        else:
            messages.success(request, f"Return {ret.number} recorded. Refund the customer {ret.refund_amount:,.2f}.")
            return redirect("sales:return_detail", pk=ret.pk)
    return render(request, "sales/return_form.html", {
        "sale": sale, "items": items, "error": error, "posted": request.POST,
        "methods": SaleReturn.RefundMethod.choices})


@access_required(RETURNS)
def return_detail(request, pk):
    ret = get_object_or_404(scope_store(SaleReturn.objects.select_related("sale", "created_by"), request.user, "sale__store"), pk=pk)
    return render(request, "sales/return_detail.html", {"ret": ret, "items": ret.items.select_related("sale_item")})

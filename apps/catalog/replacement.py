"""Controlled made-to-order -> supplier-stocked succession, without rewriting history."""
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from . import fulfillment
from .models import Product, ProductVariant, UnitConversion
from .services import generate_sku, generate_internal_barcode, set_primary_barcode


def successor(product):
    return Product.objects.filter(replaces_id=product.pk,
                                  business_entity_id=product.business_entity_id).first()


def status_blocker(product, activating):
    if activating and product.replaces_id and not product.replacement_completed_at:
        return "Complete the controlled replacement before activating this product."
    child = successor(product)
    if child:
        if activating and child.replacement_completed_at:
            return "This product was replaced. Keep its original records for returns."
        if not activating and not child.replacement_completed_at:
            return "Complete the controlled replacement instead of archiving the original."
    return ""


def linked(product):
    return bool(product.replaces_id or successor(product))


def allowed(actor, scope):
    from apps.stores.models import BusinessEntity
    from . import secure_products as catalog
    return (
        BusinessEntity.objects.filter(pk=scope.business_id, primary_owner_id=actor.pk).exists()
        and catalog._synchronized("catalog:product_create")
        and catalog._synchronized("catalog:product_toggle")
        and catalog._allowed(actor, scope, *(catalog._contract(a) for a in
                                            ("view", "update", "create", "activate", "deactivate")))
    )


def source_valid(product):
    return product.is_active and product.made_to_order and not product.replaces_id


def blockers(product):
    from apps.core.lifecycle import rules
    from apps.inventory.models import StockAdjustment, StockCountItem, StockTransferItem
    from apps.commerce.models import OrderLine, OrderRequest
    from apps.sales.models import KioskOrder

    result = []
    # Additional active variants are retired together, not removed individually.
    for qs, field, message in rules(Product):
        if field == "product" and qs.model is ProductVariant:
            continue
        if qs.filter(**{field: product.pk}).exists():
            result.append(message)
    ids = set(product.variants.values_list("pk", flat=True))
    if StockCountItem.objects.filter(variant_id__in=ids, count__status="pending").exists():
        result.append("Resolve pending stock counts.")
    if StockTransferItem.objects.filter(variant_id__in=ids).exclude(
            transfer__status__in=["completed", "cancelled", "rejected"]).exists():
        result.append("Resolve open stock transfers.")
    drafts = StockAdjustment.objects.filter(branch__business_entity_id=product.business_entity_id,
                                            status__in=["draft", "pending"])
    keys = {str(pk) for pk in ids}
    if any(str(line.get("variant")) in keys for lines in drafts.values_list("lines", flat=True).iterator()
           for line in lines if isinstance(line, dict)):
        result.append("Resolve pending stock adjustments.")
    if fulfillment.on_hold(product):
        result.append("Complete or discard held sales.")
    if OrderLine.objects.filter(variant_id__in=ids).exclude(order__status__in=[
            OrderRequest.Status.COMPLETED, OrderRequest.Status.CANCELLED,
            OrderRequest.Status.REJECTED]).exists():
        result.append("Complete or cancel open online orders and quotation requests.")
    kiosks = KioskOrder.objects.filter(device__warehouse__store__business_entity_id=product.business_entity_id,
                                       sale__isnull=True, cancelled_at__isnull=True,
                                       created_at__gte=timezone.now() - timedelta(hours=2))
    if any(str(line.get("variant_id")) in keys for items in kiosks.values_list("items", flat=True).iterator()
           for line in items if isinstance(line, dict)):
        result.append("Complete or cancel pending kiosk orders.")
    return result


def create_draft(source):
    variants = list(source.variants.select_for_update().filter(is_active=True).order_by("pk"))
    if not any(v.is_default for v in variants):
        raise ValidationError("The original product needs an active default variant.")
    copy_fields = ("name", "description", "category_id", "subcategory_id", "brand_id", "base_unit_id",
                   "purchase_unit_id", "selling_unit_id", "tax_type", "is_sc_pwd_20_eligible",
                   "is_bnpc_5_eligible", "image", "min_stock_level", "reorder_level")
    new = Product.objects.create(
        business_entity_id=source.business_entity_id, replaces=source, is_active=False,
        **{field: getattr(source, field) for field in copy_fields},
    )
    for old in variants:
        variant = ProductVariant.objects.create(
            product=new, name=old.name, size=old.size, color=old.color,
            selling_price=old.selling_price, wholesale_price=old.wholesale_price, image=old.image,
            is_default=old.is_default, is_active=False,
            sku=generate_sku(new.category, business_entity_id=new.business_entity_id),
        )
        set_primary_barcode(variant, generate_internal_barcode(business_entity_id=new.business_entity_id))
    for conversion in source.unit_conversions.select_related("from_unit", "to_unit"):
        if all(u.is_active and u.business_entity_id in (None, source.business_entity_id)
               for u in (conversion.from_unit, conversion.to_unit)):
            UnitConversion.objects.create(product=new, from_unit=conversion.from_unit,
                                          to_unit=conversion.to_unit, factor=conversion.factor)
    return new


def complete(source, new):
    from apps.customers.models import CustomerCatalogListing

    if (not source_valid(source) or new.replaces_id != source.pk
            or new.business_entity_id != source.business_entity_id or new.is_active
            or new.replacement_completed_at or new.made_to_order):
        raise ValidationError("The replacement is not ready. Reopen the product.")
    list(source.variants.select_for_update().order_by("pk").values_list("pk", flat=True))
    issues = blockers(source)
    if issues:
        raise ValidationError(issues)
    # Keep all original SKUs, recipes and sale/return references.
    featured = source.featured
    source.is_active = source.featured = False
    source.save(update_fields=["is_active", "featured", "updated_at"])
    source.variants.update(is_active=False, updated_at=timezone.now())
    CustomerCatalogListing.objects.filter(
        storefront__business_id=source.business_entity_id, variant__product=source,
    ).update(published=False, updated_at=timezone.now())
    new.replacement_completed_at = timezone.now()
    new.is_active = True
    new.featured = featured
    new.save(update_fields=["replacement_completed_at", "is_active", "featured", "updated_at"])
    new.variants.update(is_active=True, updated_at=timezone.now())


def view(request, scope, source):
    from django.contrib import messages
    from django.shortcuts import render, redirect
    from apps.audit_logs import services as audit
    from . import secure_products as catalog

    if not allowed(request.user, scope) or not source_valid(source):
        raise PermissionDenied("Only the business owner can replace an active made-to-order product.")
    new = Product.objects.select_for_update().filter(
        replaces=source, business_entity_id=scope.business_id).first()
    if request.method == "POST":
        post = request.POST
        if (request.GET or request.FILES or set(post) - {"csrfmiddlewaretoken", "operation",
                "workspace_revision", "version", "replacement_version"}
                or any(len(v) != 1 for _, v in post.lists())):
            raise PermissionDenied("Invalid replacement request.")
        catalog._require_current(request, scope, source)
        if new and post.get("replacement_version") != catalog._version(new, scope):
            raise PermissionDenied("Replacement changed. Reopen the preview.")
        operation = post.get("operation")
        if operation not in ("replacement_prepare", "replacement_complete"):
            raise PermissionDenied
        try:
            with transaction.atomic():
                if not new:
                    new = create_draft(source)
                    audit.record(audit.Action.CREATE, "catalog", request=request, instance=new,
                                 new={"replaces": source.pk}, message="Prepared stocked product replacement")
                if operation == "replacement_complete":
                    complete(source, new)
                    audit.record(audit.Action.UPDATE, "catalog", request=request, instance=source,
                                 old={"is_active": True}, new={"is_active": False, "replacement": new.pk},
                                 message="Replaced made-to-order product with supplier-stocked product")
                    audit.record(audit.Action.UPDATE, "catalog", request=request, instance=new,
                                 new={"is_active": True, "replaces": source.pk}, message="Activated stocked replacement")
        except (ValidationError, IntegrityError) as exc:
            messages.error(request, " ".join(exc.messages) if isinstance(exc, ValidationError)
                           else "The replacement changed concurrently. Reopen and retry.")
            return redirect(catalog.reverse("catalog:product_edit", args=[source.pk]) + "?replace=1")
        messages.success(request, "Stocked replacement activated. Receive stock and publish it when ready."
                         if operation == "replacement_complete" else "Replacement prepared. Original product remains active.")
        return redirect(catalog._product_destination(new.pk))
    return render(request, "catalog/product_replacement.html", {
        "product": source, "replacement": new, "issues": blockers(source),
        "variants": source.variants.filter(is_active=True),
        "version": catalog._version(source, scope),
        "replacement_version": catalog._version(new, scope) if new else "",
        "workspace_revision": scope.revision,
    })

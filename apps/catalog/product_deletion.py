import logging

from dataclasses import dataclass, field
from django.db import transaction
from apps.catalog.models import Product, ProductVariant
from apps.audit_logs import services as audit
from apps.suppliers.models import SupplierProduct
from apps.purchases.models import PurchaseOrderItem, PurchaseReturnItem
from apps.sales.models import SaleItem, SaleReturnItem

from apps.inventory.models import (
    Batch,
    StockCountItem,
    StockLevel,
    StockMovement,
    StockReservation,
    StockTransferItem,
)

logger = logging.getLogger(__name__)

@dataclass
class ProductDeletionCheck:
    can_delete: bool
    reasons: list[str] = field(default_factory=list)


@dataclass
class ProductDeletionResult:
    deleted: bool
    product_id: int
    product_name: str = ""
    reasons: list[str] = field(default_factory=list)

def get_product_deletion_checks(products):
    """
    Check deletion eligibility for multiple products efficiently.

    Uses variant IDs to identify blocked products while keeping
    database queries independent of the number of products.
    """
    products = list(products)
    product_ids = [product.pk for product in products]

    if not product_ids:
        return {}

    checks = {
        product_id: ProductDeletionCheck(can_delete=True)
        for product_id in product_ids
    }

    for pk in Product.objects.filter(pk__in=product_ids, promotions__isnull=False).values_list("pk", flat=True).distinct():
        checks[pk].reasons.append("The product belongs to a promotion.")
        checks[pk].can_delete = False

    from django.db.models import Q
    for pk in Product.objects.filter(pk__in=product_ids).filter(
            Q(replaces__isnull=False) | Q(replacement_product__isnull=False)).values_list("pk", flat=True):
        checks[pk].can_delete = False
        checks[pk].reasons.append("Keep the linked product replacement history.")

    # Map every variant to its owning product.
    variants = ProductVariant.objects.filter(
        product_id__in=product_ids
    ).values_list(
        "pk",
        "product_id",
    )

    variant_to_product = {
        variant_id: product_id
        for variant_id, product_id in variants
    }

    variant_ids = list(variant_to_product.keys())

    if not variant_ids:
        return checks

    def mark_blocked(queryset, variant_lookup, message):
        blocked_variant_ids = queryset.values_list(
            variant_lookup,
            flat=True,
        ).distinct()

        for variant_id in blocked_variant_ids:
            product_id = variant_to_product.get(variant_id)

            if product_id is not None:
                if message not in checks[product_id].reasons:
                    checks[product_id].reasons.append(message)

    # Purchase and inventory history.
    blockers = [
        (
            PurchaseOrderItem,
            "The product has purchase order history.",
        ),
        (
            PurchaseReturnItem,
            "The product has purchase return history.",
        ),
        (
            SaleItem,
            "The product has sales history.",
        ),
        (
            StockMovement,
            "The product has stock movement history.",
        ),
        (
            Batch,
            "The product has inventory batch history.",
        ),
        (
            StockTransferItem,
            "The product has stock transfer history.",
        ),
        (
            StockCountItem,
            "The product has physical stock count history.",
        ),
        (
            StockReservation,
            "The product has active stock reservations.",
        ),
        (   
            SupplierProduct, 
            "The product is linked to one or more suppliers."
        ),
    ]

    for model, message in blockers:
        queryset = model.objects.filter(
            variant__in=variant_ids
        )

        mark_blocked(
            queryset,
            "variant_id",
            message,
        )

    # Sales return history.
    sales_returns = SaleReturnItem.objects.filter(
        sale_item__variant__in=variant_ids
    )

    mark_blocked(
        sales_returns,
        "sale_item__variant_id",
        "The product has sales return history.",
    )

    # Nonzero stock.
    stock_levels = StockLevel.objects.filter(
        variant__in=variant_ids
    ).exclude(
        quantity=0
    )

    mark_blocked(
        stock_levels,
        "variant_id",
        "The product still has stock in one or more warehouses.",
    )

    # Update eligibility.
    for check in checks.values():
        check.can_delete = not check.reasons

    return checks


def check_product_deletion(product):
    """Check deletion eligibility for a single product."""
    return get_product_deletion_checks([product])[product.pk]


def _collect_product_images(product, variants):
    """
    Collect product and variant images before their database records
    are deleted.
    """
    images = []

    if product.image:
        images.append(
            (product.image.storage, product.image.name)
        )

    for variant in variants:
        if variant.image:
            images.append(
                (variant.image.storage, variant.image.name)
            )

    return list(dict.fromkeys(images))


def _delete_unreferenced_product_images(images):
    """
    Delete image files only when no remaining product or variant
    references the same storage path.
    """
    for storage, image_name in images:
        try:
            product_reference_exists = Product.objects.filter(
                image=image_name
            ).exists()

            variant_reference_exists = ProductVariant.objects.filter(
                image=image_name
            ).exists()

            if product_reference_exists or variant_reference_exists:
                continue

            storage.delete(image_name)

        except Exception:
            logger.exception(
                "Failed to clean up product image: %s",
                image_name,
            )


def permanently_delete_product(product_id, *, request=None, products=None):
    """
    Permanently delete a product only when it has no transaction
    or inventory history.

    The product and its variants are locked while eligibility is
    checked and deletion is performed.
    """

    with transaction.atomic():
        try:
            product = (
                (Product.objects if products is None else products)
                .select_for_update()
                .get(pk=product_id)
            )
        except Product.DoesNotExist:
            return ProductDeletionResult(
                deleted=False,
                product_id=product_id,
                reasons=["Product no longer exists."],
            )

        # Lock the variants before checking their history.
        variants = list(
            product.variants.select_for_update().order_by("pk")
        )
        variant_ids = [variant.pk for variant in variants]

        # Collect images before deleting the product and its variants.
        images_to_delete = _collect_product_images(product, variants)

        check = check_product_deletion(product)

        if not check.can_delete:
            return ProductDeletionResult(
                deleted=False,
                product_id=product.pk,
                product_name=product.name,
                reasons=check.reasons,
            )

        # Remove zero-quantity stock records only.
        StockLevel.objects.select_for_update().filter(
            variant_id__in=variant_ids,
            quantity=0,
        ).delete()

        product_name = product.name

        # Record the deletion before removing the product.
        audit.record(
            audit.Action.DELETE,
            "catalog",
            request=request,
            instance=product,
            old={
                "name": product.name,
                "is_active": product.is_active,
                "variant_count": len(variants),
            },
            message=f"Product permanently deleted: {product.name}",
        )

        product.delete()

        # Delete image files only after the database transaction commits.
        if images_to_delete:
            transaction.on_commit(
                lambda: _delete_unreferenced_product_images(images_to_delete)
            )

        return ProductDeletionResult(
            deleted=True,
            product_id=product_id,
            product_name=product_name,
        )
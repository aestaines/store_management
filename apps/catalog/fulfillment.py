"""Product-wide stock policy checks, including inactive variants and other branches."""


def blocker(product):
    from apps.inventory.models import (StockAdjustment, StockCountItem, StockLevel,
                                       StockMovement, StockReservation, StockTransferItem)
    from apps.purchases.models import PurchaseOrderItem
    from apps.sales.models import SaleItem

    if product.recipe.exists() or product.variants.filter(recipe_uses__isnull=False).exists():
        return "Remove recipe ingredients before changing fulfillment."
    variants = set(product.variants.values_list("pk", flat=True))
    if StockLevel.objects.filter(variant_id__in=variants).exclude(quantity=0).exists():
        return "This product has a stock balance. Check all variants and branches."
    if StockReservation.active().filter(variant_id__in=variants).exists():
        return "Stock is reserved. Resolve the reservation first."
    if SaleItem.objects.filter(variant_id__in=variants).exists():
        return "Sales history requires the original stock policy for returns."
    if StockMovement.objects.filter(variant_id__in=variants).exists():
        return "Inventory movements require the original stock policy."
    if PurchaseOrderItem.objects.filter(variant_id__in=variants).exclude(
            purchase_order__status="cancelled").exists():
        return "This product is on a purchase order."
    if StockTransferItem.objects.filter(variant_id__in=variants).exclude(
            transfer__status__in=["cancelled", "rejected"]).exists():
        return "This product is on a stock transfer."
    if StockCountItem.objects.filter(variant_id__in=variants, count__status__in=["open", "pending"]).exists():
        return "Finish or cancel the open stock count first."

    ids = {str(pk) for pk in variants}
    if on_hold(product):
        return "Complete or discard the held sale first."
    drafts = StockAdjustment.objects.filter(branch__business_entity_id=product.business_entity_id,
                                            status__in=["draft", "pending"])
    for lines in drafts.order_by().values_list("lines", flat=True).iterator():
        if any(str(line.get("variant")) in ids for line in lines if isinstance(line, dict)):
            return "Resolve the pending stock adjustment first."
    return ""


def on_hold(product):
    from apps.sales.models import SuspendedSale

    ids = {str(pk) for pk in product.variants.values_list("pk", flat=True)}
    holds = SuspendedSale.objects.filter(store__business_entity_id=product.business_entity_id)
    return any(str(line.get("variant_id")) in ids
               for cart in holds.order_by().values_list("cart", flat=True).iterator()
               for line in cart if isinstance(line, dict))

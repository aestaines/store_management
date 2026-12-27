
from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Q
from django.utils import timezone

from .models import Promotion
from .scope import business_promotions


CENT = Decimal("0.01")


def money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def get_best_promotion(*, variant, store, unit_price, on_date=None):
    """
    Find the best eligible promotion for a product variant
    at a particular store.

    Fixed amount discounts apply per selling unit.
    Promotions are never stacked.
    """

    if on_date is None:
        on_date = timezone.localdate()

    unit_price = Decimal(unit_price)

    if unit_price <= 0 or store is None or variant.product.business_entity_id != store.business_entity_id:
        return None

    if store.business_entity_id:
        from apps.core import store_promotions
        if store_promotions.enabled():
            from apps.core.entitlements import module_status
            if not module_status(business_id=store.business_entity_id, branch_id=store.pk,
                                 key=store_promotions.PROMOTIONS).ready:
                return None

    promotions = (
        business_promotions(store.business_entity_id).filter(
            is_active=True,
            starts_on__lte=on_date,
            ends_on__gte=on_date,
            products=variant.product,
        )
        .filter(
            Q(stores__isnull=True) | Q(stores=store)
        )
        .distinct()
    )

    best = None

    for promotion in promotions:
        if promotion.discount_type == Promotion.DiscountType.PERCENT:
            discount = money(
                unit_price * promotion.discount_value / Decimal("100")
            )

        elif promotion.discount_type == Promotion.DiscountType.AMOUNT:
            discount = money(promotion.discount_value)

        else:
            continue

        # A promotion cannot discount more than the selling price.
        discount = min(discount, unit_price)

        final_price = money(unit_price - discount)

        if best is None or discount > best["discount"]:
            best = {
                "promotion": promotion,
                "original_price": money(unit_price),
                "discount": discount,
                "final_price": final_price,
            }

    return best

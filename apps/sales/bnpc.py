
from django.db import transaction

from apps.customers.models import Customer

from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.utils import timezone

from .models import BNPCWeeklyUsage


CENT = Decimal("0.01")
BNPC_RATE = Decimal("0.05")
BNPC_WEEKLY_LIMIT = Decimal("125.00")


def money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def get_week_start(on_date=None):
    """
    Return Monday of the calendar week.

    Example:
    Monday through Sunday share the same week_start date.
    """
    on_date = on_date or timezone.localdate()
    return on_date - timedelta(days=on_date.weekday())


def get_bnpc_usage(customer, on_date=None):
    """
    Get the customer's BNPC usage for the current calendar week.
    Usage is shared across all stores.
    """
    if customer is None:
        return None

    week_start = get_week_start(on_date)

    usage = BNPCWeeklyUsage.objects.filter(
        customer=customer,
        week_start=week_start,
    ).first()

    if usage is None:
        return {
            "week_start": week_start,
            "discount_used": Decimal("0.00"),
            "qualified_purchase_total": Decimal("0.00"),
            "remaining_discount": BNPC_WEEKLY_LIMIT,
        }

    remaining = max(
        Decimal("0.00"),
        BNPC_WEEKLY_LIMIT - usage.discount_used,
    )

    return {
        "week_start": week_start,
        "discount_used": usage.discount_used,
        "qualified_purchase_total": usage.qualified_purchase_total,
        "remaining_discount": remaining,
    }


def calculate_bnpc_discount(
    *,
    customer,
    product,
    qualified_purchase_amount,
    on_date=None,
):
    """
    Calculate a preliminary BNPC discount for one eligible product line.

    This function does not update the weekly ledger.
    The final checkout process must lock and update the ledger
    inside a database transaction.
    """
    if customer is None:
        return Decimal("0.00")

    if not customer.is_active:
        return Decimal("0.00")

    if not customer.bnpc_id_verified or not customer.bnpc_booklet_verified:
        return Decimal("0.00")

    if not product.is_bnpc_5_eligible:
        return Decimal("0.00")

    purchase_amount = money(qualified_purchase_amount)

    if purchase_amount <= 0:
        return Decimal("0.00")

    usage = get_bnpc_usage(customer, on_date)

    if usage is None:
        return Decimal("0.00")

    discount = money(purchase_amount * BNPC_RATE)

    return min(
        discount,
        usage["remaining_discount"],
    )


@transaction.atomic
def apply_bnpc_discount(
    *,
    customer,
    product,
    qualified_purchase_amount,
    on_date=None,
):
    """
    Calculate and record BNPC usage safely.

    Must be called during checkout. The customer row is locked first
    to prevent simultaneous transactions from exceeding the weekly cap.

    qualified_purchase_amount must be based on the regular retail price
    of eligible products, before promotional or other discounts.
    """
    if customer is None:
        return {
            "discount": Decimal("0.00"),
            "qualified_purchase_amount": Decimal("0.00"),
        }

    # Lock the customer first. This also protects the first transaction
    # of a week when no BNPCWeeklyUsage record exists yet.
    locked_customer = (
        Customer.objects
        .select_for_update()
        .get(pk=customer.pk)
    )

    if not locked_customer.is_active:
        return {
            "discount": Decimal("0.00"),
            "qualified_purchase_amount": Decimal("0.00"),
        }

    if not locked_customer.bnpc_id_verified:
        return {
            "discount": Decimal("0.00"),
            "qualified_purchase_amount": Decimal("0.00"),
        }

    if not locked_customer.bnpc_booklet_verified:
        return {
            "discount": Decimal("0.00"),
            "qualified_purchase_amount": Decimal("0.00"),
        }

    if not product.is_bnpc_5_eligible:
        return {
            "discount": Decimal("0.00"),
            "qualified_purchase_amount": Decimal("0.00"),
        }

    purchase_amount = money(qualified_purchase_amount)

    if purchase_amount <= 0:
        return {
            "discount": Decimal("0.00"),
            "qualified_purchase_amount": Decimal("0.00"),
        }

    week_start = get_week_start(on_date)

    # The customer lock prevents concurrent transactions from creating
    # or updating separate usage records for the same customer and week.
    usage, _ = BNPCWeeklyUsage.objects.get_or_create(
        customer=locked_customer,
        week_start=week_start,
        defaults={
            "discount_used": Decimal("0.00"),
            "qualified_purchase_total": Decimal("0.00"),
        },
    )

    remaining_discount = max(
        Decimal("0.00"),
        BNPC_WEEKLY_LIMIT - usage.discount_used,
    )

    if remaining_discount <= 0:
        return {
            "discount": Decimal("0.00"),
            "qualified_purchase_amount": Decimal("0.00"),
        }

    # Calculate how much of this purchase can still receive the
    # 5% benefit without exceeding the remaining weekly allowance.
    maximum_qualified_amount = money(
        remaining_discount / BNPC_RATE
    )

    applied_purchase_amount = min(
        purchase_amount,
        maximum_qualified_amount,
    )

    discount = min(
        money(applied_purchase_amount * BNPC_RATE),
        remaining_discount,
    )

    if discount <= 0:
        return {
            "discount": Decimal("0.00"),
            "qualified_purchase_amount": Decimal("0.00"),
        }

    usage.discount_used += discount
    usage.qualified_purchase_total += applied_purchase_amount

    usage.save(
        update_fields=[
            "discount_used",
            "qualified_purchase_total",
            "updated_at",
        ]
    )

    return {
        "discount": discount,
        "qualified_purchase_amount": applied_purchase_amount,
    }

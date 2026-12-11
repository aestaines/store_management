
from datetime import date
from decimal import Decimal

from django.test import TestCase

from apps.catalog.models import (
    Category,
    Product,
    ProductVariant,
    UnitOfMeasurement,
)
from apps.customers.models import Customer

from apps.sales.bnpc import (
    BNPC_WEEKLY_LIMIT,
    apply_bnpc_discount,
    calculate_bnpc_discount,
    get_bnpc_usage,
    get_week_start,
)

class BNPCCalculationTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.unit = UnitOfMeasurement.objects.create(
            name="Piece",
            abbreviation="pc",
        )

        cls.category = Category.objects.create(
            name="Basic Necessities",
            code="BNPC",
        )

        cls.product = Product.objects.create(
            name="Eligible Rice",
            category=cls.category,
            base_unit=cls.unit,
            is_bnpc_5_eligible=True,
        )

        cls.variant = ProductVariant.objects.create(
            product=cls.product,
            name="Standard",
            sku="BNPC-RICE-001",
            selling_price=Decimal("100.00"),
            is_default=True,
        )

        cls.customer = Customer.objects.create(
            name="BNPC Test Customer",
            bnpc_id_verified=True,
            bnpc_booklet_verified=True,
        )

    def test_week_starts_on_monday(self):
        self.assertEqual(
            get_week_start(date(2026, 12, 10)),
            date(2026, 12, 7),
        )

    def test_weekend_belongs_to_same_week(self):
        self.assertEqual(
            get_week_start(date(2026, 12, 13)),
            date(2026, 12, 7),
        )

    def test_customer_without_bnpc_verification_gets_no_discount(self):
        self.customer.bnpc_id_verified = False
        self.customer.save()

        discount = calculate_bnpc_discount(
            customer=self.customer,
            product=self.product,
            qualified_purchase_amount=Decimal("1000.00"),
            on_date=date(2026, 12, 10),
        )

        self.assertEqual(discount, Decimal("0.00"))

    def test_ineligible_product_gets_no_discount(self):
        self.product.is_bnpc_5_eligible = False
        self.product.save()

        discount = calculate_bnpc_discount(
            customer=self.customer,
            product=self.product,
            qualified_purchase_amount=Decimal("1000.00"),
            on_date=date(2026, 12, 10),
        )

        self.assertEqual(discount, Decimal("0.00"))

    def test_calculates_five_percent_discount(self):
        discount = calculate_bnpc_discount(
            customer=self.customer,
            product=self.product,
            qualified_purchase_amount=Decimal("1000.00"),
            on_date=date(2026, 12, 10),
        )

        self.assertEqual(discount, Decimal("50.00"))

    def test_discount_is_capped_at_weekly_limit(self):
        discount = calculate_bnpc_discount(
            customer=self.customer,
            product=self.product,
            qualified_purchase_amount=Decimal("5000.00"),
            on_date=date(2026, 12, 10),
        )

        self.assertEqual(discount, BNPC_WEEKLY_LIMIT)

    def test_existing_weekly_usage_reduces_remaining_discount(self):
        from apps.sales.models import BNPCWeeklyUsage

        BNPCWeeklyUsage.objects.create(
            customer=self.customer,
            week_start=date(2026, 12, 7),
            discount_used=Decimal("80.00"),
            qualified_purchase_total=Decimal("1600.00"),
        )

        usage = get_bnpc_usage(
            self.customer,
            date(2026, 12, 10),
        )

        self.assertEqual(
            usage["remaining_discount"],
            Decimal("45.00"),
        )

    def test_calculation_respects_remaining_weekly_limit(self):
        from apps.sales.models import BNPCWeeklyUsage

        BNPCWeeklyUsage.objects.create(
            customer=self.customer,
            week_start=date(2026, 12, 7),
            discount_used=Decimal("80.00"),
            qualified_purchase_total=Decimal("1600.00"),
        )

        discount = calculate_bnpc_discount(
            customer=self.customer,
            product=self.product,
            qualified_purchase_amount=Decimal("2000.00"),
            on_date=date(2026, 12, 10),
        )

        self.assertEqual(discount, Decimal("45.00"))

    def test_no_customer_gets_no_discount(self):
        discount = calculate_bnpc_discount(
            customer=None,
            product=self.product,
            qualified_purchase_amount=Decimal("1000.00"),
            on_date=date(2026, 12, 10),
        )

        self.assertEqual(discount, Decimal("0.00"))

    def test_zero_purchase_gets_no_discount(self):
        discount = calculate_bnpc_discount(
            customer=self.customer,
            product=self.product,
            qualified_purchase_amount=Decimal("0.00"),
            on_date=date(2026, 12, 10),
        )

        self.assertEqual(discount, Decimal("0.00"))


class BNPCLedgerTests(BNPCCalculationTests):

    def test_applying_discount_creates_weekly_usage(self):
        from apps.sales.models import BNPCWeeklyUsage

        result = apply_bnpc_discount(
            customer=self.customer,
            product=self.product,
            qualified_purchase_amount=Decimal("1000.00"),
            on_date=date(2026, 12, 10),
        )

        self.assertEqual(result["discount"], Decimal("50.00"))
        self.assertEqual(
            result["qualified_purchase_amount"],
            Decimal("1000.00"),
        )

        usage = BNPCWeeklyUsage.objects.get(
            customer=self.customer,
            week_start=date(2026, 12, 7),
        )

        self.assertEqual(usage.discount_used, Decimal("50.00"))
        self.assertEqual(
            usage.qualified_purchase_total,
            Decimal("1000.00"),
        )

    def test_second_purchase_updates_existing_usage(self):
        from apps.sales.models import BNPCWeeklyUsage

        first = apply_bnpc_discount(
            customer=self.customer,
            product=self.product,
            qualified_purchase_amount=Decimal("1000.00"),
            on_date=date(2026, 12, 10),
        )

        second = apply_bnpc_discount(
            customer=self.customer,
            product=self.product,
            qualified_purchase_amount=Decimal("1000.00"),
            on_date=date(2026, 12, 11),
        )

        self.assertEqual(first["discount"], Decimal("50.00"))
        self.assertEqual(second["discount"], Decimal("50.00"))

        usage = BNPCWeeklyUsage.objects.get(
            customer=self.customer,
            week_start=date(2026, 12, 7),
        )

        self.assertEqual(usage.discount_used, Decimal("100.00"))
        self.assertEqual(
            usage.qualified_purchase_total,
            Decimal("2000.00"),
        )

    def test_weekly_discount_never_exceeds_125(self):
        from apps.sales.models import BNPCWeeklyUsage

        apply_bnpc_discount(
            customer=self.customer,
            product=self.product,
            qualified_purchase_amount=Decimal("2000.00"),
            on_date=date(2026, 12, 10),
        )

        result = apply_bnpc_discount(
            customer=self.customer,
            product=self.product,
            qualified_purchase_amount=Decimal("1000.00"),
            on_date=date(2026, 12, 11),
        )

        self.assertEqual(result["discount"], Decimal("25.00"))
        self.assertEqual(
            result["qualified_purchase_amount"],
            Decimal("500.00"),
        )

        usage = BNPCWeeklyUsage.objects.get(
            customer=self.customer,
            week_start=date(2026, 12, 7),
        )

        self.assertEqual(usage.discount_used, BNPC_WEEKLY_LIMIT)
        self.assertEqual(
            usage.qualified_purchase_total,
            Decimal("2500.00"),
        )

    def test_unverified_customer_does_not_create_usage(self):
        from apps.sales.models import BNPCWeeklyUsage

        self.customer.bnpc_id_verified = False
        self.customer.save()

        result = apply_bnpc_discount(
            customer=self.customer,
            product=self.product,
            qualified_purchase_amount=Decimal("1000.00"),
            on_date=date(2026, 12, 10),
        )

        self.assertEqual(result["discount"], Decimal("0.00"))
        self.assertFalse(
            BNPCWeeklyUsage.objects.filter(
                customer=self.customer,
            ).exists()
        )

    def test_ineligible_product_does_not_create_usage(self):
        from apps.sales.models import BNPCWeeklyUsage

        self.product.is_bnpc_5_eligible = False
        self.product.save()

        result = apply_bnpc_discount(
            customer=self.customer,
            product=self.product,
            qualified_purchase_amount=Decimal("1000.00"),
            on_date=date(2026, 12, 10),
        )

        self.assertEqual(result["discount"], Decimal("0.00"))
        self.assertFalse(
            BNPCWeeklyUsage.objects.filter(
                customer=self.customer,
            ).exists()
        )

    def test_new_week_starts_with_fresh_allowance(self):
        from apps.sales.models import BNPCWeeklyUsage

        BNPCWeeklyUsage.objects.create(
            customer=self.customer,
            week_start=date(2026, 12, 7),
            discount_used=Decimal("125.00"),
            qualified_purchase_total=Decimal("2500.00"),
        )

        result = apply_bnpc_discount(
            customer=self.customer,
            product=self.product,
            qualified_purchase_amount=Decimal("1000.00"),
            on_date=date(2026, 12, 14),
        )

        self.assertEqual(result["discount"], Decimal("50.00"))

        new_usage = BNPCWeeklyUsage.objects.get(
            customer=self.customer,
            week_start=date(2026, 12, 14),
        )

        self.assertEqual(new_usage.discount_used, Decimal("50.00"))

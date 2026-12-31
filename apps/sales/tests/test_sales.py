import datetime as dt
import json
import uuid

from io import BytesIO

from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from unittest.mock import patch

from apps.sales.models import PaymentProof

from apps.promotions.models import Promotion
from apps.sales.models import BNPCWeeklyUsage

from decimal import Decimal

from django.urls import reverse
from django.utils import timezone
from django.test import Client, override_settings

from apps.catalog.models import Brand, ProductBarcode, UnitConversion
from apps.core.factories import make_product, make_store, make_unit, on_hand, stock_in
from apps.core.testing import RoleTestCase
from apps.customers.models import Customer
from apps.inventory import services as stock
from apps.inventory.models import StockLevel, StockMovement
from apps.inventory.services import InsufficientStock
from apps.sales import services
from apps.sales.models import (
    Payment,
    Sale,
    SaleReturn,
    SuspendedSale,
    BNPCWeeklyUsage,
)
from apps.sales.services import SaleError
from apps.stores.models import POSTerminal
from apps.stores.terminal_services import acquire_terminal

D = Decimal


class SalesBase(RoleTestCase):
    def setUp(self):
        self.store, self.wh = make_store()
        self.item = make_product("Shampoo", price="112.00", cost="60.00")
        stock_in(self.item, self.wh, 10)

    def sell(self, lines=None, pay="1000", payments=None, key=None, user=None, **kw):
        if lines is None:
            lines = [{"variant": self.item, "quantity": D("2")}]
        payments = payments if payments is not None else [{"method": "cash", "amount": pay}]
        return services.checkout(user=user or self.cashier, store=self.store, warehouse=self.wh, lines=lines, payments=payments,
                                 idempotency_key=key or uuid.uuid4(), **kw)


class PricingTests(SalesBase):
    def test_checkout_revalidates_terminal_lease_inside_transaction(self):
        terminal = POSTerminal.objects.create(
            store=self.store,
            code="LEASE-CHECK",
            name="Lease Check Terminal",
        )
        lease, _ = acquire_terminal(
            terminal_id=terminal.pk,
            user=self.cashier,
            session_key="valid-browser-session",
        )

        with self.assertRaises(SaleError):
            self.sell(
                terminal=terminal,
                terminal_session_key="different-browser-session",
                terminal_token=str(lease.token),
            )

        self.assertEqual(Sale.objects.count(), 0)
        self.assertEqual(on_hand(self.item), D("10"))

    def test_vat_inclusive_totals_and_change(self):
        sale, created = self.sell(pay="300")
        self.assertTrue(created)
        self.assertEqual((sale.subtotal, sale.discount_total, sale.tax_total, sale.total), (D("224.00"), D("0.00"), D("24.00"), D("224.00")))
        self.assertEqual((sale.amount_tendered, sale.change_given), (D("300.00"), D("76.00")))
        item = sale.items.get()
        self.assertEqual((item.net_amount, item.tax_amount, item.line_total), (D("200.00"), D("24.00"), D("224.00")))
        self.assertTrue(sale.number.startswith("MAIN-"))

    def test_percent_discount_reduces_tax_too(self):
        sale, _ = self.sell(discount_type="percent", discount_value=10)
        self.assertEqual((sale.discount_total, sale.total, sale.tax_total), (D("22.40"), D("201.60"), D("21.60")))

    def test_amount_discount_is_shared_between_lines(self):
        other = make_product("Soap", price="200.00", cost="100", tax="exempt")
        stock_in(other, self.wh, 10)
        sale, _ = self.sell(lines=[{"variant": self.item, "quantity": D("1")}, {"variant": other, "quantity": D("1")}],
                            discount_type="amount", discount_value=10)
        self.assertEqual(sale.discount_total, D("10.00"))
        self.assertEqual(sum(i.discount_amount for i in sale.items.all()), D("10.00"))
        self.assertEqual(sale.total, D("302.00"))
        self.assertEqual(sale.items.get(variant=other).tax_amount, D("0.00"))

    def test_tax_added_on_top_when_prices_exclude_tax(self):
        self.store.prices_include_tax = False
        self.store.save()
        item = make_product("Raw", price="100.00")
        stock_in(item, self.wh, 5)
        sale, _ = self.sell(lines=[{"variant": item, "quantity": D("1")}])
        self.assertEqual((sale.tax_total, sale.total), (D("12.00"), D("112.00")))

    def test_discount_limits(self):
        for kind, value in (("percent", 101), ("amount", 99999)):
            with self.assertRaises(SaleError):
                self.sell(discount_type=kind, discount_value=value)
        with self.assertRaises(SaleError):
            self.sell(discount_type="percent", discount_value=10, can_discount=False)
        self.assertEqual(Sale.objects.count(), 0)

    def test_wholesale_price_with_retail_fallback(self):
        bulk = make_product("Bulk", price="100.00", wholesale="90.00", tax="exempt")
        plain = make_product("Plain", price="50.00", tax="exempt")
        stock_in(bulk, self.wh, 5)
        stock_in(plain, self.wh, 5)
        sale, _ = self.sell(lines=[{"variant": bulk, "quantity": D("1")}, {"variant": plain, "quantity": D("1")}], price_type="wholesale")
        self.assertEqual(sale.total, D("140.00"))

    def test_fractional_quantities_only_for_units_that_allow_them(self):
        rice = make_product("Rice", price="50.00", base="kg", decimal=True, tax="exempt")
        stock_in(rice, self.wh, 20)
        sale, _ = self.sell(lines=[{"variant": rice, "quantity": D("0.5")}])
        self.assertEqual(sale.total, D("25.00"))
        self.assertEqual(on_hand(rice), D("19.5"))
        with self.assertRaises(SaleError):
            self.sell(lines=[{"variant": self.item, "quantity": D("1.5")}])

    def test_selling_unit_conversion_deducts_base_units(self):
        eggs = make_product("Eggs", price="120.00", base="pcs", selling_unit=make_unit("doz"), tax="exempt")
        UnitConversion.objects.create(from_unit=make_unit("doz"), to_unit=make_unit("pcs"), factor=12)
        stock_in(eggs, self.wh, 30)
        sale, _ = self.sell(lines=[{"variant": eggs, "quantity": D("2")}])
        self.assertEqual(sale.total, D("240.00"))
        self.assertEqual(on_hand(eggs), D("6"))

    def test_invalid_lines_are_rejected(self):
        for qty in ("0", "-1"):
            with self.assertRaises(SaleError):
                self.sell(lines=[{"variant": self.item, "quantity": D(qty)}])
        with self.assertRaises(SaleError):
            self.sell(lines=[])
        self.item.product.is_active = False
        self.item.product.save()
        with self.assertRaises(SaleError):
            self.sell()


class DiscountComparisonTests(SalesBase):

    def setUp(self):
        super().setUp()

        self.customer = Customer.objects.create(
            name="BNPC Customer",
            bnpc_id_verified=True,
            bnpc_booklet_verified=True,
        )

        self.item.product.is_bnpc_5_eligible = True
        self.item.product.save()

    def create_promotion(self, *, name, discount_value):
        promotion = Promotion.objects.create(
            name=name,
            discount_type=Promotion.DiscountType.PERCENT,
            discount_value=D(discount_value),
            starts_on=timezone.localdate(),
            ends_on=timezone.localdate(),
            is_active=True,
        )
        promotion.products.add(self.item.product)
        return promotion

    def test_promotion_beats_bnpc_when_promotion_is_higher(self):
        promotion = self.create_promotion(
            name="10 Percent Promotion",
            discount_value="10",
        )

        sale, _ = self.sell(customer=self.customer)

        item = sale.items.get()

        # ₱112 x 2 = ₱224 gross
        # 10% promotion = ₱22.40
        self.assertEqual(item.promotion, promotion)
        self.assertEqual(item.promotion_discount_amount, D("22.40"))
        self.assertEqual(item.bnpc_discount_amount, D("0.00"))
        self.assertEqual(sale.promotion_discount_total, D("22.40"))
        self.assertEqual(sale.bnpc_discount_total, D("0.00"))

        # BNPC allowance must not be consumed.
        self.assertEqual(BNPCWeeklyUsage.objects.count(), 0)

    def test_bnpc_beats_promotion_when_bnpc_is_higher(self):
        promotion = self.create_promotion(
            name="2 Percent Promotion",
            discount_value="2",
        )

        sale, _ = self.sell(customer=self.customer)

        item = sale.items.get()

        # BNPC = 5% of ₱224 = ₱11.20
        # Promotion = 2% of ₱224 = ₱4.48
        self.assertIsNone(item.promotion)
        self.assertEqual(item.promotion_discount_amount, D("0.00"))
        self.assertEqual(item.bnpc_discount_amount, D("11.20"))
        self.assertEqual(sale.bnpc_discount_total, D("11.20"))
        self.assertEqual(sale.promotion_discount_total, D("0.00"))

        usage = BNPCWeeklyUsage.objects.get(customer=self.customer)

        self.assertEqual(usage.discount_used, D("11.20"))
        self.assertEqual(usage.qualified_purchase_total, D("224.00"))

    def test_manual_discount_beats_promotion_and_bnpc(self):
        self.create_promotion(
            name="5 Percent Promotion",
            discount_value="5",
        )

        sale, _ = self.sell(
            customer=self.customer,
            discount_type="percent",
            discount_value=D("10"),
            can_discount=True,
        )

        item = sale.items.get()

        # Manual discount = 10% of ₱224 = ₱22.40
        self.assertEqual(item.manual_discount_amount, D("22.40"))
        self.assertEqual(item.promotion_discount_amount, D("0.00"))
        self.assertEqual(item.bnpc_discount_amount, D("0.00"))

        self.assertEqual(sale.manual_discount_total, D("22.40"))
        self.assertEqual(sale.promotion_discount_total, D("0.00"))
        self.assertEqual(sale.bnpc_discount_total, D("0.00"))

        # BNPC allowance must not be consumed.
        self.assertEqual(BNPCWeeklyUsage.objects.count(), 0)

    def test_wholesale_sale_skips_bnpc_discount(self):
        sale, _ = self.sell(
            customer=self.customer,
            price_type=Sale.PriceType.WHOLESALE,
        )

        item = sale.items.get()

        self.assertEqual(item.bnpc_discount_amount, D("0.00"))
        self.assertEqual(sale.bnpc_discount_total, D("0.00"))
        self.assertEqual(BNPCWeeklyUsage.objects.count(), 0)
        
    
    def test_wholesale_sale_skips_retail_promotion(self):
        promotion = self.create_promotion(
            name="10 Percent Retail Promotion",
            discount_value="10",
        )

        sale, _ = self.sell(
            customer=self.customer,
            price_type=Sale.PriceType.WHOLESALE,
        )

        item = sale.items.get()

        # Wholesale price is used, and retail promotion is not applied.
        self.assertEqual(item.unit_price, D("112.00"))
        self.assertIsNone(item.promotion)
        self.assertEqual(item.promotion_discount_amount, D("0.00"))
        self.assertEqual(sale.promotion_discount_total, D("0.00"))

        # BNPC is also unavailable for wholesale sales.
        self.assertEqual(item.bnpc_discount_amount, D("0.00"))
        self.assertEqual(sale.bnpc_discount_total, D("0.00"))
        self.assertEqual(BNPCWeeklyUsage.objects.count(), 0)
    
    def test_bnpc_weekly_limit_is_shared_across_successive_sales(self):
        # First purchase: ₱1,000 × 5% = ₱50
        first_product = make_product(
            "BNPC Item 1",
            price="1000.00",
            tax="exempt",
        )
        first_product.product.is_bnpc_5_eligible = True
        first_product.product.save()
        stock_in(first_product, self.wh, 10)

        first_sale, _ = self.sell(
            lines=[{"variant": first_product, "quantity": D("1")}],
            customer=self.customer,
            pay="2000",
        )

        self.assertEqual(first_sale.bnpc_discount_total, D("50.00"))

        # Second purchase: another ₱1,000, but only ₱75 remains.
        second_product = make_product(
            "BNPC Item 2",
            price="1000.00",
            tax="exempt",
        )
        second_product.product.is_bnpc_5_eligible = True
        second_product.product.save()
        stock_in(second_product, self.wh, 10)

        second_sale, _ = self.sell(
            lines=[{"variant": second_product, "quantity": D("1")}],
            customer=self.customer,
            pay="2000",
        )

        self.assertEqual(second_sale.bnpc_discount_total, D("50.00"))

        usage = BNPCWeeklyUsage.objects.get(customer=self.customer)
        self.assertEqual(usage.discount_used, D("100.00"))

    def test_bnpc_weekly_limit_caps_the_final_purchase(self):
        product = make_product(
            "BNPC Large Purchase",
            price="3000.00",
            tax="exempt",
        )
        product.product.is_bnpc_5_eligible = True
        product.product.save()
        stock_in(product, self.wh, 10)

        sale, _ = self.sell(
            lines=[{"variant": product, "quantity": D("3")}],
            customer=self.customer,
            pay="10000",
        )

        # Gross = ₱9,000; 5% would be ₱450.
        # Weekly maximum is ₱125.
        self.assertEqual(sale.bnpc_discount_total, D("125.00"))

        usage = BNPCWeeklyUsage.objects.get(customer=self.customer)
        self.assertEqual(usage.discount_used, D("125.00"))
        self.assertEqual(usage.qualified_purchase_total, D("2500.00"))

    def test_bnpc_is_not_applied_after_weekly_limit_is_consumed(self):
        product = make_product(
            "BNPC Item",
            price="3000.00",
            tax="exempt",
        )
        product.product.is_bnpc_5_eligible = True
        product.product.save()
        stock_in(product, self.wh, 10)

        first_sale, _ = self.sell(
            lines=[{"variant": product, "quantity": D("1")}],
            customer=self.customer,
            pay="4000",
        )

        self.assertEqual(first_sale.bnpc_discount_total, D("125.00"))

        second_sale, _ = self.sell(
            lines=[{"variant": product, "quantity": D("1")}],
            customer=self.customer,
            pay="4000",
        )

        self.assertEqual(second_sale.bnpc_discount_total, D("0.00"))

        usage = BNPCWeeklyUsage.objects.get(customer=self.customer)
        self.assertEqual(usage.discount_used, D("125.00"))

    def test_bnpc_weekly_allowance_resets_for_new_week(self):
        from datetime import timedelta

        from apps.sales.bnpc import get_week_start

        product = make_product(
            "BNPC Weekly Item",
            price="3000.00",
            tax="exempt",
        )
        product.product.is_bnpc_5_eligible = True
        product.product.save()
        stock_in(product, self.wh, 10)

        # Consume this week's allowance.
        first_sale, _ = self.sell(
            lines=[{"variant": product, "quantity": D("1")}],
            customer=self.customer,
            pay="4000",
        )

        self.assertEqual(first_sale.bnpc_discount_total, D("125.00"))

        # Move the test date to the following Monday.
        next_week = get_week_start() + timedelta(days=7)

        from unittest.mock import patch

        with patch("apps.sales.bnpc.timezone.localdate", return_value=next_week):
            second_sale, _ = self.sell(
                lines=[{"variant": product, "quantity": D("1")}],
                customer=self.customer,
                pay="4000",
            )

        self.assertEqual(second_sale.bnpc_discount_total, D("125.00"))

        usages = BNPCWeeklyUsage.objects.filter(customer=self.customer)
        self.assertEqual(usages.count(), 2)

    def test_bnpc_allowance_is_shared_across_stores(self):
        from apps.core.factories import make_store

        product = make_product(
            "BNPC Shared Store Item",
            price="3000.00",
            tax="exempt",
        )
        product.product.is_bnpc_5_eligible = True
        product.product.save()
        stock_in(product, self.wh, 10)

        # Consume the weekly allowance at the first store.
        first_sale, _ = self.sell(
            lines=[{"variant": product, "quantity": D("1")}],
            customer=self.customer,
            pay="4000",
        )

        self.assertEqual(first_sale.bnpc_discount_total, D("125.00"))

        # Create another store and warehouse.
        second_store, second_warehouse = make_store(
            code="BRANCH2",
            name="Second Branch",
            is_default=False,
        )
        
        stock_in(product, second_warehouse, 10)

        second_sale, _ = services.checkout(
            user=self.cashier,
            store=second_store,
            warehouse=second_warehouse,
            lines=[{"variant": product, "quantity": D("1")}],
            payments=[{"method": "cash", "amount": "4000"}],
            idempotency_key=uuid.uuid4(),
            customer=self.customer,
        )

        # The allowance was already consumed at the first store.
        self.assertEqual(second_sale.bnpc_discount_total, D("0.00"))

        usage = BNPCWeeklyUsage.objects.get(customer=self.customer)
        self.assertEqual(usage.discount_used, D("125.00"))


class PaymentTests(SalesBase):
    def test_split_payment_with_cash_change(self):
        sale, _ = self.sell(payments=[{"method": "gcash", "amount": "100", "reference": "GC123"}, {"method": "cash", "amount": "150"}])
        rows = {p.method: p for p in sale.payments.all()}
        self.assertEqual(rows["cash"].amount, D("124.00"))
        self.assertEqual(rows["cash"].tendered, D("150.00"))
        self.assertEqual(rows["gcash"].reference, "GC123")
        self.assertEqual(sale.change_given, D("26.00"))
        self.assertEqual(sum(p.amount for p in sale.payments.all()), sale.total)

    def test_non_cash_payment_must_match_exactly(self):
        sale, _ = self.sell(payments=[{"method": "credit_card", "amount": "224"}])
        self.assertEqual(sale.change_given, 0)
        for payments in ([{"method": "cash", "amount": "200"}], [{"method": "gcash", "amount": "300"}],
                         [{"method": "gcash", "amount": "224"}, {"method": "cash", "amount": "10"}],
                         [{"method": "bitcoin", "amount": "224"}], [{"method": "cash", "amount": "abc"}], []):
            with self.assertRaises(SaleError):
                self.sell(payments=payments)

    def test_every_payment_method_is_supported(self):
        for method in ("cash", "debit_card", "credit_card", "bank_transfer", "gcash", "maya"):
            sale, _ = self.sell(lines=[{"variant": self.item, "quantity": D("1")}], payments=[{"method": method, "amount": "112"}])
            self.assertEqual(sale.payments.get().method, method)


class StockEffectTests(SalesBase):
    def test_sale_deducts_stock_once_and_writes_the_ledger(self):
        sale, _ = self.sell()
        self.assertEqual(on_hand(self.item), D("8"))
        move = StockMovement.objects.get(movement_type="pos_sale")
        self.assertEqual((move.quantity, move.reference_label), (D("-2"), sale.number))

    def test_insufficient_stock_blocks_the_sale(self):
        with self.assertRaises(InsufficientStock):
            self.sell(lines=[{"variant": self.item, "quantity": D("11")}])
        self.assertEqual((Sale.objects.count(), on_hand(self.item)), (0, D("10")))

    def test_failed_sale_rolls_everything_back(self):
        scarce = make_product("Scarce", price="50.00")
        stock_in(scarce, self.wh, 1)
        with self.assertRaises(InsufficientStock):
            self.sell(lines=[{"variant": self.item, "quantity": D("3")}, {"variant": scarce, "quantity": D("2")}])
        self.assertEqual((Sale.objects.count(), on_hand(self.item), StockMovement.objects.filter(movement_type="pos_sale").count()), (0, D("10"), 0))

    def test_duplicate_submission_is_charged_once(self):
        key = uuid.uuid4()
        first, created1 = self.sell(key=key)
        second, created2 = self.sell(key=key)
        self.assertEqual((created1, created2, first.pk), (True, False, second.pk))
        self.assertEqual((Sale.objects.count(), on_hand(self.item)), (1, D("8")))

    def test_fifo_for_equal_expiry_with_repeated_deliveries(self):
        item = make_product("Sardines", expiry=True, tax="exempt")
        date = timezone.localdate() + dt.timedelta(days=90)
        for lot, qty in [("A", 2), ("B", 3), ("A", 4)]:
            stock_in(item, self.wh, qty, batch_number=lot, expiry=date)
        sale, _ = self.sell(lines=[{"variant": item, "quantity": D("4")}])
        self.assertEqual([(a.batch.batch_number, a.base_quantity) for a in sale.items.get().allocations.all()],
                         [("A", 2), ("B", 2)])
        sale, _ = self.sell(lines=[{"variant": item, "quantity": D("2")}])
        self.assertEqual([(a.batch.batch_number, a.base_quantity) for a in sale.items.get().allocations.all()],
                         [("B", 1), ("A", 1)])

    def test_quarantine_protects_sale_and_hold_even_with_negative_stock(self):
        milk = make_product("Milk", price="10.00", expiry=True, tax="exempt")
        for name, days in (("A", 1), ("B", 4)):
            stock_in(milk, self.wh, 5, batch_number=name, expiry=timezone.localdate() + dt.timedelta(days=days))
        level = StockLevel.objects.get(variant=milk, batch__batch_number="A")
        level.quarantined = 4
        level.save()
        self.store.allow_negative_stock = True
        self.store.save()
        lines = [{"variant": milk, "quantity": D("7")}]
        with self.assertRaises(InsufficientStock):
            self.sell(lines=lines)
        with self.assertRaises(InsufficientStock):
            services.hold_sale(user=self.cashier, store=self.store, warehouse=self.wh, label="Check", lines=lines)
        sale, _ = self.sell(lines=[{"variant": milk, "quantity": D("6")}])
        used = {a.batch.batch_number: a.base_quantity for a in sale.items.get().allocations.all()}
        self.assertEqual(used, {"A": D("1"), "B": D("5")})
        level.refresh_from_db()
        self.assertEqual((level.quantity, level.quarantined), (4, 4))

    def test_batches_are_sold_earliest_expiry_first_and_expired_ones_never(self):
        milk = make_product("Milk", price="100.00", expiry=True, tax="exempt")
        stock_in(milk, self.wh, 5, batch_number="OLD", expiry=timezone.localdate() - dt.timedelta(days=1))
        stock_in(milk, self.wh, 5, batch_number="LATE", expiry=timezone.localdate() + dt.timedelta(days=20))
        stock_in(milk, self.wh, 5, batch_number="SOON", expiry=timezone.localdate() + dt.timedelta(days=2))
        sale, _ = self.sell(lines=[{"variant": milk, "quantity": D("7")}])
        used = {a.batch.batch_number: a.base_quantity for a in sale.items.get().allocations.all()}
        self.assertEqual(used, {"SOON": D("5"), "LATE": D("2")})
        with self.assertRaises(InsufficientStock):
            self.sell(lines=[{"variant": milk, "quantity": D("4")}])  # only 3 sellable left; 5 expired do not count

    def test_negative_stock_allowed_only_when_the_store_says_so(self):
        self.store.allow_negative_stock = True
        self.store.save()

        self.sell(
            lines=[{"variant": self.item, "quantity": D("12")}],
            pay="2000",
        )

        self.assertEqual(on_hand(self.item), D("-2"))

    def test_loyalty_points(self):
        cust = Customer.objects.create(name="Ana")
        sale, _ = self.sell(customer=cust)
        cust.refresh_from_db()
        self.assertEqual((sale.loyalty_points_earned, cust.loyalty_points), (2, 2))


class HoldTests(SalesBase):
    def hold(self, qty="6"):
        return services.hold_sale(user=self.cashier, store=self.store, warehouse=self.wh, label="Table 3",
                                  lines=[{"variant": self.item, "quantity": D(qty)}])

    def test_fulfillment_changed_while_cart_was_open(self):
        product = self.item.product
        type(product).objects.filter(pk=product.pk).update(made_to_order=True)
        with self.assertRaisesMessage(services.SaleError, "fulfillment changed"):
            self.hold()
        with self.assertRaisesMessage(services.SaleError, "fulfillment changed"):
            self.sell()

    def test_held_items_are_reserved(self):
        hold = self.hold()
        self.assertEqual(stock.available_for_sale(self.item, self.wh), D("4"))
        self.assertEqual(on_hand(self.item), D("10"))  # nothing deducted yet
        with self.assertRaises(InsufficientStock):
            self.sell(lines=[{"variant": self.item, "quantity": D("5")}])
        self.sell(lines=[{"variant": self.item, "quantity": D("4")}])
        self.assertEqual(SuspendedSale.objects.get(), hold)

    def test_resuming_completes_the_held_sale_and_releases_the_reservation(self):
        hold = self.hold()
        self.sell(lines=[{"variant": self.item, "quantity": D("4")}])
        sale, _ = self.sell(lines=[{"variant": self.item, "quantity": D("6")}], hold_id=hold.pk)
        self.assertEqual(on_hand(self.item), 0)
        self.assertFalse(SuspendedSale.objects.exists())
        self.assertEqual(sale.items.get().quantity, D("6"))

    def test_discarding_releases_stock(self):
        hold = self.hold()
        services.discard_hold(hold)
        self.assertEqual(stock.available_for_sale(self.item, self.wh), D("10"))

    def test_updating_a_hold_replaces_its_reservation(self):
        hold = self.hold("6")
        services.hold_sale(user=self.cashier, store=self.store, warehouse=self.wh, hold=hold,
                           lines=[{"variant": self.item, "quantity": D("2")}])
        self.assertEqual(stock.available_for_sale(self.item, self.wh), D("8"))

    def test_cannot_hold_more_than_is_available(self):
        with self.assertRaises(InsufficientStock):
            self.hold("11")
        self.assertFalse(SuspendedSale.objects.exists())


class ReturnTests(SalesBase):
    def make_return(self, sale, qty, condition="resellable", restock=True, method="cash", reason="Changed mind"):
        item = sale.items.first()
        return services.process_return(sale=sale, user=self.manager, reason=reason, refund_method=method,
                                       items=[{"sale_item_id": item.pk, "quantity": D(qty), "condition": condition, "restock": restock}])

    def test_partial_then_full_return(self):
        sale, _ = self.sell(lines=[{"variant": self.item, "quantity": D("3")}])
        r1 = self.make_return(sale, "1")
        sale.refresh_from_db()
        self.assertEqual((r1.refund_amount, r1.refund_net, r1.refund_tax, sale.status), (D("112.00"), D("100.00"), D("12.00"), "partially_returned"))
        self.assertEqual(on_hand(self.item), D("8"))
        r2 = self.make_return(sale, "2")
        sale.refresh_from_db()
        self.assertEqual((r2.refund_amount, sale.status, on_hand(self.item)), (D("224.00"), "returned", D("10")))
        self.assertEqual(sum(r.refund_amount for r in sale.returns.all()), sale.total)

    def test_cannot_return_more_than_was_sold_counting_earlier_returns(self):
        sale, _ = self.sell(lines=[{"variant": self.item, "quantity": D("3")}])
        self.make_return(sale, "2")
        with self.assertRaisesMessage(SaleError, "only 1"):
            self.make_return(sale, "2")
        self.make_return(sale, "1")
        with self.assertRaises(SaleError):
            self.make_return(sale, "1")
        self.assertEqual(SaleReturn.objects.count(), 2)  # the failed attempts left nothing behind

    def test_damaged_goods_are_refunded_but_not_restocked(self):
        sale, _ = self.sell()
        ret = self.make_return(sale, "1", condition="damaged")
        self.assertEqual(ret.refund_amount, D("112.00"))
        self.assertEqual(on_hand(self.item), D("8"))
        self.assertFalse(StockMovement.objects.filter(movement_type="customer_return").exists())
        self.make_return(sale, "1", restock=False)
        self.assertEqual(on_hand(self.item), D("8"))

    def test_refund_rounding_never_leaks_cents(self):
        cheap = make_product("Candy", price="10.00", tax="exempt")
        stock_in(cheap, self.wh, 10)
        sale, _ = self.sell(lines=[{"variant": cheap, "quantity": D("3")}], discount_type="amount", discount_value=1)
        self.assertEqual(sale.total, D("29.00"))
        refunds = [self.make_return(sale, "1").refund_amount for _ in range(3)]
        self.assertEqual(sum(refunds), D("29.00"))

    def test_returns_go_back_to_the_batches_they_came_from(self):
        milk = make_product("Milk", price="100.00", expiry=True, tax="exempt")
        stock_in(milk, self.wh, 5, batch_number="SOON", expiry=timezone.localdate() + dt.timedelta(days=3))
        stock_in(milk, self.wh, 5, batch_number="LATE", expiry=timezone.localdate() + dt.timedelta(days=30))
        sale, _ = self.sell(lines=[{"variant": milk, "quantity": D("7")}])
        self.make_return(sale, "6")
        levels = {l.batch.batch_number: l.quantity for l in StockLevel.objects.filter(variant=milk)}
        self.assertEqual(levels, {"SOON": D("5"), "LATE": D("4")})

    def test_loyalty_points_are_taken_back(self):
        cust = Customer.objects.create(name="Ana")
        sale, _ = self.sell(customer=cust)
        self.make_return(sale, "2")
        cust.refresh_from_db()
        self.assertEqual(cust.loyalty_points, 0)

    def test_return_needs_a_reason_and_a_quantity(self):
        sale, _ = self.sell()
        with self.assertRaises(SaleError):
            self.make_return(sale, "1", reason="  ")
        with self.assertRaises(SaleError):
            self.make_return(sale, "0")


# These requests use role-based access and a session terminal. The workspace
# protocol (branch revision and lease headers) is exercised by StorePosTests.
@override_settings(ERP_STORE_POS_ENABLED=False, ERP_BUSINESS_WORKSPACE_ENABLED=False,
                   ERP_STORE_SALES_READ_ENABLED=False, OTP_LOGIN_INTEGRATION_ENABLED=False)
class PosViewTests(SalesBase):
    def post_json(self, name, payload):
        if name in {"sales:api_checkout", "sales:api_hold"}:
            session = self.client.session
            if not session.get("pos_terminal_id"):
                terminal, _ = POSTerminal.objects.get_or_create(
                    store=self.store,
                    code="TEST-POS",
                    defaults={"name": "Test POS"},
                )
                acquired = self.client.post(
                    reverse("sales:api_terminal_acquire"),
                    data=json.dumps({"terminal_id": terminal.pk}),
                    content_type="application/json",
                )
                self.assertEqual(acquired.status_code, 200, "Test terminal acquisition failed")
        return self.client.post(reverse(name), data=json.dumps(payload), content_type="application/json")

    def cart_payload(self, qty="2", **extra):
        payload = {"key": str(uuid.uuid4()), "items": [{"variant_id": self.item.pk, "quantity": qty}],
                   "payments": [{"method": "cash", "amount": "500"}]}
        payload.update(extra)
        return payload

    def test_pos_page_and_barcode_lookup(self):
        ProductBarcode.objects.create(variant=self.item, code="480123", is_primary=True)
        self.client.force_login(self.cashier)
        response = self.client.get(reverse("sales:pos"))
        self.assertContains(response, "Select POS Terminal")
        self.assertContains(response, "Start POS")
        self.assertContains(response, 'id="posWorkspace"')
        self.assertContains(response, "Scan a barcode")
        self.assertContains(response, 'enterkeyhint="go"')
        self.assertContains(response, 'id="scanBtn"')
        self.assertContains(response, ">Add</button>")
        self.assertContains(response, 'id="searchField"')
        for field in ("All fields", "SKU", "Product name", "Barcode", "Brand", "Category"):
            self.assertContains(response, field)
        data = self.client.get(reverse("sales:api_lookup"), {"code": "480123"}).json()
        self.assertEqual((data["name"], data["price"], data["available"]), ("Shampoo", "112.00", "10"))
        self.assertEqual(self.client.get(reverse("sales:api_lookup"), {"code": "nope"}).status_code, 404)
        found = self.client.get(reverse("sales:api_search"), {"q": "Shamp"}).json()["results"]
        self.assertEqual(found[0]["sku"], self.item.sku)

    def test_pos_search_supports_all_and_targeted_fields(self):
        brand = Brand.objects.create(name="Acme Search Brand")
        self.item.product.brand = brand
        self.item.product.category.name = "Search Category"
        self.item.product.category.save(update_fields=["name"])
        self.item.product.save(update_fields=["brand", "updated_at"])
        ProductBarcode.objects.create(variant=self.item, code="480123", is_primary=True)
        self.client.force_login(self.cashier)
        url = reverse("sales:api_search")

        cases = [
            ("Acme", "brand"),
            ("Search", "category"),
            ("48012", "barcode"),
            (self.item.sku[:5], "sku"),
            ("Shamp", "name"),
            ("Acme", "all"),
        ]
        for query, field in cases:
            with self.subTest(query=query, field=field):
                response = self.client.get(url, {"q": query, "field": field})
                self.assertEqual(response.status_code, 200)
                results = response.json()["results"]
                self.assertEqual([item["id"] for item in results], [self.item.pk])

        self.assertEqual(
            self.client.get(url, {"q": "Acme", "field": "name"}).json()["results"],
            [],
        )
        result = self.client.get(url, {"q": "Shamp"}).json()["results"][0]
        self.assertEqual(
            (result["barcode"], result["brand"], result["category"]),
            ("480123", "Acme Search Brand", "Search Category"),
        )

    def test_checkout_requires_an_acquired_terminal(self):
        self.client.force_login(self.cashier)
        response = self.client.post(
            reverse("sales:api_checkout"),
            data=json.dumps(self.cart_payload()),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 423)
        self.assertEqual(Sale.objects.count(), 0)

    def test_second_browser_for_same_account_cannot_checkout_using_first_browsers_terminal(self):
        self.client.force_login(self.cashier)
        terminal = POSTerminal.objects.create(
            store=self.store,
            code="SHARED-POS",
            name="Shared Counter",
        )
        acquired = self.client.post(
            reverse("sales:api_terminal_acquire"),
            data=json.dumps({"terminal_id": terminal.pk}),
            content_type="application/json",
        )
        self.assertEqual(acquired.status_code, 200)

        second_client = Client()
        second_client.force_login(self.cashier)
        response = second_client.post(
            reverse("sales:api_checkout"),
            data=json.dumps(self.cart_payload()),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 423)
        self.assertEqual(Sale.objects.count(), 0)

    def test_checkout_api_is_idempotent_and_server_priced(self):
        self.client.force_login(self.cashier)
        payload = self.cart_payload(price="1", total="1")  # client-supplied totals are ignored
        for duplicate in (False, True):
            response = self.post_json("sales:api_checkout", payload)
            self.assertEqual(response.status_code, 200, "Checkout failed")
            self.assertEqual(response.headers["Content-Type"].split(";")[0], "application/json")
            result = response.json()
            self.assertTrue(result["ok"])
            self.assertEqual(result["duplicate"], duplicate)
            self.assertIn("print=1", result["receipt_url"])
        sale = Sale.objects.get()
        self.assertEqual(sale.total, D("224.00"))
        self.assertIsNotNone(sale.terminal_id)
        self.assertEqual(sale.terminal_id, self.client.session["pos_terminal_id"])
        self.assertEqual(on_hand(self.item), D("8"))

    def test_checkout_api_errors_are_clean(self):
        self.client.force_login(self.cashier)
        resp = self.post_json("sales:api_checkout", self.cart_payload(qty="50"))
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Not enough stock", resp.json()["error"])
        self.assertEqual(self.post_json("sales:api_checkout", {"key": "bad"}).status_code, 400)
        self.assertEqual(self.client.post(reverse("sales:api_checkout"), data="not json", content_type="application/json").status_code, 400)
        self.assertEqual(self.client.get(reverse("sales:api_checkout")).status_code, 405)

    def test_discount_requires_permission(self):
        self.client.force_login(self.cashier)
        self.assertEqual(self.post_json("sales:api_checkout", self.cart_payload(discount_type="percent", discount_value=10)).status_code, 200)
        self.client.force_login(self.accountant)  # cannot even use the POS
        denied = self.client.post(reverse("sales:api_checkout"), self.cart_payload(), content_type="application/json")
        self.assertEqual(denied.status_code, 403)

    def test_hold_api_and_resume(self):
        self.client.force_login(self.cashier)
        resp = self.post_json("sales:api_hold", {"items": [{"variant_id": self.item.pk, "quantity": "3"}], "label": "Mrs. Cruz"}).json()
        hold = SuspendedSale.objects.get()
        self.assertTrue(resp["ok"])
        self.assertContains(self.client.get(reverse("sales:hold_list")), "Mrs. Cruz")
        page = self.client.get(reverse("sales:pos"), {"hold": hold.pk})
        self.assertEqual(page.context["config"]["initial"]["items"][0]["quantity"], "3")
        self.client.post(reverse("sales:hold_discard", args=[hold.pk]))
        self.assertFalse(SuspendedSale.objects.exists())

    def test_pos_without_a_store_explains_itself(self):
        from apps.stores.models import Warehouse

        Warehouse.objects.all().update(is_active=False)
        self.client.force_login(self.cashier)
        self.assertContains(self.client.get(reverse("sales:pos")), "not ready")

    def test_receipt_shows_store_items_payment_and_change(self):
        sale, _ = self.sell(pay="300")
        self.client.force_login(self.cashier)
        page = self.client.get(reverse("sales:receipt", args=[sale.pk]))
        for text in (self.store.name, sale.number, "Shampoo", "TOTAL", "Change", "76.00"):
            self.assertContains(page, text)

    def test_cashiers_only_see_their_own_sales(self):
        mine, _ = self.sell(user=self.cashier)
        other = self.make_user("cashier2", "Cashier")
        theirs, _ = self.sell(user=other)
        self.client.force_login(self.cashier)
        self.assertEqual([s.pk for s in self.client.get(reverse("sales:sale_list")).context["page_obj"]], [mine.pk])
        self.assertEqual(self.client.get(reverse("sales:sale_detail", args=[theirs.pk])).status_code, 404)
        self.client.force_login(self.manager)
        self.assertEqual(len(self.client.get(reverse("sales:sale_list")).context["page_obj"]), 2)

    def test_sale_list_filters(self):
        sale, _ = self.sell(payments=[{"method": "gcash", "amount": "224"}])
        self.sell()
        self.client.force_login(self.manager)
        resp = self.client.get(reverse("sales:sale_list"), {"method": "gcash"})
        self.assertEqual([s.pk for s in resp.context["page_obj"]], [sale.pk])
        resp = self.client.get(reverse("sales:sale_list"), {"q": sale.number})
        self.assertEqual(len(resp.context["page_obj"]), 1)
        tomorrow = (timezone.localdate() + dt.timedelta(days=1)).isoformat()
        self.assertEqual(len(self.client.get(reverse("sales:sale_list"), {"from": tomorrow}).context["page_obj"]), 0)

    def test_return_views_and_permissions(self):
        sale, _ = self.sell()
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.get(reverse("sales:return_create", args=[sale.pk])).status_code, 403)
        self.client.force_login(self.manager)
        self.assertRedirects(self.client.get(reverse("sales:return_start"), {"number": sale.number}),
                             reverse("sales:return_create", args=[sale.pk]))
        item = sale.items.get()
        resp = self.client.post(reverse("sales:return_create", args=[sale.pk]), {
            f"qty_{item.pk}": "1", f"condition_{item.pk}": "resellable", f"restock_{item.pk}": "on", "reason": "Wrong size", "refund_method": "cash"})
        ret = SaleReturn.objects.get()
        self.assertRedirects(resp, reverse("sales:return_detail", args=[ret.pk]))
        resp = self.client.post(reverse("sales:return_create", args=[sale.pk]), {
            f"qty_{item.pk}": "5", f"condition_{item.pk}": "resellable", "reason": "x", "refund_method": "cash"})
        self.assertContains(resp, "only 1")
        self.assertEqual(self.client.get(reverse("sales:return_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("sales:sale_detail", args=[sale.pk])).status_code, 200)
        
    def test_preview_api_calculates_prices_without_creating_sale(self):
        self.client.force_login(self.cashier)

        payload = self.cart_payload()

        response = self.post_json("sales:api_preview", payload)

        self.assertEqual(response.status_code, 200)

        data = response.json()

        self.assertTrue(data["ok"])
        self.assertEqual(len(data["items"]), 1)

        item = data["items"][0]

        self.assertEqual(item["name"], "Shampoo")
        self.assertEqual(item["quantity"], "2.000")
        self.assertEqual(item["unit_price"], "112.00")
        self.assertEqual(item["gross"], "224.00")
        self.assertEqual(item["discount"], "0.00")
        self.assertEqual(item["line_total"], "224.00")

        self.assertEqual(data["totals"]["total"], "224.00")

        # Preview must not create a sale or deduct stock.
        self.assertEqual(Sale.objects.count(), 0)
        self.assertEqual(on_hand(self.item), D("10"))
        
    def test_preview_api_selects_promotion_without_creating_sale(self):
        from apps.promotions.models import Promotion

        promotion = Promotion.objects.create(
            name="10 Percent Preview Promotion",
            discount_type=Promotion.DiscountType.PERCENT,
            discount_value=D("10"),
            starts_on=timezone.localdate(),
            ends_on=timezone.localdate(),
            is_active=True,
        )
        promotion.products.add(self.item.product)

        self.client.force_login(self.cashier)

        response = self.post_json(
            "sales:api_preview",
            self.cart_payload(),
        )

        self.assertEqual(response.status_code, 200)

        data = response.json()
        item = data["items"][0]

        self.assertEqual(item["discount_type"], "promotion")
        self.assertEqual(item["promotion_name"], promotion.name)
        self.assertEqual(item["promotion_discount"], "22.40")
        self.assertEqual(item["discount"], "22.40")
        self.assertEqual(item["line_total"], "201.60")

        self.assertEqual(Sale.objects.count(), 0)
        self.assertEqual(on_hand(self.item), D("10"))

    def test_preview_api_calculates_bnpc_without_consuming_allowance(self):
        from apps.sales.models import BNPCWeeklyUsage

        customer = Customer.objects.create(
            name="BNPC Preview Customer",
            bnpc_id_verified=True,
            bnpc_booklet_verified=True,
        )

        self.item.product.is_bnpc_5_eligible = True
        self.item.product.save()

        self.client.force_login(self.cashier)

        response = self.post_json(
            "sales:api_preview",
            self.cart_payload(customer_id=customer.pk),
        )

        self.assertEqual(response.status_code, 200)

        data = response.json()
        item = data["items"][0]

        self.assertEqual(item["discount_type"], "bnpc")
        self.assertEqual(item["bnpc_discount"], "11.20")
        self.assertEqual(item["discount"], "11.20")
        self.assertEqual(item["line_total"], "212.80")

        # Preview must not consume the customer's BNPC allowance.
        self.assertEqual(BNPCWeeklyUsage.objects.count(), 0)
        self.assertEqual(Sale.objects.count(), 0)
        self.assertEqual(on_hand(self.item), D("10"))




class PaymentProofUploadTests(SalesBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.cashier)

        terminal = POSTerminal.objects.create(
            store=self.store,
            code="PROOF-POS",
            name="Payment Proof Test POS",
        )
        self.client.post(
            reverse("sales:api_terminal_acquire"),
            data=json.dumps({"terminal_id": terminal.pk}),
            content_type="application/json",
        )

        # Use the test store and warehouse for the POS endpoint.
        self.location_patcher = patch(
            "apps.sales.views.pos_location",
            return_value=(self.store, self.wh),
        )
        self.location_patcher.start()
        self.addCleanup(self.location_patcher.stop)

        self.url = reverse("sales:api_payment_proof_upload")
        self.checkout_key = uuid.uuid4()
        self.payment_key = uuid.uuid4()

    def make_image(self, name="proof.png", image_format="PNG"):
        buffer = BytesIO()
        Image.new("RGB", (10, 10), color="red").save(
            buffer,
            format=image_format,
        )
        return SimpleUploadedFile(
            name,
            buffer.getvalue(),
            content_type=f"image/{image_format.lower()}",
        )

    def upload_data(self, **overrides):
        data = {
            "checkout_key": str(self.checkout_key),
            "payment_key": str(self.payment_key),
            "method": Payment.Method.GCASH,
            "amount": "224.00",
            "reference": "GC123456",
            "image": self.make_image(),
        }
        data.update(overrides)
        return data

    def test_valid_gcash_proof_upload_creates_pending_record(self):
        response = self.client.post(
            self.url,
            self.upload_data(),
        )

        self.assertEqual(response.status_code, 201)

        proof = PaymentProof.objects.get(
            checkout_key=self.checkout_key,
            payment_key=self.payment_key,
        )

        self.assertEqual(proof.store, self.store)
        self.assertEqual(proof.uploaded_by, self.cashier)
        self.assertEqual(proof.method, Payment.Method.GCASH)
        self.assertEqual(proof.amount, D("224.00"))
        self.assertEqual(proof.reference, "GC123456")
        self.assertEqual(proof.status, PaymentProof.Status.PENDING)
        self.assertTrue(proof.image.storage.exists(proof.image.name))

    def test_all_supported_digital_payment_methods_are_accepted(self):
        for method in (
            Payment.Method.GCASH,
            Payment.Method.MAYA,
            Payment.Method.BANK,
        ):
            with self.subTest(method=method):
                response = self.client.post(
                    self.url,
                    self.upload_data(
                        method=method,
                        checkout_key=str(uuid.uuid4()),
                        payment_key=str(uuid.uuid4()),
                    ),
                )
                self.assertEqual(response.status_code, 201)

    def test_cash_payment_method_is_rejected(self):
        response = self.client.post(
            self.url,
            self.upload_data(method=Payment.Method.CASH),
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(PaymentProof.objects.exists())

    def test_invalid_image_is_rejected(self):
        invalid_file = SimpleUploadedFile(
            "fake.png",
            b"this is not an actual image",
            content_type="image/png",
        )

        response = self.client.post(
            self.url,
            self.upload_data(image=invalid_file),
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(PaymentProof.objects.exists())

    def test_missing_or_invalid_checkout_uuid_is_rejected(self):
        response = self.client.post(
            self.url,
            self.upload_data(checkout_key="invalid-uuid"),
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(PaymentProof.objects.exists())

    def test_zero_or_negative_amount_is_rejected(self):
        for amount in ("0", "-10"):
            with self.subTest(amount=amount):
                response = self.client.post(
                    self.url,
                    self.upload_data(
                        amount=amount,
                        checkout_key=str(uuid.uuid4()),
                        payment_key=str(uuid.uuid4()),
                    ),
                )

                self.assertEqual(response.status_code, 400)

        self.assertFalse(PaymentProof.objects.exists())

    def test_oversized_image_is_rejected(self):
        oversized_file = SimpleUploadedFile(
            "large.png",
            b"x" * (5 * 1024 * 1024 + 1),
            content_type="image/png",
        )

        response = self.client.post(
            self.url,
            self.upload_data(image=oversized_file),
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(PaymentProof.objects.exists())

    def test_existing_pending_proof_can_be_replaced_by_same_cashier(self):
        first_response = self.client.post(
            self.url,
            self.upload_data(),
        )
        self.assertEqual(first_response.status_code, 201)

        proof = PaymentProof.objects.get()
        old_image_name = proof.image.name

        second_response = self.client.post(
            self.url,
            self.upload_data(
                image=self.make_image("replacement.png"),
                reference="UPDATED-REF",
            ),
        )

        self.assertEqual(second_response.status_code, 201)

        proof.refresh_from_db()

        self.assertEqual(PaymentProof.objects.count(), 1)
        self.assertEqual(proof.reference, "UPDATED-REF")
        self.assertNotEqual(proof.image.name, old_image_name)
        self.assertFalse(proof.image.storage.exists(old_image_name))
        self.assertTrue(proof.image.storage.exists(proof.image.name))


    
    def post_checkout(self, payments):
        payload = {
            "key": str(self.checkout_key),
            "items": [
                {"variant_id": self.item.pk, "quantity": "2"}
            ],
            "payments": payments,
        }
        return self.client.post(
            reverse("sales:api_checkout"),
            data=json.dumps(payload),
            content_type="application/json",
        )

    def test_required_digital_proof_blocks_checkout_when_missing(self):
        self.store.require_digital_payment_proof = True
        self.store.save()

        payment_key = uuid.uuid4()

        response = self.post_checkout([
            {
                "method": Payment.Method.GCASH,
                "amount": "224.00",
                "payment_key": str(payment_key),
            }
        ])

        self.assertEqual(response.status_code, 400)
        self.assertEqual(Sale.objects.count(), 0)
        self.assertEqual(on_hand(self.item), D("10"))

    def test_required_proof_is_linked_to_matching_payment(self):
        self.store.require_digital_payment_proof = True
        self.store.save()

        payment_key = uuid.uuid4()

        upload_response = self.client.post(
            self.url,
            self.upload_data(
                payment_key=str(payment_key),
                method=Payment.Method.GCASH,
                amount="224.00",
                reference="GC123456",
            ),
        )
        self.assertEqual(upload_response.status_code, 201)

        response = self.post_checkout([
            {
                "method": Payment.Method.GCASH,
                "amount": "224.00",
                "reference": "GC123456",
                "payment_key": str(payment_key),
            }
        ])

        self.assertEqual(response.status_code, 200)

        sale = Sale.objects.get()
        payment = sale.payments.get()
        proof = PaymentProof.objects.get()

        self.assertEqual(proof.payment, payment)
        self.assertEqual(proof.status, PaymentProof.Status.PENDING)
        self.assertEqual(payment.method, Payment.Method.GCASH)
        self.assertEqual(payment.amount, D("224.00"))

    def test_each_split_digital_payment_requires_its_own_proof(self):
        self.store.require_digital_payment_proof = True
        self.store.save()

        gcash_key = uuid.uuid4()
        maya_key = uuid.uuid4()

        # Upload only the GCash proof.
        response = self.client.post(
            self.url,
            self.upload_data(
                payment_key=str(gcash_key),
                method=Payment.Method.GCASH,
                amount="100.00",
            ),
        )
        self.assertEqual(response.status_code, 201)

        payments = [
            {
                "method": Payment.Method.GCASH,
                "amount": "100.00",
                "reference": "GC123456",
                "payment_key": str(gcash_key),
            },
            {
                "method": Payment.Method.MAYA,
                "amount": "124.00",
                "reference": "GC123456",
                "payment_key": str(maya_key),
            },
        ]

        # Missing Maya proof must block the entire checkout.
        blocked = self.post_checkout(payments)

        self.assertEqual(blocked.status_code, 400)
        self.assertEqual(Sale.objects.count(), 0)
        self.assertEqual(on_hand(self.item), D("10"))

        # Upload the missing Maya proof.
        maya_response = self.client.post(
            self.url,
            self.upload_data(
                payment_key=str(maya_key),
                method=Payment.Method.MAYA,
                amount="124.00",
            ),
        )
        self.assertEqual(maya_response.status_code, 201)

        completed = self.post_checkout(payments)

        self.assertEqual(completed.status_code, 200)

        sale = Sale.objects.get()
        self.assertEqual(sale.payments.count(), 2)
        self.assertEqual(PaymentProof.objects.filter(payment__sale=sale).count(), 2)

    def test_optional_proof_is_linked_when_store_requirement_is_disabled(self):
        self.store.require_digital_payment_proof = False
        self.store.save()

        payment_key = uuid.uuid4()

        upload_response = self.client.post(
            self.url,
            self.upload_data(payment_key=str(payment_key)),
        )
        self.assertEqual(upload_response.status_code, 201)

        response = self.post_checkout([
            {
                "method": Payment.Method.GCASH,
                "amount": "224.00",
                "reference": "GC123456",
                "payment_key": str(payment_key),
            }
        ])

        self.assertEqual(response.status_code, 200)

        proof = PaymentProof.objects.get()
        self.assertIsNotNone(proof.payment_id)

    def test_payment_proof_mismatch_blocks_checkout(self):
        self.store.require_digital_payment_proof = True
        self.store.save()

        payment_key = uuid.uuid4()

        upload_response = self.client.post(
            self.url,
            self.upload_data(
                payment_key=str(payment_key),
                method=Payment.Method.GCASH,
                amount="224.00",
                reference="GC123456",
            ),
        )
        self.assertEqual(upload_response.status_code, 201)

        response = self.post_checkout([
            {
                "method": Payment.Method.MAYA,
                "amount": "224.00",
                "reference": "GC123456",
                "payment_key": str(payment_key),
            }
        ])

        self.assertEqual(response.status_code, 400)
        self.assertEqual(Sale.objects.count(), 0)

    def test_cash_and_card_checkout_do_not_require_proof(self):
        self.store.require_digital_payment_proof = True
        self.store.save()

        for method in (Payment.Method.CASH, Payment.Method.DEBIT, Payment.Method.CREDIT):
            with self.subTest(method=method):
                self.checkout_key = uuid.uuid4()

                response = self.post_checkout([
                    {
                        "method": method,
                        "amount": "224.00",
                    }
                ])

                self.assertEqual(response.status_code, 200)

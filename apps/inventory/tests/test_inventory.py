import datetime as dt
import threading
from decimal import Decimal

from django.db import connection, transaction
from django.test import TransactionTestCase, TestCase, skipUnlessDBFeature
from django.urls import reverse

from apps.accounts.business_access import create_business_entity
from apps.accounts.store_access import assign_user_to_store
from apps.audit_logs.models import AuditLog
from apps.core.factories import make_product, make_store, on_hand, stock_in
from apps.core.testing import RoleTestCase
from apps.inventory import services as stock
from apps.inventory.models import StockCount, StockLevel, StockMovement, StockReservation
from apps.inventory.services import InsufficientStock, StockError
from apps.stores.models import Warehouse

Type = StockMovement.Type
TODAY = dt.date.today()


class LedgerTests(TestCase):
    def setUp(self):
        self.store, self.wh = make_store()
        self.item = make_product()

    def test_every_change_writes_a_ledger_row_with_balance(self):
        stock_in(self.item, self.wh, 10)
        move = stock.post_movement(warehouse=self.wh, variant=self.item, quantity=-3, movement_type=Type.POS_SALE)
        self.assertEqual(move.balance_after, Decimal("7.000"))
        self.assertEqual(on_hand(self.item), Decimal("7"))
        self.assertEqual(StockMovement.objects.filter(variant=self.item).count(), 2)
        self.assertEqual(sum(m.quantity for m in StockMovement.objects.filter(variant=self.item)), on_hand(self.item))

    def test_negative_stock_is_blocked_by_default(self):
        stock_in(self.item, self.wh, 2)
        with self.assertRaises(InsufficientStock):
            stock.post_movement(warehouse=self.wh, variant=self.item, quantity=-5, movement_type=Type.POS_SALE)
        self.assertEqual(on_hand(self.item), Decimal("2"))
        self.assertEqual(StockMovement.objects.filter(variant=self.item).count(), 1)

    def test_store_setting_allows_negative_stock(self):
        self.store.allow_negative_stock = True
        self.store.save()
        wh = Warehouse.objects.get(pk=self.wh.pk)
        stock.post_movement(warehouse=wh, variant=self.item, quantity=-4, movement_type=Type.POS_SALE)
        self.assertEqual(on_hand(self.item), Decimal("-4"))

    def test_zero_quantity_is_rejected(self):
        with self.assertRaises(StockError):
            stock.post_movement(warehouse=self.wh, variant=self.item, quantity=0, movement_type=Type.ADJUSTMENT)

    def test_average_cost_is_weighted(self):
        stock_in(self.item, self.wh, 10)  # 10 @ 60
        stock.update_average_cost(self.item, 10, Decimal("80"))
        self.item.refresh_from_db()
        self.assertEqual(self.item.cost_price, Decimal("70.0000"))

    def test_reservations_reduce_availability(self):
        stock_in(self.item, self.wh, 10)
        StockReservation.objects.create(warehouse=self.wh, variant=self.item, quantity=4, reference_type="hold", reference_id="1")
        self.assertEqual(stock.available_for_sale(self.item, self.wh), Decimal("6"))
        self.assertEqual(stock.available_for_sale(self.item, self.wh, exclude_hold=1), Decimal("10"))


class BatchTests(TestCase):
    def setUp(self):
        self.store, self.wh = make_store()
        self.milk = make_product("Milk", expiry=True)
        stock_in(self.milk, self.wh, 5, batch_number="LATE", expiry=TODAY + dt.timedelta(days=30))
        stock_in(self.milk, self.wh, 5, batch_number="SOON", expiry=TODAY + dt.timedelta(days=3))
        stock_in(self.milk, self.wh, 5, batch_number="GONE", expiry=TODAY - dt.timedelta(days=2))

    def test_allocation_takes_earliest_expiry_first_and_skips_expired(self):
        plan = stock.allocate(self.milk, self.wh, 7)
        self.assertEqual([(b.batch_number, q) for b, q in plan], [("SOON", Decimal("5")), ("LATE", Decimal("2"))])

    def test_expired_stock_is_not_sellable(self):
        self.assertEqual(stock.sellable_on_hand(self.milk, self.wh), Decimal("10"))
        self.assertEqual(on_hand(self.milk), Decimal("15"))
        with self.assertRaises(InsufficientStock):
            stock.allocate(self.milk, self.wh, 11)
        self.assertEqual(sum(q for _, q in stock.allocate(self.milk, self.wh, 15, include_expired=True)), Decimal("15"))

    def test_undated_fifo_uses_receipts_at_this_warehouse(self):
        item = make_product("Paper", batches=True)
        stock_in(item, self.wh, 1, batch_number="A")
        stock.post_movement(warehouse=self.wh, variant=item, quantity=-1,
                            batch=item.batches.get(batch_number="A"), movement_type=Type.POS_SALE)
        stock_in(item, self.wh, 2, batch_number="B")
        stock_in(item, self.wh, 2, batch_number="A")
        self.assertEqual([(b.batch_number, q) for b, q in stock.allocate(item, self.wh, 3)],
                         [("B", 2), ("A", 1)])

    def test_tracked_products_need_an_expiry_date(self):
        with self.assertRaises(StockError):
            stock.resolve_batch(self.milk, "X", None)

    def test_same_batch_with_other_expiry_is_refused(self):
        with self.assertRaises(StockError):
            stock.get_or_create_batch(self.milk, "SOON", TODAY + dt.timedelta(days=99))


class OperationTests(TestCase):
    def setUp(self):
        self.store, self.wh = make_store()
        self.back = Warehouse.objects.create(store=self.store, name="Back", code="MAIN-B")
        self.item = make_product()
        stock_in(self.item, self.wh, 20)

    def test_adjustments_damaged_and_expired_remove_stock(self):
        stock.adjust_stock(warehouse=self.wh, variant=self.item, quantity=3, reason=Type.DAMAGED, user=None, note="dropped")
        stock.adjust_stock(warehouse=self.wh, variant=self.item, quantity=2, reason=Type.EXPIRED, user=None, note="old")
        stock.adjust_stock(warehouse=self.wh, variant=self.item, quantity=5, reason=Type.ADJUSTMENT, user=None, note="found")
        stock.adjust_stock(warehouse=self.wh, variant=self.item, quantity=-1, reason=Type.ADJUSTMENT, user=None, note="miscount")
        self.assertEqual(on_hand(self.item), Decimal("19"))
        self.assertEqual(AuditLog.objects.filter(module="inventory").count(), 4)

    def test_cannot_adjust_below_zero(self):
        with self.assertRaises(InsufficientStock):
            stock.adjust_stock(warehouse=self.wh, variant=self.item, quantity=-50, reason=Type.ADJUSTMENT, user=None)
        self.assertEqual(on_hand(self.item), Decimal("20"))

    def test_transfer_moves_stock_and_keeps_batches(self):
        milk = make_product("Milk", expiry=True)
        stock_in(milk, self.wh, 6, batch_number="B1", expiry=TODAY + dt.timedelta(days=20))
        t = stock.transfer_stock(from_warehouse=self.wh, to_warehouse=self.back, lines=[(self.item, 8), (milk, 4)], user=None)
        self.assertEqual(on_hand(self.item, self.wh), Decimal("12"))
        self.assertEqual(on_hand(self.item, self.back), Decimal("8"))
        self.assertEqual(StockLevel.objects.get(warehouse=self.back, variant=milk).batch.batch_number, "B1")
        self.assertEqual(StockMovement.objects.filter(reference_label=t.number).count(), 4)
        self.assertTrue(t.number.startswith("TRF-"))

    def test_transfer_validation(self):
        with self.assertRaises(StockError):
            stock.transfer_stock(from_warehouse=self.wh, to_warehouse=self.wh, lines=[(self.item, 1)], user=None)
        with self.assertRaises(InsufficientStock):
            stock.transfer_stock(from_warehouse=self.wh, to_warehouse=self.back, lines=[(self.item, 99)], user=None)
        self.assertEqual(on_hand(self.item, self.wh), Decimal("20"))  # nothing half-moved

    def test_stock_count_sets_stock_to_counted_figures_once(self):
        count = stock.create_count(warehouse=self.wh, user=None)
        item = count.items.get()
        self.assertEqual(item.expected_quantity, Decimal("20"))
        stock.post_movement(warehouse=self.wh, variant=self.item, quantity=-2, movement_type=Type.POS_SALE)  # stock moves during the count
        item.counted_quantity = Decimal("17")
        item.save()
        self.assertEqual(stock.apply_count(count, user=None), 1)
        self.assertEqual(on_hand(self.item), Decimal("17"))
        with self.assertRaises(StockError):
            stock.apply_count(count, user=None)


class StockViewTests(RoleTestCase):
    def setUp(self):
        self.store, self.wh = make_store()
        self.item = make_product("Soap")
        stock_in(self.item, self.wh, 10)

    def test_permissions(self):
        for user, status in ((self.manager, 200), (self.inventory, 200), (self.accountant, 200), (self.cashier, 403)):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse("inventory:overview")).status_code, status, user.username)
        for user, status in ((self.manager, 200), (self.inventory, 200), (self.accountant, 403), (self.purchasing, 403)):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse("inventory:adjust")).status_code, status, user.username)

    def authorize_manager(self):
        entity = create_business_entity(owner=self.manager, code="MOV", registered_name="Movement test business")
        self.store.business_entity = entity
        self.store.save(update_fields=["business_entity"])
        self.item.product.business_entity = entity
        self.item.product.save(update_fields=["business_entity"])
        assign_user_to_store(self.manager, self.store)
        return entity

    def test_overview_isolates_quantities_and_cost(self):
        self.authorize_manager()
        other, foreign = make_store("OTH", is_default=False)
        other.business_entity = create_business_entity(
            owner=self.owner, code="OTH", registered_name="Other business"
        )
        other.save(update_fields=["business_entity"])
        assign_user_to_store(self.manager, other)
        StockLevel.objects.create(variant=self.item, warehouse=foreign, quantity=7)
        back = Warehouse.objects.create(store=self.store, name="Back", code="BACK")
        stock_in(self.item, back, 2)
        self.client.force_login(self.manager)
        url = reverse("inventory:overview")
        for filters, expected in (({}, 12), ({"store": self.store.pk}, 12),
                                  ({"warehouse": back.pk}, 2)):
            with self.subTest(filters=filters):
                response = self.client.get(url, filters)
                row, = response.context["page_obj"]
                self.assertEqual(row.qty, expected)
                self.assertEqual(row.value, expected * self.item.cost_price)
                self.assertTrue(response.context["summary"][0][1].endswith(f"{row.value:,.2f}"))
        for filters in ({"store": other.pk}, {"warehouse": foreign.pk},
                        {"store": self.store.pk, "warehouse": foreign.pk},
                        {"store": "invalid"}, {"warehouse": "9" * 100}):
            self.assertEqual(self.client.get(url, filters).status_code, 403)
        self.client.force_login(self.inventory)
        self.assertEqual(list(self.client.get(url).context["page_obj"]), [])

    def test_overview_hides_cost_from_staff_without_permission(self):
        self.authorize_manager()
        staff_store, staff_wh = make_store("STAFF", is_default=False, business_entity=create_business_entity(
            owner=self.inventory, code="STF", registered_name="Staff test"
        ))
        assign_user_to_store(self.inventory, staff_store)
        staff_item = make_product("Staff product", business_entity=staff_store.business_entity)
        stock_in(staff_item, staff_wh, 1)
        self.client.force_login(self.inventory)
        self.assertNotContains(self.client.get(reverse("inventory:overview")), "Value (cost)")
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(reverse("inventory:overview")), "Value (cost)")

    def authorize_inventory(self):
        self.store.business_entity = create_business_entity(
            owner=self.inventory, code="INV", registered_name="Inventory business"
        )
        self.store.save(update_fields=["business_entity"])
        self.item.product.business_entity = self.store.business_entity
        self.item.product.save(update_fields=["business_entity"])
        assign_user_to_store(self.inventory, self.store)

    def test_adjust_view_changes_stock(self):
        self.authorize_inventory()
        self.client.force_login(self.inventory)
        resp = self.client.post(reverse("inventory:adjust"), {"store": self.store.pk, "warehouse": self.wh.pk, "variant": self.item.pk, "action": "damaged",
                                                              "quantity": "3", "note": "Dropped on floor"})
        self.assertRedirects(resp, reverse("inventory:movement_list"))
        self.assertEqual(on_hand(self.item), Decimal("7"))
        resp = self.client.post(reverse("inventory:adjust"), {"store": self.store.pk, "warehouse": self.wh.pk, "variant": self.item.pk, "action": "remove",
                                                              "quantity": "1.5", "note": "x"})
        self.assertEqual(resp.status_code, 200)  # pcs cannot be split
        self.assertEqual(on_hand(self.item), Decimal("7"))

    def test_movement_list_filters(self):
        self.authorize_manager()
        stock.adjust_stock(warehouse=self.wh, variant=self.item, quantity=2, reason=Type.DAMAGED, user=None, note="n")
        self.client.force_login(self.manager)
        resp = self.client.get(reverse("inventory:movement_list"), {"type": "damaged"})
        self.assertEqual([m.movement_type for m in resp.context["page_obj"]], ["damaged"])
        resp = self.client.get(reverse("inventory:movement_list"), {"q": "Soap"})
        self.assertEqual(len(resp.context["page_obj"]), 2)

    
    def test_transfer_and_count_views(self):
        self.authorize_manager()
        back = Warehouse.objects.create(
            store=self.store,
            name="Back",
            code="MAIN-B"
        )

        self.client.force_login(self.manager)

        # Transfer stock between warehouses
        resp = self.client.post(
            reverse("inventory:transfer_create"),
            {
                "from_store": self.store.pk,
                "from_warehouse": self.wh.pk,
                "to_store": self.store.pk,
                "to_warehouse": back.pk,
                "variant": [self.item.pk],
                "quantity": ["4"],
            }
        )

        self.assertEqual(resp.status_code, 302)
        self.assertEqual(on_hand(self.item, back), Decimal("4"))

        # Start a physical stock count
        resp = self.client.post(
            reverse("inventory:count_create"),
            {
                "store": self.store.pk,
                "warehouse": self.wh.pk,
            }
        )

        self.assertEqual(resp.status_code, 302)

        count = StockCount.objects.get()
        line = count.items.get()

        # Apply the physical stock count
        resp = self.client.post(
            reverse("inventory:count_detail", args=[count.pk]),
            {
                "action": "apply",
                f"counted_{line.pk}": "5",
            }
        )

        self.assertEqual(resp.status_code, 302)
        self.assertEqual(on_hand(self.item, self.wh), Decimal("5"))

        count.refresh_from_db()
        self.assertEqual(count.status, "applied")


    def test_expiry_page_lists_expiring_batches(self):
        self.authorize_manager()
        milk = make_product("Milk", expiry=True, business_entity=self.store.business_entity)
        stock_in(milk, self.wh, 3, batch_number="E1", expiry=TODAY + dt.timedelta(days=5))
        stock_in(milk, self.wh, 3, batch_number="E2", expiry=TODAY + dt.timedelta(days=200))
        self.client.force_login(self.manager)
        resp = self.client.get(reverse("inventory:expiry"))
        self.assertEqual([l.batch.batch_number for l in resp.context["page_obj"]], ["E1"])

    def test_store_scoped_staff_only_see_their_store(self):
        other_store, other_wh = make_store("OTH", is_default=False)
        stock_in(self.item, other_wh, 9)
        self.authorize_inventory()
        self.client.force_login(self.inventory)
        resp = self.client.get(reverse("inventory:movement_list"))
        self.assertEqual({m.warehouse_id for m in resp.context["page_obj"]}, {self.wh.pk})


    def test_unassigned_branch_cannot_be_read_or_changed(self):
        entity = self.authorize_manager()
        branch, wh = make_store("OTH", is_default=False, business_entity=entity)
        stock_in(self.item, wh, 5)
        count = stock.create_count(warehouse=wh, user=None)
        transfer = stock.transfer_stock(from_warehouse=self.wh, to_warehouse=wh,
                                        lines=[(self.item, 1)], user=None)
        self.client.force_login(self.manager)
        for page in ("count_list", "transfer_list"):
            self.assertEqual(list(self.client.get(reverse("inventory:" + page)).context["page_obj"]), [])
        detail = reverse("inventory:count_detail", args=[count.pk])
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.client.post(detail, {"action": "cancel"}).status_code, 404)
        count.refresh_from_db()
        self.assertEqual(count.status, StockCount.Status.OPEN)
        transfer_url = reverse("inventory:transfer_detail", args=[transfer.pk])
        self.assertEqual(self.client.get(transfer_url).status_code, 404)
        data = {"store": branch.pk, "warehouse": wh.pk}
        self.assertEqual(self.client.post(reverse("inventory:count_create"), data).status_code, 200)
        self.assertEqual(StockCount.objects.count(), 1)
        response = self.client.post(reverse("inventory:adjust"), {
            **data, "variant": self.item.pk, "action": "remove", "quantity": "1", "note": "Test",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(on_hand(self.item, wh), 6)
        assign_user_to_store(self.manager, branch)
        self.assertEqual(self.client.get(transfer_url).status_code, 200)
        self.assertEqual(self.client.get(detail).status_code, 200)

    def test_transfer_between_authorized_businesses_is_rejected(self):
        self.authorize_manager()
        other = create_business_entity(owner=self.manager, code="OTH", registered_name="Other business")
        branch, wh = make_store("OTH", is_default=False, business_entity=other)
        assign_user_to_store(self.manager, branch)
        self.client.force_login(self.manager)
        response = self.client.post(reverse("inventory:transfer_create"), {
            "from_store": self.store.pk, "from_warehouse": self.wh.pk,
            "to_store": branch.pk, "to_warehouse": wh.pk,
            "variant": [self.item.pk], "quantity": ["1"],
        })
        self.assertIn("to_store", response.context["form"].errors)
        with self.assertRaises(StockError):
            stock.transfer_stock(from_warehouse=self.wh, to_warehouse=wh,
                                 lines=[(self.item, 1)], user=self.manager)
        self.assertEqual(on_hand(self.item, self.wh), 10)


    def test_mismatched_stock_is_hidden_from_inventory_and_counts(self):
        self.authorize_manager()
        unrelated = make_product("Unassigned lot", expiry=True)
        batch = stock.get_or_create_batch(unrelated, "OUTSIDE", TODAY + dt.timedelta(days=2))
        StockLevel.objects.create(warehouse=self.wh, variant=unrelated, batch=batch, quantity=99)
        StockMovement.objects.create(warehouse=self.wh, variant=unrelated, batch=batch,
                                     quantity=99, balance_after=99, movement_type=Type.OPENING)
        self.client.force_login(self.manager)
        for name in ("overview", "movement_list", "expiry"):
            self.assertNotContains(self.client.get(reverse("inventory:" + name)), "Unassigned lot")
        export = self.client.get(reverse("inventory:expiry_export"), {"format": "csv"})
        self.assertNotContains(export, "OUTSIDE")
        count = stock.create_count(warehouse=self.wh, user=self.manager)
        self.assertEqual(list(count.items.values_list("variant_id", flat=True)), [self.item.pk])
        from apps.inventory.selectors import inventory_valuation
        self.assertEqual(inventory_valuation(warehouse_id=self.wh.pk), 10 * self.item.cost_price)

    def test_invalid_adjustment_and_transfer_do_not_echo_outside_names(self):
        self.authorize_manager()
        other = make_product("Unassigned brand")
        self.client.force_login(self.manager)
        response = self.client.post(reverse("inventory:adjust"), {
            "store": self.store.pk, "warehouse": self.wh.pk, "variant": other.pk,
            "action": "add", "quantity": "2", "note": "Correction",
        })
        self.assertNotContains(response, "Unassigned brand")
        response = self.client.post(reverse("inventory:transfer_create"), {
            "from_store": self.store.pk, "from_warehouse": self.wh.pk,
            "variant": [other.pk], "quantity": ["2"],
        })
        self.assertEqual(response.context["initial_lines"], [])
        self.assertFalse(StockLevel.objects.filter(variant=other).exists())

    def test_ledger_validates_fresh_product_and_batch_ownership(self):
        self.authorize_manager()
        other = make_product("Other")
        batch = stock.get_or_create_batch(other, "OTHER")
        with self.assertRaises(StockError):
            stock.post_movement(warehouse=self.wh, variant=self.item, quantity=1,
                                movement_type=Type.ADJUSTMENT, batch=batch)
        type(self.item.product).objects.filter(pk=self.item.product_id).update(business_entity=None)
        with self.assertRaises(StockError):
            stock.post_movement(warehouse=self.wh, variant=self.item, quantity=1, movement_type=Type.ADJUSTMENT)
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_mixed_transfer_rolls_back_and_unassigned_warehouse_is_blocked(self):
        entity = self.authorize_manager()
        _, outside = make_store("OTHER", is_default=False, business_entity=entity)
        with self.assertRaises(StockError):
            stock.create_count(warehouse=outside, user=self.manager)
        back = Warehouse.objects.create(store=self.store, name="Shelf", code="SHELF")
        with self.assertRaises(StockError):
            stock.transfer_stock(from_warehouse=self.wh, to_warehouse=back, user=self.manager,
                                 lines=[(self.item, 1), (make_product("Outside"), 1)])
        self.assertEqual(on_hand(self.item, self.wh), 10)
        self.assertEqual(on_hand(self.item, back), 0)
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_invalid_count_line_rolls_back_previous_entries(self):
        entity = self.authorize_manager()
        stock_in(make_product("Another item", business_entity=entity), self.wh, 5)
        count = stock.create_count(warehouse=self.wh, user=self.manager)
        first, second = count.items.all()
        self.client.force_login(self.manager)
        response = self.client.post(reverse("inventory:count_detail", args=[count.pk]), {
            "action": "save", f"counted_{first.pk}": "2", f"counted_{second.pk}": "-1",
        })
        self.assertEqual(response.status_code, 302)
        self.assertFalse(count.items.filter(counted_quantity__isnull=False).exists())

    def test_count_and_transfer_with_reassigned_product_are_unavailable(self):
        self.authorize_manager()
        back = Warehouse.objects.create(store=self.store, name="Shelf", code="SHELF")
        transfer = stock.transfer_stock(from_warehouse=self.wh, to_warehouse=back, user=self.manager,
                                        lines=[(self.item, 1)])
        count = stock.create_count(warehouse=self.wh, user=self.manager)
        count.items.update(counted_quantity=4)
        type(self.item.product).objects.filter(pk=self.item.product_id).update(business_entity=None)
        self.client.force_login(self.manager)
        for route, pk in (("count_detail", count.pk), ("transfer_detail", transfer.pk)):
            self.assertEqual(self.client.get(reverse("inventory:" + route, args=[pk])).status_code, 404)
        with self.assertRaises(StockError):
            stock.apply_count(count, self.manager)
        count.refresh_from_db()
        self.assertEqual(count.status, StockCount.Status.OPEN)


class ConcurrencyTests(TransactionTestCase):
    """Two cashiers selling the last units at the same time: only one may succeed (needs a real database)."""

    def test_parallel_withdrawals_cannot_oversell(self):
        if connection.vendor == "sqlite":
            self.skipTest("SQLite cannot run these writers in parallel; run against MySQL.")
        store, wh = make_store()
        item = make_product()
        stock_in(item, wh, 10)
        results = []

        def sell():
            try:
                with transaction.atomic():
                    stock.post_movement(warehouse=wh, variant=item, quantity=-8, movement_type=Type.POS_SALE)
                results.append("ok")
            except InsufficientStock:
                results.append("short")
            finally:
                connection.close()

        threads = [threading.Thread(target=sell) for _ in range(2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(results), ["ok", "short"])
        self.assertEqual(on_hand(item), Decimal("2"))

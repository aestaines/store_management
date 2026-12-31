"""Exercise checkout on independent database connections."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import connections
from django.test import TransactionTestCase, skipUnlessDBFeature

from apps.core.factories import make_product, make_store, on_hand, stock_in
from apps.inventory.models import StockMovement
from apps.inventory.services import InsufficientStock
from apps.sales.models import Payment, Sale
from apps.sales.services import _create_sale, checkout


@skipUnlessDBFeature("has_select_for_update")
class CheckoutRaceTests(TransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="race-cashier")
        self.store, self.location = make_store(allow_negative_stock=False)
        self.product = make_product()
        stock_in(self.product, self.location, 1)

    def run_orders(self, keys):
        ready = Barrier(2, timeout=15)

        def simultaneous_start(**kwargs):
            # Both initial idempotency lookups must miss before either insert.
            ready.wait()
            return _create_sale(**kwargs)

        def charge(key):
            try:
                sale, created = checkout(user=self.user, store=self.store, warehouse=self.location,
                                         idempotency_key=key, lines=[{"variant": self.product, "quantity": 1}],
                                         payments=[{"method": "cash", "amount": 200}])
                return sale.pk, created
            except InsufficientStock:
                return None, False
            finally:
                connections.close_all()

        with patch("apps.sales.services._create_sale", simultaneous_start), ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(charge, keys))
        self.assertEqual(Sale.objects.count(), 1)
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(on_hand(self.product, self.location), 0)
        self.assertEqual(StockMovement.objects.filter(movement_type=StockMovement.Type.POS_SALE).count(), 1)
        return results

    def test_same_key_returns_same_receipt(self):
        key = uuid4()
        results = self.run_orders([key, key])
        self.assertCountEqual(results, [(Sale.objects.get().pk, True), (Sale.objects.get().pk, False)])

    def test_last_unit_cannot_be_sold_twice(self):
        results = self.run_orders([uuid4(), uuid4()])
        self.assertCountEqual(results, [(Sale.objects.get().pk, True), (None, False)])

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import connections
from django.test import TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone

from apps.core.factories import make_product, make_store, stock_in
from apps.sales.models import InvoiceSeries, SaleInvoice
from apps.sales.services import checkout
from apps.stores.models import BusinessEntity, POSTerminal, POSTerminalLease, RegulatoryApproval


@skipUnlessDBFeature("has_select_for_update")
class InvoiceConcurrencyTests(TransactionTestCase):
    def test_two_terminals_share_one_business_range(self):
        user = get_user_model().objects.create_user(username="invoice-owner", email="invoice@example.com")
        business = BusinessEntity.objects.create(code="ISS", registered_name="Issuer", primary_owner=user)
        store, warehouse = make_store("ISS", business_entity=business)
        now = timezone.now()
        approval = RegulatoryApproval.objects.create(
            business_entity=business, scope="taxpayer", approval_type="sample_authorization",
            reference_number="AUTH", document_reference="private://test", status="verified",
            is_active=True, verified_at=now, verified_by=user)
        series = InvoiceSeries.objects.create(
            business_entity=business, regulatory_approval=approval, document_type="sales_invoice",
            number_start=10, number_end=11, next_number=10, status="active", activated_at=now, activated_by=user)
        orders = []
        for code in ("A", "B"):
            terminal = POSTerminal.objects.create(store=store, name=code, code=code)
            lease = POSTerminalLease.objects.create(
                terminal=terminal, user=user, token=uuid4(), session_key=code, acquired_at=now,
                last_seen_at=now, expires_at=now + timedelta(minutes=5))
            variant = make_product(business_entity=business)
            stock_in(variant, warehouse, 2)
            orders.append(dict(user=user, store=store, warehouse=warehouse, terminal=terminal,
                               terminal_session_key=code, terminal_token=lease.token, idempotency_key=uuid4(),
                               lines=[{"variant": variant, "quantity": 1}], payments=[{"method": "cash", "amount": 200}]))
        start = Barrier(2, timeout=15)

        def charge(order):
            try:
                start.wait()
                sale, created = checkout(**order)
                return sale.invoice.sequence, created
            finally:
                connections.close_all()

        with self.settings(ERP_INVOICE_BUSINESS_IDS={business.pk}), ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(charge, orders)), [(10, True), (11, True)])
        series.refresh_from_db()
        self.assertEqual((series.status, series.next_number), ("exhausted", 12))
        self.assertEqual(SaleInvoice.objects.filter(series=series).count(), 2)

from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.core.factories import make_product, make_store, stock_in
from apps.inventory.models import StockLevel
from apps.sales.models import PackageRepack, WeighedPackage
from apps.sales.repacking import repack
from apps.sales.weighing import issue
from apps.stores.models import BusinessEntity


class RepackingTests(TestCase):
    def setUp(self):
        self.business = BusinessEntity.objects.create(code="REPACK", registered_name="Repack")
        self.store, self.warehouse = make_store("REPACK", business_entity=self.business)
        self.variant = make_product(base="kg", decimal=True, business_entity=self.business)
        self.variant.measure_mode = "weight"
        self.variant.save()
        self.user = get_user_model().objects.create_user(username="packer")
        stock_in(self.variant, self.warehouse, 10)
        self.level = StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant)

    def run_pack(self, rows, **kw):
        return repack(warehouse=self.warehouse, variant=self.variant, user=self.user,
                      key=kw.pop("key", uuid4()), rows=rows, reason="Break bulk", rate="100.00",
                      level_id=str(self.level.pk), **kw)

    def row(self, gross, count="1"):
        return {"gross": gross, "count": count, "tare": "0", "cost": "1.00"}

    def test_bulk_multiple_sizes_and_retry(self):
        key = uuid4()
        rows = [self.row("0.25", "2"), self.row("0.5"), self.row("1.0")]
        first = self.run_pack(rows, key=key)
        self.assertEqual(self.run_pack(rows, key=key).pk, first.pk)
        self.level.refresh_from_db()
        self.assertEqual(self.level.quantity, Decimal("10"))
        self.assertEqual(self.level.packed, Decimal("2"))
        outputs = WeighedPackage.objects.filter(run=key)
        self.assertEqual(outputs.count(), 4)
        self.assertEqual(len(set(outputs.values_list("code", flat=True))), 4)
        with self.assertRaises(ValueError):
            self.run_pack([self.row("1")], key=key)

    def test_source_split_and_rollback(self):
        source = issue(self.warehouse, self.variant, self.user, dict(
            self.row("1.00"), mode="shelf", level=str(self.level.pk), rate="100.00"))
        with self.assertRaises(ValueError):
            self.run_pack([self.row("0.75", "2")], source_code=source.code)
        source.refresh_from_db()
        self.level.refresh_from_db()
        self.assertEqual(source.status, "shelf")
        self.assertEqual(self.level.packed, Decimal("1"))
        self.assertEqual(WeighedPackage.objects.count(), 1)
        self.assertEqual(PackageRepack.objects.count(), 0)
        self.run_pack([self.row("0.25", "2"), self.row("0.4")], source_code=source.code)
        source.refresh_from_db()
        self.level.refresh_from_db()
        self.assertEqual(source.status, "unpacked")
        self.assertEqual(self.level.quantity, Decimal("10"))
        self.assertEqual(self.level.packed, Decimal("0.9"))
        self.assertEqual(WeighedPackage.objects.count(), 4)
        with self.assertRaises(ValueError):
            self.run_pack([self.row("0.1")], source_code=source.code)

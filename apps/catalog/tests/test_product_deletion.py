from decimal import Decimal
from contextlib import ExitStack
from unittest.mock import MagicMock, patch

from apps.suppliers.models import Supplier, SupplierProduct
from apps.core.factories import make_product, make_store

from apps.audit_logs.models import AuditLog
from django.test import TestCase

from apps.catalog.models import Product
from apps.catalog.product_deletion import (
    check_product_deletion,
    permanently_delete_product,
)

from apps.inventory.models import (
    Batch,
    StockCountItem,
    StockLevel,
    StockMovement,
    StockReservation,
    StockTransferItem,
)
from apps.purchases.models import PurchaseOrderItem, PurchaseReturnItem, PurchaseOrder
from apps.sales.models import SaleItem, SaleReturnItem
from django.db.models.deletion import ProtectedError

import tempfile

from django.core.files.base import ContentFile
from django.test import override_settings



class ProductDeletionEligibilityTests(TestCase):
    def setUp(self):
        self.variant = make_product("Test Product")

    def test_new_product_without_history_can_be_deleted(self):
        result = check_product_deletion(self.variant.product)

        self.assertTrue(result.can_delete)
        self.assertEqual(result.reasons, [])

    def test_purchase_order_history_prevents_deletion(self):
        self.assert_blocked_by(PurchaseOrderItem)

    def test_purchase_return_history_prevents_deletion(self):
        self.assert_blocked_by(PurchaseReturnItem)

    def test_sales_history_prevents_deletion(self):
        self.assert_blocked_by(SaleItem)

    def test_sales_return_history_prevents_deletion(self):
        self.assert_blocked_by(SaleReturnItem)

    def test_stock_movement_history_prevents_deletion(self):
        self.assert_blocked_by(StockMovement)

    def test_batch_history_prevents_deletion(self):
        self.assert_blocked_by(Batch)

    def test_stock_transfer_history_prevents_deletion(self):
        self.assert_blocked_by(StockTransferItem)

    def test_stock_count_history_prevents_deletion(self):
        self.assert_blocked_by(StockCountItem)

    def test_active_stock_reservation_prevents_deletion(self):
        self.assert_blocked_by(StockReservation)

    def test_multiple_variants_are_checked(self):
        from apps.catalog.models import ProductVariant

        second_variant = ProductVariant.objects.create(
            product=self.variant.product,
            name="Large",
            sku="TEST-LARGE",
            selling_price=Decimal("150.00"),
        )

        self.assertEqual(self.variant.product.variants.count(), 2)

        with patch(
            "apps.catalog.product_deletion.SaleItem.objects.filter"
        ) as mocked_filter:
            mocked_filter.return_value.values_list.return_value.distinct.return_value = [
                self.variant.pk
            ]

            result = check_product_deletion(self.variant.product)

        self.assertFalse(result.can_delete)

        mocked_filter.assert_called_once()

        checked_variant_ids = mocked_filter.call_args.kwargs["variant__in"]

        self.assertIn(self.variant.pk, checked_variant_ids)
        self.assertIn(second_variant.pk, checked_variant_ids)
    
    def test_zero_quantity_stock_does_not_prevent_deletion(self):
        # StockLevel with zero quantity is eligible for cleanup.
        # The actual deletion service will remove this record transactionally.
        from apps.core.factories import make_store

        store, warehouse = make_store(code="ZERO")
        StockLevel.objects.create(
            warehouse=warehouse,
            variant=self.variant,
            quantity=Decimal("0"),
        )

        result = check_product_deletion(self.variant.product)

        self.assertTrue(result.can_delete)
        self.assertEqual(result.reasons, [])

    def test_nonzero_stock_prevents_deletion(self):
        from apps.core.factories import make_store

        store, warehouse = make_store(code="STOCK")
        StockLevel.objects.create(
            warehouse=warehouse,
            variant=self.variant,
            quantity=Decimal("5"),
        )

        result = check_product_deletion(self.variant.product)

        self.assertFalse(result.can_delete)
        self.assertIn(
            "The product still has stock in one or more warehouses.",
            result.reasons,
        )

    def test_all_blocking_reasons_are_returned(self):
        blockers = [
            PurchaseOrderItem,
            PurchaseReturnItem,
            SaleItem,
            SaleReturnItem,
            StockMovement,
            Batch,
            StockTransferItem,
            StockCountItem,
            StockReservation,
        ]

        with ExitStack() as stack:
            for model in blockers:
                mocked_filter = stack.enter_context(
                    patch(
                        f"apps.catalog.product_deletion.{model.__name__}.objects.filter"
                    )
                )

                mocked_filter.return_value.values_list.return_value.distinct.return_value = [
                    self.variant.pk
                ]

            result = check_product_deletion(self.variant.product)

        self.assertFalse(result.can_delete)
        self.assertGreaterEqual(len(result.reasons), 9)
        
    def assert_blocked_by(self, model):
        with patch(
            f"apps.catalog.product_deletion.{model.__name__}.objects.filter"
        ) as mocked_filter:
            mocked_filter.return_value.values_list.return_value.distinct.return_value = [
                self.variant.pk
            ]

            result = check_product_deletion(self.variant.product)

        self.assertFalse(result.can_delete)
        self.assertTrue(result.reasons)    

        
    def test_real_batch_record_prevents_deletion(self):
        Batch.objects.create(
            variant=self.variant,
            batch_number="REAL-BATCH-001",
        )

        result = check_product_deletion(self.variant.product)

        self.assertFalse(result.can_delete)
        self.assertIn(
            "The product has inventory batch history.",
            result.reasons,
        )
    
    
    def test_real_stock_movement_prevents_deletion(self):
        from apps.core.factories import make_store

        store, warehouse = make_store(code="MOVEMENT")

        StockMovement.objects.create(
            warehouse=warehouse,
            variant=self.variant,
            movement_type=StockMovement.Type.OPENING,
            quantity=Decimal("10"),
            balance_after=Decimal("10"),
        )

        result = check_product_deletion(self.variant.product)

        self.assertFalse(result.can_delete)
        self.assertIn(
            "The product has stock movement history.",
            result.reasons,
        )
        
    
    def test_real_stock_reservation_prevents_deletion(self):
        from apps.core.factories import make_store

        store, warehouse = make_store(code="RESERVATION")

        StockReservation.objects.create(
            warehouse=warehouse,
            variant=self.variant,
            quantity=Decimal("2"),
            reference_type="sale",
            reference_id="TEST-RESERVATION",
        )

        result = check_product_deletion(self.variant.product)

        self.assertFalse(result.can_delete)
        self.assertIn(
            "The product has active stock reservations.",
            result.reasons,
        )
        
    def test_real_purchase_order_item_prevents_deletion(self):
        store, warehouse = make_store(code="PURCHASE")

        supplier = Supplier.objects.create(
            name="Test Purchase Supplier",
        )

        purchase_order = PurchaseOrder.objects.create(
            supplier=supplier,
            warehouse=warehouse,
        )

        PurchaseOrderItem.objects.create(
            purchase_order=purchase_order,
            variant=self.variant,
            unit=self.variant.product.base_unit,
            quantity=Decimal("10"),
            unit_cost=Decimal("50.00"),
        )

        result = check_product_deletion(self.variant.product)

        self.assertFalse(result.can_delete)
        self.assertIn(
            "The product has purchase order history.",
            result.reasons,
        )
        
        
    def test_real_purchase_return_item_prevents_deletion(self):
        from apps.purchases.models import PurchaseReturn
        from apps.suppliers.models import Supplier

        store, warehouse = make_store(code="PURCHRETURN")

        supplier = Supplier.objects.create(
            name="Test Return Supplier",
        )

        purchase_return = PurchaseReturn.objects.create(
            supplier=supplier,
            warehouse=warehouse,
            reason="Integration test return",
        )

        PurchaseReturnItem.objects.create(
            purchase_return=purchase_return,
            variant=self.variant,
            unit=self.variant.product.base_unit,
            quantity=Decimal("2"),
            base_quantity=Decimal("2"),
            unit_cost=Decimal("50.00"),
        )

        result = check_product_deletion(self.variant.product)

        self.assertFalse(result.can_delete)
        self.assertIn(
            "The product has purchase return history.",
            result.reasons,
        )
        
        
    def test_supplier_product_link_prevents_deletion(self):
        from apps.suppliers.models import Supplier, SupplierProduct

        supplier = Supplier.objects.create(
            name="Test Supplier Link",
        )

        SupplierProduct.objects.create(
            supplier=supplier,
            variant=self.variant,
            supplier_sku="SUP-TEST-001",
            last_cost=Decimal("50.00"),
        )

        result = check_product_deletion(self.variant.product)

        self.assertFalse(result.can_delete)
        self.assertIn(
            "The product is linked to one or more suppliers.",
            result.reasons,
        )
        
        
    def test_sales_history_on_one_variant_protects_entire_product(self):
        from apps.catalog.models import ProductVariant
        from apps.core.factories import make_store
        from apps.sales.models import Sale, SaleItem

        second_variant = ProductVariant.objects.create(
            product=self.variant.product,
            name="Large",
            sku="TEST-LARGE-002",
            selling_price=Decimal("150.00"),
        )

        store, warehouse = make_store(code="MULTISALE")

        sale = Sale.objects.create(
            store=store,
            warehouse=warehouse,
            subtotal=Decimal("150.00"),
            total=Decimal("150.00"),
        )

        SaleItem.objects.create(
            sale=sale,
            variant=second_variant,
            product_name=self.variant.product.name,
            sku=second_variant.sku,
            unit="pcs",
            quantity=Decimal("1"),
            unit_price=Decimal("150.00"),
            gross_amount=Decimal("150.00"),
            net_amount=Decimal("150.00"),
            line_total=Decimal("150.00"),
        )

        result = check_product_deletion(self.variant.product)

        self.assertFalse(result.can_delete)
        self.assertIn(
            "The product has sales history.",
            result.reasons,
        )
        
        
        
        
        
        
        
    
class ProductPermanentDeletionTests(TestCase):

    def setUp(self):
        self.variant = make_product("Deletion Test Product")
        self.product = self.variant.product

        # Isolate uploaded images from the project's actual media directory.
        self.temp_media = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_media.cleanup)

        media_settings = override_settings(
            MEDIA_ROOT=self.temp_media.name
        )
        media_settings.enable()
        self.addCleanup(media_settings.disable)

    def make_stock_level(self, quantity):
        from apps.core.factories import make_store

        store, warehouse = make_store(code="DELETE")
        return StockLevel.objects.create(
            warehouse=warehouse,
            variant=self.variant,
            quantity=Decimal(quantity),
        )
    
    def add_product_image(self):
        self.product.image.save(
            "product-test.jpg",
            ContentFile(b"test product image"),
            save=True,
        )
        return self.product.image.storage, self.product.image.name


    def add_variant_image(self):
        self.variant.image.save(
            "variant-test.jpg",
            ContentFile(b"test variant image"),
            save=True,
        )
        return self.variant.image.storage, self.variant.image.name

    def test_unused_product_can_be_permanently_deleted(self):
        product_id = self.product.pk

        result = permanently_delete_product(product_id)

        self.assertTrue(result.deleted)
        self.assertFalse(Product.objects.filter(pk=product_id).exists())

    def test_product_with_nonzero_stock_cannot_be_deleted(self):
        product_id = self.product.pk
        self.make_stock_level("5")

        result = permanently_delete_product(product_id)

        self.assertFalse(result.deleted)
        self.assertTrue(Product.objects.filter(pk=product_id).exists())

    def test_product_with_zero_stock_can_be_deleted(self):
        product_id = self.product.pk
        self.make_stock_level("0")

        result = permanently_delete_product(product_id)

        self.assertTrue(result.deleted)
        self.assertFalse(Product.objects.filter(pk=product_id).exists())

        self.assertFalse(
            StockLevel.objects.filter(variant=self.variant).exists()
        )

    def test_nonexistent_product_returns_failure(self):
        result = permanently_delete_product(999999)

        self.assertFalse(result.deleted)
        self.assertIn("Product no longer exists.", result.reasons)

    def test_successful_deletion_creates_audit_log(self):
        product_name = self.product.name
        product_id = self.product.pk

        result = permanently_delete_product(product_id)

        self.assertTrue(result.deleted)

        self.assertTrue(
            AuditLog.objects.filter(
                action=AuditLog.Action.DELETE,
                module="catalog",
                message=f"Product permanently deleted: {product_name}",
            ).exists()
        )
        
        
    def test_supplier_linked_product_cannot_be_permanently_deleted(self):
        from apps.suppliers.models import Supplier, SupplierProduct

        supplier = Supplier.objects.create(
            name="Protected Supplier",
        )

        SupplierProduct.objects.create(
            supplier=supplier,
            variant=self.variant,
            supplier_sku="SUP-PROTECTED-001",
            last_cost=Decimal("50.00"),
        )

        result = permanently_delete_product(self.product.pk)

        self.assertFalse(result.deleted)
        self.assertTrue(
            Product.objects.filter(pk=self.product.pk).exists()
        )
        self.assertTrue(
            SupplierProduct.objects.filter(variant=self.variant).exists()
        )
        
    def test_sales_history_on_one_variant_prevents_product_deletion(self):
        from apps.catalog.models import ProductVariant
        from apps.core.factories import make_store
        from apps.sales.models import Sale, SaleItem

        second_variant = ProductVariant.objects.create(
            product=self.product,
            name="Large",
            sku="DELETE-LARGE-001",
            selling_price=Decimal("150.00"),
        )

        store, warehouse = make_store(code="MULTIDEL")

        sale = Sale.objects.create(
            store=store,
            warehouse=warehouse,
            subtotal=Decimal("150.00"),
            total=Decimal("150.00"),
        )

        SaleItem.objects.create(
            sale=sale,
            variant=second_variant,
            product_name=self.product.name,
            sku=second_variant.sku,
            unit="pcs",
            quantity=Decimal("1"),
            unit_price=Decimal("150.00"),
            gross_amount=Decimal("150.00"),
            net_amount=Decimal("150.00"),
            line_total=Decimal("150.00"),
        )

        result = permanently_delete_product(self.product.pk)

        self.assertFalse(result.deleted)
        self.assertTrue(
            Product.objects.filter(pk=self.product.pk).exists()
        )
        self.assertEqual(self.product.variants.count(), 2)
        
        
    def test_blocked_deletion_does_not_create_delete_audit_log(self):
        self.make_stock_level("5")

        result = permanently_delete_product(self.product.pk)

        self.assertFalse(result.deleted)

        self.assertFalse(
            AuditLog.objects.filter(
                action=AuditLog.Action.DELETE,
                module="catalog",
                message=f"Product permanently deleted: {self.product.name}",
            ).exists()
        )
        
        
    def test_unexpected_protected_error_rolls_back_deletion_and_audit(self):
        product_id = self.product.pk
        product_name = self.product.name

        with patch(
            "apps.catalog.product_deletion.Product.delete",
            side_effect=ProtectedError(
                "Unexpected protected relationship.",
                [self.product],
            ),
        ):
            with self.assertRaises(ProtectedError):
                permanently_delete_product(product_id)

        self.assertTrue(
            Product.objects.filter(pk=product_id).exists()
        )

        self.assertFalse(
            AuditLog.objects.filter(
                action=AuditLog.Action.DELETE,
                module="catalog",
                message=f"Product permanently deleted: {product_name}",
            ).exists()
        )
        
    def test_product_image_is_deleted_after_successful_deletion(self):
        storage, image_name = self.add_product_image()

        self.assertTrue(storage.exists(image_name))

        with self.captureOnCommitCallbacks(execute=True):
            result = permanently_delete_product(self.product.pk)

        self.assertTrue(result.deleted)
        self.assertFalse(storage.exists(image_name))


    def test_variant_image_is_deleted_after_successful_deletion(self):
        storage, image_name = self.add_variant_image()

        self.assertTrue(storage.exists(image_name))

        with self.captureOnCommitCallbacks(execute=True):
            result = permanently_delete_product(self.product.pk)

        self.assertTrue(result.deleted)
        self.assertFalse(storage.exists(image_name))


    def test_images_are_preserved_when_deletion_fails(self):
        product_storage, product_image = self.add_product_image()
        variant_storage, variant_image = self.add_variant_image()

        with patch(
            "apps.catalog.product_deletion.Product.delete",
            side_effect=ProtectedError(
                "Unexpected protected relationship.",
                [self.product],
            ),
        ):
            with self.assertRaises(ProtectedError):
                permanently_delete_product(self.product.pk)

        self.assertTrue(product_storage.exists(product_image))
        self.assertTrue(variant_storage.exists(variant_image))


    def test_shared_product_image_is_not_deleted(self):
        storage, image_name = self.add_product_image()

        # Another product references the same image.
        other_variant = make_product("Other Product")
        other_product = other_variant.product
        other_product.image = image_name
        other_product.save(update_fields=["image"])

        self.assertTrue(storage.exists(image_name))

        with self.captureOnCommitCallbacks(execute=True):
            result = permanently_delete_product(self.product.pk)

        self.assertTrue(result.deleted)

        # The other product still references the image.
        self.assertTrue(
            Product.objects.filter(image=image_name).exists()
        )
        self.assertTrue(storage.exists(image_name))
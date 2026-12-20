from django.urls import reverse
from apps.catalog.forms import CategoryForm
from apps.catalog.importer import _apply_row
from apps.core.factories import make_product, make_store, stock_in
from apps.core.lifecycle import reason
from apps.core.testing import RoleTestCase
from apps.stores.forms import WarehouseForm
from apps.stores.models import Warehouse


class LifecycleTests(RoleTestCase):
    def test_category_in_use_blocks_toggle_edit_and_delete(self):
        self.client.force_login(self.manager)
        item = make_product()
        category = item.product.category
        self.assertTrue(CategoryForm(instance=category).fields["is_active"].disabled)
        page = self.client.get(reverse("catalog:category_list"))
        self.assertContains(page, "Reassign active products first.")
        for action in ("category_toggle", "category_delete"):
            self.client.post(reverse("catalog:" + action, args=[category.pk]))
            category.refresh_from_db()
            self.assertTrue(category.is_active)
        item.product.is_active = False
        item.product.save()
        self.assertFalse(reason(category))
        self.assertTrue(reason(category, deleting=True))

    def test_stock_blocks_archive_bulk_import_and_warehouse_toggle(self):
        store, _ = make_store()
        location = Warehouse.objects.create(name="Overflow", code="OF", store=store)
        item = make_product()
        stock_in(item, location, 5)
        self.client.force_login(self.manager)
        self.client.post(reverse("catalog:product_toggle", args=[item.product_id]))
        self.client.post(reverse("catalog:product_bulk_status"), {"action": "archive", "product_ids": [item.product_id]})
        errors = []
        _apply_row({"name": item.product.name, "sku": item.sku, "selling_price": "25",
                    "category": item.product.category.name, "base_unit": "pcs", "is_active": "no"}, errors)
        self.assertIn("Transfer or reconcile remaining stock first.", errors)
        item.product.refresh_from_db()
        self.assertTrue(item.product.is_active)
        self.assertTrue(WarehouseForm(instance=location).fields["is_active"].disabled)
        self.client.force_login(self.superuser)
        self.client.post(reverse("stores:warehouse_toggle", args=[location.pk]))
        location.refresh_from_db()
        self.assertTrue(location.is_active)

    def test_admin_readonly_and_delete_policy(self):
        from django.contrib import admin
        from django.test import RequestFactory
        from apps.suppliers.models import Supplier
        from apps.customers.models import Customer
        from apps.stores.models import Store, BusinessEntity, POSTerminal
        request = RequestFactory().get("/admin/")
        request.user = self.superuser
        for model in (Store, BusinessEntity, POSTerminal, Customer, Supplier, Warehouse):
            from apps.core.lifecycle import annotate_usage
            list(annotate_usage(model.objects.all(), deleting=True)[:1])
        item = make_product()
        category = item.product.category
        controller = admin.site._registry[type(category)]
        self.assertIn("is_active", controller.get_readonly_fields(request, category))
        self.assertFalse(controller.has_delete_permission(request, category))
        self.assertNotIn("delete_selected", controller.get_actions(request))

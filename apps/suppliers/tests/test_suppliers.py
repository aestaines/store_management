from django.urls import reverse

from apps.core.factories import make_product, make_store
from apps.core.testing import RoleTestCase
from apps.suppliers.models import Supplier, SupplierProduct


class SupplierTests(RoleTestCase):
    def test_purchasing_staff_manage_suppliers_but_cashiers_cannot(self):
        self.client.force_login(self.purchasing)
        resp = self.client.post(reverse("suppliers:supplier_create"), {"name": "Metro Grocers", "contact_person": "Rosa", "payment_terms": "net15", "is_active": "on"})
        supplier = Supplier.objects.get()
        self.assertRedirects(resp, reverse("suppliers:supplier_detail", args=[supplier.pk]))
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.get(reverse("suppliers:supplier_list")).status_code, 403)

    def test_supplier_names_are_unique(self):
        Supplier.objects.create(name="Metro")
        self.client.force_login(self.manager)
        resp = self.client.post(reverse("suppliers:supplier_create"), {"name": "Metro", "payment_terms": "cod", "is_active": "on"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Supplier.objects.count(), 1)

    def test_supplier_product_catalogue(self):
        make_store()
        supplier = Supplier.objects.create(name="Metro")
        item = make_product("Noodles")
        self.client.force_login(self.manager)
        data = {"variant": item.pk, "supplier_sku": "N-1", "last_cost": "8.50", "lead_time_days": "3"}
        self.assertEqual(self.client.post(reverse("suppliers:supplier_product_add", args=[supplier.pk]), data).status_code, 302)
        self.assertEqual(self.client.post(reverse("suppliers:supplier_product_add", args=[supplier.pk]), data).status_code, 200)  # duplicate
        entry = SupplierProduct.objects.get()
        page = self.client.get(reverse("suppliers:supplier_detail", args=[supplier.pk]))
        self.assertContains(page, "Noodles")
        self.client.post(reverse("suppliers:supplier_product_delete", args=[entry.pk]))
        self.assertFalse(SupplierProduct.objects.exists())

    def test_list_shows_balance_and_filters(self):
        Supplier.objects.create(name="Alpha")
        Supplier.objects.create(name="Beta", is_active=False)
        self.client.force_login(self.manager)
        resp = self.client.get(reverse("suppliers:supplier_list"), {"status": "inactive"})
        self.assertEqual([s.name for s in resp.context["page_obj"]], ["Beta"])
        resp = self.client.get(reverse("suppliers:supplier_list"), {"owing": "1"})
        self.assertEqual(len(resp.context["page_obj"]), 0)

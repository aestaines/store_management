from django.urls import reverse
from apps.core.testing import RoleTestCase
from apps.accounts.business_access import create_business_entity
from apps.accounts.store_access import assign_user_to_store
from apps.stores.models import Store, Warehouse
from apps.core.factories import make_product, stock_in


class MovementTenantScopeTests(RoleTestCase):
    def test_foreign_and_invalid_filters_denied(self):
        entity = create_business_entity(owner=self.owner, code="TA", registered_name="Tenant A")
        other = create_business_entity(owner=self.manager, code="TB", registered_name="Tenant B")
        branch = Store.objects.create(name="Authorized branch", code="TA1", business_entity=entity)
        foreign = Store.objects.create(name="Foreign branch", code="TB1", business_entity=other)
        assign_user_to_store(self.owner, branch)
        self.client.force_login(self.owner)
        url = reverse("inventory:movement_list")
        self.assertEqual(self.client.get(url, {"store": branch.pk}).status_code, 200)
        self.assertEqual(self.client.get(url, {"store": foreign.pk}).status_code, 403)
        self.assertEqual(self.client.get(url, {"store": "invalid"}).status_code, 403)
        self.assertEqual(self.client.get(url, {"warehouse": "invalid"}).status_code, 403)
        self.assertNotContains(self.client.get(url), "Foreign branch")

    def test_records_require_membership_and_assignment(self):
        entity = create_business_entity(owner=self.owner, code="RA", registered_name="Record A")
        other = create_business_entity(owner=self.manager, code="RB", registered_name="Record B")
        branch = Store.objects.create(name="Branch A", code="RA1", business_entity=entity)
        foreign = Store.objects.create(name="Branch B", code="RB1", business_entity=other)
        wh = Warehouse.objects.create(store=branch, name="Warehouse A", code="RA-W")
        foreign_wh = Warehouse.objects.create(store=foreign, name="Warehouse B", code="RB-W")
        stock_in(make_product(business_entity=entity), wh, 3)
        stock_in(make_product(business_entity=other), foreign_wh, 7)
        assign_user_to_store(self.owner, branch)
        assign_user_to_store(self.owner, foreign)
        self.client.force_login(self.owner)
        url = reverse("inventory:movement_list")
        response = self.client.get(url)
        self.assertEqual({m.warehouse_id for m in response.context["page_obj"]}, {wh.pk})
        self.assertEqual(self.client.get(url, {"warehouse": foreign_wh.pk}).status_code, 403)
        self.client.force_login(self.inventory)
        self.assertEqual(list(self.client.get(url).context["page_obj"]), [])

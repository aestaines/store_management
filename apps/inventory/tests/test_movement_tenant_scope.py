from django.urls import reverse
from apps.core.testing import RoleTestCase
from apps.accounts.business_access import create_business_entity
from apps.accounts.store_access import assign_user_to_store
from apps.stores.models import Store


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

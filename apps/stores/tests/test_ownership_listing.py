from django.urls import reverse
from apps.core.testing import RoleTestCase
from apps.stores.models import BusinessEntity


class OwnershipListingTests(RoleTestCase):
    def test_primary_owner_column_is_platform_only(self):
        BusinessEntity.objects.create(code="OWNED", registered_name="Owned business", primary_owner=self.owner)
        BusinessEntity.objects.create(code="UNOWNED", registered_name="Unowned business")
        self.client.force_login(self.superuser)
        response = self.client.get(reverse("stores:settings"))
        self.assertContains(response, "<th>Primary owner</th>", html=True)
        self.assertContains(response, "@owner")
        self.assertContains(response, "Unassigned")
        self.client.force_login(self.owner)
        response = self.client.get(reverse("stores:settings"))
        self.assertNotContains(response, "<th>Primary owner</th>", html=True)
        self.assertNotContains(response, "@owner")

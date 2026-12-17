from django.urls import reverse
from apps.core.testing import RoleTestCase
from apps.stores.models import BusinessEntity
from apps.accounts.models import BusinessEntityMembership


class AssignOwnerTests(RoleTestCase):
    def test_platform_only_assignment_and_no_overwrite(self):
        entity = BusinessEntity.objects.create(code="CLAIM", registered_name="Claim business")
        url = reverse("stores:business_entity_assign_owner", args=[entity.pk])
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(url, {"owner": self.owner.pk}).status_code, 403)
        self.client.force_login(self.superuser)
        self.assertEqual(self.client.post(url, {"owner": self.cashier.pk}).status_code, 200)
        entity.refresh_from_db()
        self.assertIsNone(entity.primary_owner_id)
        self.assertEqual(self.client.post(url, {"owner": self.owner.pk}).status_code, 302)
        entity.refresh_from_db()
        self.assertEqual(entity.primary_owner_id, self.owner.pk)
        self.assertTrue(BusinessEntityMembership.objects.filter(business_entity=entity, user=self.owner, role="owner", is_active=True).exists())
        self.assertEqual(self.client.post(url, {"owner": self.owner.pk}).status_code, 404)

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

    def test_dropdown_only_contains_active_non_superuser_store_owners(self):
        from django.contrib.auth import get_user_model
        from django.contrib.auth.models import Group
        from apps.accounts import roles

        inactive = get_user_model().objects.create_user(
            username="inactive_owner", email="inactive_owner@example.com", is_active=False
        )
        group = Group.objects.get(name=roles.OWNER)
        inactive.groups.add(group)
        self.superuser.groups.add(group)
        entity = BusinessEntity.objects.create(code="OPTIONS", registered_name="Options business")
        self.client.force_login(self.superuser)
        url = reverse("stores:business_entity_assign_owner", args=[entity.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["form"].fields["owner"].queryset.values_list("pk", flat=True)), [self.owner.pk])
        for invalid in (inactive, self.superuser, self.manager, self.cashier):
            self.assertEqual(self.client.post(url, {"owner": invalid.pk}).status_code, 200)
        entity.refresh_from_db()
        self.assertIsNone(entity.primary_owner_id)

    def test_owner_search_is_platform_only_and_eligible(self):
        entity = BusinessEntity.objects.create(code="SEARCHOWNER", registered_name="Search owner")
        url = reverse("stores:owner_user_options", args=[entity.pk])
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.superuser)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertEqual([item["id"] for item in response.json()["results"]], [self.owner.pk])
        self.assertEqual(self.client.get(url, {"q": self.cashier.username}).json()["results"], [])
        self.assertEqual(self.client.post(url).status_code, 405)
        entity.primary_owner = self.owner
        entity.save(update_fields=["primary_owner"])
        self.assertEqual(self.client.get(url).status_code, 404)

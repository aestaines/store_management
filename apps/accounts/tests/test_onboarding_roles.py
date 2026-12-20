from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from apps.accounts import roles
from apps.accounts.models import BusinessEntityMembership, User, UserStoreAssignment
from apps.stores.models import BusinessEntity, Store
from apps.stores.tests.test_stores import STORE_DATA
from .test_users import user_data


class OnboardingTests(TestCase):
    def setUp(self):
        self.root = User.objects.create_superuser("root", "root@example.test", "test")
        self.client.force_login(self.root)
        self.a = BusinessEntity.objects.create(code="AA", registered_name="North")
        self.b = BusinessEntity.objects.create(code="BB", registered_name="South")
        self.branch = Store.objects.create(business_entity=self.a, code="MAIN", name="North shop")
        self.other = Store.objects.create(business_entity=self.b, code="MAIN", name="South shop")
        self.url = reverse("accounts:user_create")

    def test_platform_role_and_branch_hierarchy(self):
        page = self.client.get(self.url)
        self.assertNotContains(page, 'value="Cashier"')
        self.assertContains(page, 'value="Business Owner"')
        options = reverse("stores:business_options")
        data = self.client.get(options, {"mode": "owner", "branches": self.a.pk}).json()
        self.assertEqual(data["results"], [[self.branch.pk, "North shop (MAIN)"]])
        for role, store in [(roles.CASHIER, self.branch), (roles.SUPER_ADMIN, self.branch),
                            (roles.BUSINESS_OWNER, self.other)]:
            response = self.client.post(self.url, user_data(role=role, business_entity=self.a.pk, store=store.pk))
            self.assertEqual(response.status_code, 200)
            self.assertFalse(User.objects.filter(username="newbie").exists())
        response = self.client.post(self.url, user_data(role=roles.BUSINESS_OWNER, business_entity=self.a.pk,
                                                        store=self.branch.pk))
        self.assertRedirects(response, reverse("accounts:user_list"))
        owner = User.objects.get(username="newbie")
        self.a.refresh_from_db()
        self.assertEqual(self.a.primary_owner, owner)
        self.assertTrue(BusinessEntityMembership.objects.filter(user=owner, business_entity=self.a,
                                                                role="owner", is_active=True).exists())
        self.assertEqual(owner.store, self.branch)
        self.assertTrue(UserStoreAssignment.objects.filter(user=owner, store=self.branch, is_active=True).exists())
        self.assertFalse(owner.has_perm("accounts.manage_settings"))
        self.client.force_login(owner)
        self.assertEqual(self.client.get(options, {"mode": "owner"}).status_code, 403)
        self.assertEqual(self.client.get(options, {"mode": "store", "q": "South"}).json()["results"], [])
        self.assertEqual(self.client.get(reverse("stores:settings")).status_code, 200)
        page = self.client.get(reverse("organization:overview", args=[self.a.pk]), {"tab": "personnel"})
        self.assertContains(page, 'name="tab" value="personnel"')
        self.assertContains(page, "Job Positions")

    def test_duplicate_codes_and_registration_guidance(self):
        for entity in (self.a, self.b):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Store.objects.create(business_entity=entity, code="MAIN", name="Duplicate")
        Store.objects.create(code="LEGACY", name="Legacy")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Store.objects.create(code="LEGACY", name="Duplicate")
        page = self.client.post(reverse("stores:store_create"), dict(STORE_DATA, code="main", business_entity=self.a.pk))
        self.assertIn("code", page.context["form"].errors)
        self.assertContains(self.client.get(reverse("stores:business_entity_create")), "Before verifying this business")

    def test_search_finds_business_beyond_first_page(self):
        for i in range(30):
            BusinessEntity.objects.create(code=f"X{i}", registered_name=f"Company {i}")
        self.assertNotContains(self.client.get(self.url), "South (BB)")
        options = reverse("stores:business_options")
        self.assertTrue(self.client.get(options, {"mode": "owner"}).json()["more"])
        self.assertEqual(self.client.get(options, {"mode": "store", "q": "BB"}).json()["results"],
                         [[self.b.pk, "South (BB)"]])

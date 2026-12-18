from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import BusinessEntityStaffMembership
from apps.stores.models import BusinessEntity


class RestrictedPersonnelTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.owner = U.objects.create_user(username="owner", email="owner@example.test")
        self.user = U.objects.create_user(username="worker", email="worker@example.test", password="Strong-example!42")
        self.entity = BusinessEntity.objects.create(code="A", registered_name="A")
        self.member = BusinessEntityStaffMembership.objects.create(
            business_entity=self.entity, user=self.user, created_by=self.owner,
            role="Cashier", employee_id="E1", restricted_login=True,
            lifecycle_status="active", is_active=True,
        )
        self.client.force_login(self.user)

    def test_account_page_allowed_and_operations_denied(self):
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 200)
        for path in ("/dashboard/", reverse("catalog:product_list"), "/sales/", "/inventory/", "/admin/",
                     reverse("accounts:personnel_list"), reverse("accounts:user_list")):
            self.assertEqual(self.client.get(path).status_code, 403, path)
        self.assertEqual(self.client.post(reverse("accounts:personnel_create")).status_code, 403)
        self.assertEqual(self.client.get(reverse("catalog:api_variant_search")).status_code, 403)
        self.assertEqual(self.client.post(reverse("sales:api_checkout")).status_code, 403)
        self.assertEqual(self.client.get("/catalog/").status_code, 404)

    def test_inactive_membership_denies_account_page(self):
        self.member.is_active = False
        self.member.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 403)

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from apps.accounts.business_access import create_business_entity
from apps.accounts.staff_onboarding import provision_staff_account


class PersonnelViewTests(TestCase):
    def test_directory_and_foreign_filter(self):
        U = get_user_model()
        a = U.objects.create_user(username="owner-a", email="a@example.com")
        b = U.objects.create_user(username="owner-b", email="b@example.com")
        x = create_business_entity(owner=a, code="A", registered_name="A")
        y = create_business_entity(owner=b, code="B", registered_name="B")
        for owner, entity, suffix in [(a, x, "a"), (b, y, "b")]:
            provision_staff_account(actor=owner, business_entity=entity,
                                    username="cashier-"+suffix, email=suffix+"@staff.example.com",
                                    role="Cashier", employee_id="EMP-001")
        self.client.force_login(a)
        url = reverse("accounts:personnel_list")
        response = self.client.get(url)
        self.assertContains(response, "cashier-a")
        self.assertNotContains(response, "cashier-b")
        self.assertEqual(self.client.get(url, {"business": y.pk}).status_code, 403)
        self.assertEqual(self.client.get(url, {"business": "invalid"}).status_code, 403)

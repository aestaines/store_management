from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from apps.accounts.business_access import create_business_entity
from apps.accounts.staff_onboarding import provision_staff_account


class PersonnelEditViewTests(TestCase):
    def test_owner_can_edit_but_outsider_cannot(self):
        U = get_user_model()
        owner = U.objects.create_user(username="owner", email="owner@example.com")
        outsider = U.objects.create_user(username="other", email="other@example.com")
        entity = create_business_entity(owner=owner, code="A", registered_name="A")
        m = provision_staff_account(actor=owner, business_entity=entity, username="staff",
                                    email="staff@example.com", role="Cashier", employee_id="E1")
        url = reverse("accounts:personnel_edit", args=[m.pk])
        self.client.force_login(outsider)
        self.assertEqual(self.client.post(url, {"employee_id": "E2"}).status_code, 404)
        self.client.force_login(owner)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertRedirects(self.client.post(url, {"employee_id": "E2"}), reverse("accounts:personnel_list"))
        m.refresh_from_db()
        self.assertEqual(m.employee_id, "E2")
        self.assertEqual(self.client.post(url, {"employee_id": "E1"}).status_code, 200)
        m.refresh_from_db()
        self.assertEqual(m.employee_id, "E2")

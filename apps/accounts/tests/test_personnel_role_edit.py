from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from apps.accounts.business_access import create_business_entity
from apps.accounts.staff_onboarding import provision_staff_account


class PersonnelRoleEditTests(TestCase):
    def test_pending_role_edit_preserves_disabled_identity(self):
        U = get_user_model()
        owner = U.objects.create_user(username="owner", email="owner@example.com")
        other = U.objects.create_user(username="other", email="other@example.com")
        entity = create_business_entity(owner=owner, code="A", registered_name="A")
        m = provision_staff_account(actor=owner, business_entity=entity, username="staff",
                                    email="staff@example.com", role="Cashier", employee_id="E1")
        url = reverse("accounts:personnel_edit", args=[m.pk])
        self.client.force_login(other)
        self.assertEqual(self.client.post(url, {"employee_id": "E1", "role": "Store Manager"}).status_code, 404)
        self.client.force_login(owner)
        self.assertEqual(self.client.post(url, {"employee_id": "E1", "role": "Store Manager"}).status_code, 302)
        m.refresh_from_db()
        m.user.refresh_from_db()
        self.assertEqual(m.role, "Store Manager")
        self.assertFalse(m.is_active)
        self.assertFalse(m.user.is_active)
        self.assertFalse(m.user.has_usable_password())
        self.assertFalse(m.user.groups.exists())
        self.assertEqual(self.client.post(url, {"employee_id": "E1", "role": "Super Administrator"}).status_code, 200)
        m.refresh_from_db()
        self.assertEqual(m.role, "Store Manager")

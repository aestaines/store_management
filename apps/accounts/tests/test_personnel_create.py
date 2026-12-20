from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from apps.accounts.business_access import create_business_entity
from apps.accounts.models import BusinessEntityStaffMembership


class PersonnelCreateTests(TestCase):
    def test_provisioning_and_foreign_business_rejection(self):
        U = get_user_model()
        a = U.objects.create_user(username="owner-a", email="a@example.com")
        b = U.objects.create_user(username="owner-b", email="b@example.com")
        x = create_business_entity(owner=a, code="A", registered_name="A")
        y = create_business_entity(owner=b, code="B", registered_name="B")
        self.client.force_login(a)
        url = reverse("accounts:personnel_create")
        self.assertContains(self.client.get(url), "Create pending account")
        self.assertContains(self.client.get(url), "New accounts have the <strong>User</strong> role.")
        self.assertNotContains(self.client.get(url), 'name="role"')
        data = dict(business_entity=y.pk, username="new-staff", email="staff@example.com", role="Cashier", employee_id="EMP-001")
        self.assertEqual(self.client.post(url, data).status_code, 200)
        self.assertFalse(U.objects.filter(username="new-staff").exists())
        data["business_entity"] = x.pk
        self.assertRedirects(self.client.post(url, data), reverse("accounts:personnel_list"))
        m = BusinessEntityStaffMembership.objects.get(user__username="new-staff")
        self.assertEqual(m.business_entity, x)
        self.assertEqual(m.role, "Personnel")
        self.assertFalse(m.user.groups.exists())
        self.assertContains(self.client.get(reverse("accounts:business_user_list")), "<td>User</td>")
        self.assertContains(self.client.get(reverse("accounts:personnel_edit", args=[m.pk])), "Role</div>User")
        self.assertFalse(m.user.is_active)
        self.assertFalse(m.is_active)
        self.client.force_login(U.objects.create_user(username="outsider", email="out@example.com"))
        self.assertEqual(self.client.get(url).status_code, 403)

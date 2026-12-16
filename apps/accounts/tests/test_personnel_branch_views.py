from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from apps.accounts.business_access import create_business_entity
from apps.accounts.staff_onboarding import provision_staff_account
from apps.accounts.models import UserStoreAssignment
from apps.stores.models import Store


class PersonnelBranchViewTests(TestCase):
    def test_pending_staff_cannot_receive_branch_access(self):
        U = get_user_model()
        owner = U.objects.create_user(username="owner", email="owner@example.com")
        other = U.objects.create_user(username="other", email="other@example.com")
        entity = create_business_entity(owner=owner, code="A", registered_name="A")
        foreign = create_business_entity(owner=other, code="B", registered_name="B")
        branch = Store.objects.create(name="Own branch", code="A1", business_entity=entity)
        foreign_branch = Store.objects.create(name="Foreign branch", code="B1", business_entity=foreign)
        m = provision_staff_account(actor=owner, business_entity=entity, username="staff",
                                    email="staff@example.com", role="Cashier", employee_id="E1")
        url = reverse("accounts:personnel_branches", args=[m.pk])
        self.client.force_login(other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(owner)
        response = self.client.get(url)
        self.assertContains(response, "Own branch")
        self.assertNotContains(response, "Foreign branch")
        self.assertEqual(self.client.post(url, {"branch": branch.pk, "action": "assign"}).status_code, 403)
        self.assertEqual(self.client.post(url, {"branch": foreign_branch.pk, "action": "assign"}).status_code, 404)
        self.assertFalse(UserStoreAssignment.objects.filter(user=m.user).exists())

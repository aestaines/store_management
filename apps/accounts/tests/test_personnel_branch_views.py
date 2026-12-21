from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from apps.accounts.business_access import create_business_entity
from apps.accounts.staff_onboarding import provision_staff_account
from apps.accounts.models import UserStoreAssignment
from apps.stores.models import Store


class PersonnelBranchViewTests(TestCase):
    def test_pending_staff_can_prepare_branches_without_operational_access(self):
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
        self.assertRedirects(self.client.post(url, {"branch": branch.pk, "action": "assign"}), url)
        self.assertEqual(self.client.post(url, {"branch": foreign_branch.pk, "action": "assign"}).status_code, 404)
        self.assertTrue(UserStoreAssignment.objects.filter(user=m.user, store=branch, is_active=True).exists())
        m.user.refresh_from_db()
        m.refresh_from_db()
        self.assertEqual(m.user.store_id, branch.pk)
        self.assertFalse(m.user.is_active)
        self.assertFalse(m.user.has_usable_password())
        self.assertFalse(m.is_active)
        self.assertEqual(m.lifecycle_status, "pending")
        from apps.accounts.tenant_access import tenant_stores
        self.assertFalse(tenant_stores(m.user).exists())


    def test_active_staff_assignment_primary_and_removal(self):
        U = get_user_model()
        owner = U.objects.create_user(username="owner", email="owner@example.com")
        entity = create_business_entity(owner=owner, code="A", registered_name="A")
        first = Store.objects.create(name="First", code="A1", business_entity=entity)
        second = Store.objects.create(name="Second", code="A2", business_entity=entity)
        m = provision_staff_account(actor=owner, business_entity=entity, username="staff",
                                    email="staff@example.com", role="Cashier", employee_id="E1")
        # Test fixture only: simulate an already activated staff identity.
        U.objects.filter(pk=m.user_id).update(is_active=True)
        type(m).objects.filter(pk=m.pk).update(is_active=True, lifecycle_status="active")
        self.client.force_login(owner)
        url = reverse("accounts:personnel_branches", args=[m.pk])
        for branch in (first, second):
            self.assertRedirects(self.client.post(url, {"branch": branch.pk, "action": "assign"}), url)
        self.assertEqual(UserStoreAssignment.objects.filter(user=m.user, is_active=True).count(), 2)
        m.user.refresh_from_db()
        self.assertEqual(m.user.store_id, first.pk)
        self.assertRedirects(self.client.post(url, {"branch": second.pk, "action": "primary"}), url)
        m.user.refresh_from_db()
        self.assertEqual(m.user.store_id, second.pk)
        self.assertRedirects(self.client.post(url, {"branch": second.pk, "action": "remove"}), url)
        m.user.refresh_from_db()
        self.assertEqual(m.user.store_id, first.pk)
        self.assertFalse(UserStoreAssignment.objects.get(user=m.user, store=second).is_active)

    def test_owner_can_inspect_without_entitled_permissions_but_cannot_write(self):
        U = get_user_model()
        owner = U.objects.create_user(username="owner", email="owner@example.com")
        other = U.objects.create_user(username="other", email="other@example.com")
        entity = create_business_entity(owner=owner, code="A", registered_name="A")
        create_business_entity(owner=other, code="B", registered_name="B")
        m = provision_staff_account(actor=owner, business_entity=entity, username="staff",
                                    email="staff@example.com", role="Cashier", employee_id="E1")
        U.objects.filter(pk=m.user_id).update(is_active=True)
        type(m).objects.filter(pk=m.pk).update(is_active=True, lifecycle_status="active", restricted_login=True)
        url = reverse("accounts:personnel_permissions", args=[m.pk])
        self.client.force_login(owner)
        response = self.client.get(url)
        self.assertContains(response, "Read-only permissions.")
        self.assertTrue(response.context["read_only"])
        self.assertNotContains(response, "Save permissions")
        before = list(m.permission_overrides.values_list("code", "decision"))
        for action in ("save", "reset", "approve", "revoke"):
            self.assertEqual(self.client.post(url, {"action": action}).status_code, 403)
        self.assertEqual(list(m.permission_overrides.values_list("code", "decision")), before)
        self.client.force_login(other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {"action": "save"}).status_code, 404)

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.urls import reverse

from apps.accounts.business_access import create_business_entity, add_business_administrator
from apps.accounts.business_permission_service import replace_business_permissions
from apps.accounts.staff_onboarding import provision_staff_account
from apps.accounts.personnel_edit import change_employee_id


class DelegatedPersonnelPermissionTests(TestCase):
    def test_membership_is_not_permission_and_revocation_is_immediate(self):
        User = get_user_model()
        owner = User.objects.create_user(username="permissionowner", email="permissionowner@example.com")
        admin = User.objects.create_user(username="permissionadmin", email="permissionadmin@example.com")
        entity = create_business_entity(owner=owner, code="PERM", registered_name="Permission Business")
        grant = add_business_administrator(actor=owner, business_entity=entity, user=admin)
        data = dict(business_entity=entity, username="permissionstaff", email="permissionstaff@example.com",
                    role="Cashier", employee_id="P001")
        with self.assertRaises(PermissionDenied):
            provision_staff_account(actor=admin, **data)
        staff = provision_staff_account(actor=owner, **data)
        self.client.force_login(admin)
        edit = reverse("accounts:personnel_edit", args=[staff.pk])
        branches = reverse("accounts:personnel_branches", args=[staff.pk])
        listing = reverse("accounts:personnel_list")
        create = reverse("accounts:personnel_create")
        response = self.client.get(listing)
        for url in (edit, branches, create):
            self.assertNotContains(response, url)
        self.assertEqual(self.client.get(edit).status_code, 403)
        self.assertEqual(self.client.get(branches).status_code, 403)
        self.assertEqual(self.client.post(edit, {"employee_id": "FORGED"}).status_code, 403)
        replace_business_permissions(actor=owner, business_entity=entity, membership_id=grant.pk,
                                     codes=["personnel.manage"])
        response = self.client.get(listing)
        self.assertContains(response, edit)
        self.assertContains(response, create)
        self.assertNotContains(response, branches)
        self.assertEqual(self.client.get(edit).status_code, 200)
        self.assertEqual(self.client.get(branches).status_code, 403)
        change_employee_id(actor=admin, business_entity=entity, user=staff.user, employee_id="P002")
        replace_business_permissions(actor=owner, business_entity=entity, membership_id=grant.pk, codes=[])
        self.assertEqual(self.client.get(edit).status_code, 403)
        with self.assertRaises(PermissionDenied):
            change_employee_id(actor=admin, business_entity=entity, user=staff.user, employee_id="P003")
        staff.refresh_from_db()
        self.assertEqual(staff.employee_id, "P002")

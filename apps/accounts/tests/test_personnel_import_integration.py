from unittest.mock import patch
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from apps.accounts.business_access import create_business_entity
from apps.accounts.models import User, BusinessEntityStaffMembership, PersonnelImportHistory, PersonnelPermissionOverride
from apps.accounts.personnel_import import COLUMNS
from apps.accounts.personnel_import_service import preview_personnel, import_personnel
from apps.accounts.personnel_operational_access import require_personnel_permission
from apps.stores.models import Store


class ImportIntegrationTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner", email="owner@example.com")
        self.other = User.objects.create_user(username="other", email="other@example.com")
        self.entity = create_business_entity(owner=self.owner, code="A", registered_name="A")
        self.foreign = create_business_entity(owner=self.other, code="B", registered_name="B")
        self.branch = Store.objects.create(name="Main", code="A1", business_entity=self.entity)
        self.foreign_branch = Store.objects.create(name="Other", code="B1", business_entity=self.foreign)
        self.client.force_login(self.owner)

    def row(self, **changes):
        return dict(original_row=2, employee_id="001", username="worker", email="worker@example.com",
                    first_name="Worker", last_name="Test", role="Cashier", branch_codes="A1",
                    primary_branch="A1", **{}) | changes

    def run_import(self, rows):
        return import_personnel(actor=self.owner, business_entity=self.entity, rows=rows)

    def test_preview_no_writes_and_import_pending(self):
        rows = [self.row()]
        self.assertTrue(preview_personnel(actor=self.owner, business_entity=self.entity, rows=rows)[0]["valid"])
        self.assertFalse(BusinessEntityStaffMembership.objects.exists())
        result = self.run_import(rows)[0]
        self.assertTrue(result["valid"], result)
        member = BusinessEntityStaffMembership.objects.get(pk=result["membership_id"])
        self.assertEqual(member.lifecycle_status, "pending")
        self.assertFalse(member.user.is_active)
        self.assertFalse(member.user.has_usable_password())
        self.assertEqual(member.user.store_id, self.branch.pk)
        self.assertFalse(self.run_import(rows)[0]["valid"])

    def test_foreign_branch_and_duplicate_rejected(self):
        self.assertFalse(self.run_import([self.row(branch_codes="B1", primary_branch="B1")])[0]["valid"])
        self.assertFalse(any(r["valid"] for r in self.run_import([self.row(), self.row(original_row=3)])))
        self.assertFalse(BusinessEntityStaffMembership.objects.exists())
        with self.assertRaises(PermissionDenied):
            preview_personnel(actor=self.other, business_entity=self.entity, rows=[self.row()])

    def test_confirmation_history_and_foreign_report(self):
        upload = SimpleUploadedFile("staff.csv", (",".join(COLUMNS) + "\n001,worker,worker@example.com,Worker,Test,Cashier,A1,A1\n002,bad,bad@example.com,Bad,Test,Cashier,B1,B1\n").encode())
        url = reverse("accounts:personnel_import")
        response = self.client.post(url, {"action":"preview", "business":self.entity.pk, "file":upload})
        self.assertEqual(response.status_code, 200)
        token = response.context["token"]
        self.assertFalse(BusinessEntityStaffMembership.objects.exists())
        self.assertEqual(self.client.post(url, {"action":"confirm", "token":token}).status_code, 200)
        receipt = PersonnelImportHistory.objects.get()
        self.assertEqual((receipt.created_count, receipt.rejected_count), (1, 1))
        report = reverse("accounts:personnel_import_rejected", args=[receipt.pk])
        self.assertContains(self.client.get(report), "bad@example.com")
        self.assertEqual(self.client.get(report + "?format=xlsx").status_code, 200)
        self.client.post(url, {"action":"confirm", "token":token})
        self.assertEqual(PersonnelImportHistory.objects.count(), 1)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(report).status_code, 404)

    def test_bulk_invitation_and_scope(self):
        result = self.run_import([self.row()])[0]
        member = BusinessEntityStaffMembership.objects.get(pk=result["membership_id"])
        url = reverse("accounts:personnel_bulk_invitations")
        data = {"business":self.entity.pk, "members":[member.pk], "action":"send", "confirmed":"yes"}
        with patch("apps.accounts.personnel_invitations.send_mail", return_value=1) as send:
            self.assertEqual(self.client.post(url, data).status_code, 200)
            self.assertEqual(send.call_count, 1)
            self.assertEqual(self.client.post(url, data).status_code, 200)
            self.assertEqual(send.call_count, 1)
        member.user.refresh_from_db()
        self.assertFalse(member.user.is_active)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(url, data).status_code, 403)

    def test_operational_permission_foundation(self):
        result = self.run_import([self.row()])[0]
        member = BusinessEntityStaffMembership.objects.get(pk=result["membership_id"])
        user = member.user
        with self.assertRaises(PermissionDenied):
            require_personnel_permission(user, "use_pos", store=self.branch)
        member.is_active = True
        member.lifecycle_status = "active"
        member.restricted_login = True
        member.save()
        user.is_active = True
        user.save()
        self.assertEqual(member.role, "Personnel")
        with self.assertRaises(PermissionDenied):
            require_personnel_permission(user, "use_pos", store=self.branch)
        grant = PersonnelPermissionOverride.objects.create(membership=member, code="use_pos", decision="allow")
        self.assertEqual(require_personnel_permission(user, "use_pos", store=self.branch), member)
        with self.assertRaises(PermissionDenied):
            require_personnel_permission(user, "use_pos", store=self.foreign_branch)
        grant.decision = "deny"
        grant.save()
        with self.assertRaises(PermissionDenied):
            require_personnel_permission(user, "use_pos", store=self.branch)

from io import BytesIO
from unittest.mock import patch

from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.urls import reverse

from apps.accounts import roles
from apps.accounts.models import User
from apps.stores.models import BusinessEntity, RegistrationDocument, Store


class RegistrationDocumentViewTests(TestCase):
    def setUp(self):
        self.entity = BusinessEntity.objects.create(
            code="ENTITY-VIEW",
            registered_name="Example Retail Corporation",
        )
        self.store_one = Store.objects.create(
            name="Branch One", code="VIEW-ONE", business_entity=self.entity,
        )
        self.store_two = Store.objects.create(
            name="Branch Two", code="VIEW-TWO", business_entity=self.entity,
        )
        self.document = RegistrationDocument.objects.create(
            business_entity=self.entity,
            file="business-entities/1/evidence.pdf",
        )
        self.branch_document = RegistrationDocument.objects.create(
            store=self.store_one,
            file="stores/1/branch-evidence.pdf",
        )
        permission = Permission.objects.get(codename="manage_settings")
        self.group = Group.objects.create(name="Registration Settings Test")
        self.group.permissions.add(permission)

    def make_user(self, username, store=None, group=None):
        user = User.objects.create_user(
            username=username,
            email=f"{username}@example.com",
            password="test-password",
            store=store,
        )
        if group:
            user.groups.add(group)
        return user

    @patch("django.db.models.fields.files.FieldFile.open", return_value=BytesIO(b"%PDF-1.7 test"))
    def test_authorized_user_can_view_business_entity_document(self, mocked_open):
        user = self.make_user("settings-user", store=self.store_one, group=self.group)
        self.client.force_login(user)

        response = self.client.get(
            reverse("stores:registration_document_view", args=[self.document.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertIn("inline", response["Content-Disposition"])
        mocked_open.assert_called_once_with("rb")

    def test_unassigned_settings_user_cannot_view_business_entity_document(self):
        user = self.make_user("unassigned-entity-settings", group=self.group)
        self.client.force_login(user)

        response = self.client.get(
            reverse("stores:registration_document_view", args=[self.document.pk])
        )

        self.assertEqual(response.status_code, 404)

    def test_unassigned_settings_user_cannot_view_branch_document(self):
        user = self.make_user("unassigned-branch-settings", group=self.group)
        self.client.force_login(user)

        response = self.client.get(
            reverse("stores:registration_document_view", args=[self.branch_document.pk])
        )

        self.assertEqual(response.status_code, 404)

    def test_user_without_manage_settings_permission_is_forbidden(self):
        user = self.make_user("no-permission")
        self.client.force_login(user)

        response = self.client.get(
            reverse("stores:registration_document_view", args=[self.document.pk])
        )

        self.assertEqual(response.status_code, 403)

    @patch("django.db.models.fields.files.FieldFile.open", return_value=BytesIO(b"%PDF-1.7 test"))
    def test_assigned_user_can_view_own_branch_document(self, mocked_open):
        user = self.make_user("branch-settings", store=self.store_one, group=self.group)
        self.client.force_login(user)

        response = self.client.get(
            reverse("stores:registration_document_view", args=[self.branch_document.pk])
        )

        self.assertEqual(response.status_code, 200)
        mocked_open.assert_called_once_with("rb")

    def test_assigned_user_cannot_view_another_branch_document(self):
        user = self.make_user("other-branch-settings", store=self.store_two, group=self.group)
        self.client.force_login(user)

        response = self.client.get(
            reverse("stores:registration_document_view", args=[self.branch_document.pk])
        )

        self.assertEqual(response.status_code, 404)

    def test_assigned_user_can_view_taxpayer_document_for_own_entity(self):
        user = self.make_user("taxpayer-settings", store=self.store_one, group=self.group)
        self.client.force_login(user)

        with patch("django.db.models.fields.files.FieldFile.open", return_value=BytesIO(b"%PDF-1.7 test")):
            response = self.client.get(
                reverse("stores:registration_document_view", args=[self.document.pk])
            )

        self.assertEqual(response.status_code, 200)

    def test_super_administrator_can_view_document_for_another_branch(self):
        admin_group = Group.objects.create(name=roles.SUPER_ADMIN)
        admin_group.permissions.add(Permission.objects.get(codename="manage_settings"))
        user = self.make_user("super-admin", group=admin_group)
        self.client.force_login(user)

        with patch("django.db.models.fields.files.FieldFile.open", return_value=BytesIO(b"%PDF-1.7 test")):
            response = self.client.get(
                reverse("stores:registration_document_view", args=[self.branch_document.pk])
            )

        self.assertEqual(response.status_code, 200)

    def test_legacy_owner_group_cannot_view_another_branch_without_membership(self):
        owner_group = Group.objects.create(name=roles.OWNER)
        owner_group.permissions.add(Permission.objects.get(codename="manage_settings"))
        user = self.make_user("store-owner", store=self.store_two, group=owner_group)
        self.client.force_login(user)

        with patch("django.db.models.fields.files.FieldFile.open", return_value=BytesIO(b"%PDF-1.7 test")):
            response = self.client.get(
                reverse("stores:registration_document_view", args=[self.branch_document.pk])
            )

        self.assertEqual(response.status_code, 404)

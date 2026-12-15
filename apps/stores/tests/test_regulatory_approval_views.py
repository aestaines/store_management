from django.contrib.auth.models import Permission
from django.test import Client
from django.urls import reverse

from apps.core.testing import RoleTestCase
from apps.stores.models import BusinessEntity, POSTerminal, RegulatoryApproval, Store
from apps.stores.regulatory_services import create_regulatory_approval


class RegulatoryApprovalViewTests(RoleTestCase):
    def setUp(self):
        self.entity = BusinessEntity.objects.create(
            code="VIEW-ENTITY", registered_name="View Test Taxpayer", tin="123456789"
        )
        self.branch = Store.objects.create(
            name="View Branch", code="VIEW-BR", business_entity=self.entity
        )
        self.other_entity = BusinessEntity.objects.create(
            code="OTHER-ENTITY", registered_name="Other Taxpayer"
        )
        self.other_branch = Store.objects.create(
            name="Other Branch", code="OTHER-BR", business_entity=self.other_entity
        )
        self.client = Client()

    def make_approval(self, *, entity=None, store=None, scope=None):
        entity = entity or self.entity
        scope = scope or (RegulatoryApproval.Scope.BRANCH if store else RegulatoryApproval.Scope.TAXPAYER)
        return create_regulatory_approval(
            user=self.owner,
            data={
                "business_entity": entity,
                "scope": scope,
                "store": store,
                "approval_type": "sample_authorization",
                "reference_number": "AUTH-001",
                "document_reference": "private://approval/AUTH-001",
            },
        )

    def test_owner_can_view_and_create_approval(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("stores:regulatory_approval_list"))
        self.assertEqual(response.status_code, 200)
        response = self.client.post(reverse("stores:regulatory_approval_create"), {
            "business_entity": self.entity.pk,
            "scope": "taxpayer",
            "approval_type": "sample_authorization",
            "reference_number": "AUTH-NEW",
            "document_reference": "private://approval/AUTH-NEW",
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(RegulatoryApproval.objects.filter(reference_number="AUTH-NEW").exists())

    def test_taxpayer_scope_discards_submitted_store_and_terminal(self):
        terminal = POSTerminal.objects.create(
            store=self.branch, code="POS-01", name="Front Counter"
        )
        self.client.force_login(self.owner)

        response = self.client.post(reverse("stores:regulatory_approval_create"), {
            "business_entity": self.entity.pk,
            "scope": "taxpayer",
            "store": self.branch.pk,
            "terminal": terminal.pk,
            "approval_type": "sample_authorization",
            "reference_number": "AUTH-TAXPAYER",
            "document_reference": "private://approval/AUTH-TAXPAYER",
        })

        self.assertEqual(response.status_code, 302)
        approval = RegulatoryApproval.objects.get(reference_number="AUTH-TAXPAYER")
        self.assertIsNone(approval.store_id)
        self.assertIsNone(approval.terminal_id)

    def test_terminal_scope_saves_selected_store_and_its_terminal(self):
        terminal = POSTerminal.objects.create(
            store=self.branch, code="POS-02", name="Second Counter"
        )
        self.client.force_login(self.owner)

        response = self.client.post(reverse("stores:regulatory_approval_create"), {
            "business_entity": self.entity.pk,
            "scope": "terminal",
            "store": self.branch.pk,
            "terminal": terminal.pk,
            "approval_type": "sample_authorization",
            "reference_number": "AUTH-TERMINAL",
            "document_reference": "private://approval/AUTH-TERMINAL",
        })

        self.assertEqual(response.status_code, 302)
        approval = RegulatoryApproval.objects.get(reference_number="AUTH-TERMINAL")
        self.assertEqual(approval.store_id, self.branch.pk)
        self.assertEqual(approval.terminal_id, terminal.pk)

    def test_terminal_scope_rejects_terminal_from_another_store(self):
        other_terminal = POSTerminal.objects.create(
            store=self.other_branch, code="POS-03", name="Other Counter"
        )
        self.client.force_login(self.owner)

        response = self.client.post(reverse("stores:regulatory_approval_create"), {
            "business_entity": self.entity.pk,
            "scope": "terminal",
            "store": self.branch.pk,
            "terminal": other_terminal.pk,
            "approval_type": "sample_authorization",
            "reference_number": "AUTH-CROSS-STORE",
            "document_reference": "private://approval/AUTH-CROSS-STORE",
        })

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            RegulatoryApproval.objects.filter(reference_number="AUTH-CROSS-STORE").exists()
        )
        self.assertIn(
            "Select a POS terminal",
            response.context["form"]["terminal"].errors[0],
        )

    def test_user_without_dedicated_permission_cannot_open_approval_screen(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("stores:regulatory_approval_list"))
        self.assertEqual(response.status_code, 403)

    def test_branch_scoped_verifier_sees_taxpayer_and_own_branch_only(self):
        taxpayer_approval = self.make_approval()
        branch_approval = self.make_approval(store=self.branch)
        other_approval = self.make_approval(
            entity=self.other_entity, store=self.other_branch
        )
        permission = Permission.objects.get(
            content_type__app_label="accounts",
            codename="verify_regulatory_approvals",
        )
        self.manager.user_permissions.add(permission)
        self.manager.store = self.branch
        self.manager.save(update_fields=["store"])
        self.client.force_login(self.manager)

        response = self.client.get(reverse("stores:regulatory_approval_list"))
        self.assertEqual(response.status_code, 200)
        ids = {item.pk for item in response.context["approvals"]}
        self.assertEqual(ids, {taxpayer_approval.pk, branch_approval.pk})
        self.assertNotIn(other_approval.pk, ids)

    def test_branch_scoped_user_cannot_edit_another_taxpayer_approval(self):
        approval = self.make_approval(entity=self.other_entity, store=self.other_branch)
        self.manager.store = self.branch
        self.manager.save(update_fields=["store"])
        self.client.force_login(self.owner)
        # The owner can open all records; the branch user's restricted queryset is
        # exercised in the list test above. Direct edit access is checked after
        # temporarily granting the dedicated manage permission.
        permission = Permission.objects.get(
            content_type__app_label="accounts",
            codename="manage_regulatory_approvals",
        )
        self.manager.user_permissions.add(permission)
        self.client.force_login(self.manager)
        response = self.client.get(reverse("stores:regulatory_approval_edit", args=[approval.pk]))
        self.assertEqual(response.status_code, 404)

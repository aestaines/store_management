from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.accounts import roles
from apps.core.testing import RoleTestCase
from apps.sales.models import InvoiceSeries
from apps.stores.models import BusinessEntity, POSTerminal, RegulatoryApproval, Store


class InvoiceSeriesModelTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="series-admin",
            email="series-admin@example.com",
            password="test-password",
        )
        self.entity = BusinessEntity.objects.create(
            code="TAXPAYER1",
            registered_name="Example Retail Corporation",
        )
        self.branch_a = Store.objects.create(name="Branch A", code="BR-A", business_entity=self.entity)
        self.branch_b = Store.objects.create(name="Branch B", code="BR-B", business_entity=self.entity)
        self.terminal_a = POSTerminal.objects.create(store=self.branch_a, code="POS-A", name="POS A")
        self.terminal_b = POSTerminal.objects.create(store=self.branch_b, code="POS-B", name="POS B")
        self.taxpayer_approval = self.make_approval(
            RegulatoryApproval.Scope.TAXPAYER,
        )

    def make_approval(self, scope, store=None, terminal=None):
        approval = RegulatoryApproval.objects.create(
            business_entity=self.entity,
            scope=scope,
            store=store,
            terminal=terminal,
            approval_type="sample_authorization",
            reference_number=f"AUTH-{scope}-{store.pk if store else 'TAX'}-{terminal.pk if terminal else 'ALL'}",
            document_reference="private://authorization/sample",
            status=RegulatoryApproval.Status.VERIFIED,
            is_active=True,
            verified_at=timezone.now(),
            verified_by=self.user,
        )
        return approval

    def make_series(self, **overrides):
        values = {
            "business_entity": self.entity,
            "scope": InvoiceSeries.Scope.TAXPAYER,
            "regulatory_approval": self.taxpayer_approval,
            "document_type": "sales_invoice",
            "number_start": 1,
            "number_end": 100,
            "next_number": 1,
        }
        values.update(overrides)
        return InvoiceSeries(**values)

    def activate(self, series):
        series.status = InvoiceSeries.Status.ACTIVE
        series.activated_at = timezone.now()
        series.activated_by = self.user
        series.full_clean()
        series.save()
        return series

    def test_taxpayer_series_uses_no_branch_or_terminal(self):
        series = self.make_series()
        series.full_clean()
        self.assertIsNone(series.store_id)
        self.assertIsNone(series.terminal_id)

    def test_branch_series_must_belong_to_selected_taxpayer(self):
        other = BusinessEntity.objects.create(code="OTHER", registered_name="Other Corporation")
        other_branch = Store.objects.create(name="Other Branch", code="OTHER-BR", business_entity=other)
        series = self.make_series(
            scope=InvoiceSeries.Scope.BRANCH,
            store=other_branch,
        )
        with self.assertRaises(ValidationError) as caught:
            series.full_clean()
        self.assertIn("store", caught.exception.message_dict)

    def test_terminal_series_requires_terminal_from_selected_branch(self):
        series = self.make_series(
            scope=InvoiceSeries.Scope.TERMINAL,
            store=self.branch_a,
            terminal=self.terminal_b,
        )
        with self.assertRaises(ValidationError) as caught:
            series.full_clean()
        self.assertIn("terminal", caught.exception.message_dict)

    def test_branch_approval_cannot_authorize_another_branch(self):
        branch_approval = self.make_approval(
            RegulatoryApproval.Scope.BRANCH,
            store=self.branch_a,
        )
        series = self.make_series(
            scope=InvoiceSeries.Scope.BRANCH,
            store=self.branch_b,
            regulatory_approval=branch_approval,
        )
        with self.assertRaises(ValidationError) as caught:
            series.full_clean()
        self.assertIn("regulatory_approval", caught.exception.message_dict)

    def test_terminal_approval_covers_only_its_terminal(self):
        terminal_approval = self.make_approval(
            RegulatoryApproval.Scope.TERMINAL,
            store=self.branch_a,
            terminal=self.terminal_a,
        )
        series = self.make_series(
            scope=InvoiceSeries.Scope.TERMINAL,
            store=self.branch_a,
            terminal=self.terminal_b,
            regulatory_approval=terminal_approval,
        )
        with self.assertRaises(ValidationError) as caught:
            series.full_clean()
        self.assertIn("regulatory_approval", caught.exception.message_dict)

    def test_active_series_requires_verified_active_approval_and_activation_actor(self):
        self.taxpayer_approval.is_active = False
        self.taxpayer_approval.save(update_fields=["is_active"])
        series = self.make_series(
            status=InvoiceSeries.Status.ACTIVE,
            activated_at=timezone.now(),
            activated_by=self.user,
        )
        with self.assertRaises(ValidationError) as caught:
            series.full_clean()
        self.assertIn("regulatory_approval", caught.exception.message_dict)

    def test_active_series_rejects_overlapping_range_in_intersecting_scope(self):
        first = self.activate(self.make_series())
        second = self.make_series(
            scope=InvoiceSeries.Scope.BRANCH,
            store=self.branch_a,
            number_start=50,
            number_end=150,
            next_number=50,
        )
        second.status = InvoiceSeries.Status.ACTIVE
        second.activated_at = timezone.now()
        second.activated_by = self.user
        with self.assertRaises(ValidationError) as caught:
            second.full_clean()
        self.assertIn("number_start", caught.exception.message_dict)

    def test_same_numeric_range_is_allowed_for_non_intersecting_branches(self):
        first = self.make_series(
            scope=InvoiceSeries.Scope.BRANCH,
            store=self.branch_a,
        )
        self.activate(first)
        second = self.make_series(
            scope=InvoiceSeries.Scope.BRANCH,
            store=self.branch_b,
        )
        self.activate(second)
        self.assertEqual(
            InvoiceSeries.objects.filter(status=InvoiceSeries.Status.ACTIVE).count(),
            2,
        )

    def test_exhausted_series_cursor_must_be_one_past_end(self):
        series = self.make_series(
            status=InvoiceSeries.Status.EXHAUSTED,
            next_number=100,
        )
        with self.assertRaises(ValidationError) as caught:
            series.full_clean()
        self.assertIn("status", caught.exception.message_dict)

    def test_exhausted_series_accepts_cursor_one_past_end(self):
        series = self.make_series(
            status=InvoiceSeries.Status.EXHAUSTED,
            next_number=101,
        )
        series.full_clean()

    def test_warning_thresholds_must_be_ascending(self):
        series = self.make_series(
            warning_threshold_1=85,
            warning_threshold_2=70,
            warning_threshold_3=95,
        )
        with self.assertRaises(ValidationError) as caught:
            series.full_clean()
        self.assertIn("warning_threshold_3", caught.exception.message_dict)


class InvoiceSeriesPermissionTests(RoleTestCase):
    def test_only_super_administrator_and_store_owner_receive_configuration_permissions(self):
        permissions = (
            "manage_regulatory_approvals",
            "verify_regulatory_approvals",
            "manage_invoice_series",
        )
        for codename in permissions:
            with self.subTest(codename=codename):
                self.assertTrue(self.owner.has_perm(f"accounts.{codename}"))
                self.assertTrue(self.superuser.has_perm(f"accounts.{codename}"))
                self.assertFalse(self.manager.has_perm(f"accounts.{codename}"))
                self.assertFalse(self.cashier.has_perm(f"accounts.{codename}"))
                self.assertFalse(self.accountant.has_perm(f"accounts.{codename}"))

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.stores.models import BusinessEntity, POSTerminal, RegulatoryApproval, Store


class RegulatoryApprovalModelTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="approval-reviewer",
            email="approval-reviewer@example.com",
            password="test-password",
        )
        self.entity = BusinessEntity.objects.create(
            code="TAXPAYER1",
            registered_name="Example Retail Corporation",
        )
        self.branch = Store.objects.create(
            name="Main Branch",
            code="MAIN",
            business_entity=self.entity,
        )
        self.terminal = POSTerminal.objects.create(
            store=self.branch,
            code="POS-01",
            name="Main POS",
        )

    def make_approval(self, **overrides):
        values = {
            "business_entity": self.entity,
            "scope": RegulatoryApproval.Scope.TAXPAYER,
            "approval_type": "sample_authorization",
        }
        values.update(overrides)
        return RegulatoryApproval(**values)

    def test_taxpayer_approval_does_not_duplicate_branch_or_terminal(self):
        approval = self.make_approval()
        approval.full_clean()
        approval.save()
        self.assertIsNone(approval.store_id)
        self.assertIsNone(approval.terminal_id)

    def test_branch_approval_must_belong_to_selected_taxpayer(self):
        other_entity = BusinessEntity.objects.create(
            code="TAXPAYER2",
            registered_name="Other Retail Corporation",
        )
        approval = self.make_approval(
            scope=RegulatoryApproval.Scope.BRANCH,
            store=Store.objects.create(
                name="Other Branch",
                code="OTHER",
                business_entity=other_entity,
            ),
        )
        with self.assertRaises(ValidationError) as caught:
            approval.full_clean()
        self.assertIn("store", caught.exception.message_dict)

    def test_terminal_approval_must_belong_to_selected_branch(self):
        other_branch = Store.objects.create(name="Other Branch", code="OTHER")
        other_terminal = POSTerminal.objects.create(
            store=other_branch,
            code="POS-02",
            name="Other POS",
        )
        approval = self.make_approval(
            scope=RegulatoryApproval.Scope.TERMINAL,
            store=self.branch,
            terminal=other_terminal,
        )
        with self.assertRaises(ValidationError) as caught:
            approval.full_clean()
        self.assertIn("terminal", caught.exception.message_dict)

    def test_scope_requires_exact_branch_and_terminal_shape(self):
        approval = self.make_approval(
            scope=RegulatoryApproval.Scope.TAXPAYER,
            store=self.branch,
        )
        with self.assertRaises(ValidationError) as caught:
            approval.full_clean()
        self.assertIn("scope", caught.exception.message_dict)

    def test_verified_approval_requires_reference_evidence_and_verifier(self):
        approval = self.make_approval(
            status=RegulatoryApproval.Status.VERIFIED,
            is_active=True,
        )
        with self.assertRaises(ValidationError) as caught:
            approval.full_clean()
        self.assertIn("reference_number", caught.exception.message_dict)
        self.assertIn("document_reference", caught.exception.message_dict)
        self.assertIn("status", caught.exception.message_dict)

    def test_verified_approval_can_be_validated_with_evidence(self):
        approval = self.make_approval(
            status=RegulatoryApproval.Status.VERIFIED,
            is_active=True,
            reference_number="AUTH-001",
            document_reference="private://authorization/AUTH-001",
            verified_at=timezone.now(),
            verified_by=self.user,
        )
        approval.full_clean()
        approval.save()
        self.assertTrue(approval.is_active)

    def test_rejected_or_revoked_approval_cannot_be_active(self):
        for status in (RegulatoryApproval.Status.REJECTED, RegulatoryApproval.Status.REVOKED):
            approval = self.make_approval(status=status, is_active=True)
            with self.subTest(status=status):
                with self.assertRaises(ValidationError):
                    approval.full_clean()

    def test_database_rejects_invalid_scope_shape(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            RegulatoryApproval.objects.create(
                business_entity=self.entity,
                scope=RegulatoryApproval.Scope.TAXPAYER,
                store=self.branch,
                approval_type="sample_authorization",
            )

    def test_days_to_expiry_is_calculated_from_local_date(self):
        today = timezone.localdate()
        cases = (
            (today + timezone.timedelta(days=45), 45),
            (today + timezone.timedelta(days=30), 30),
            (today + timezone.timedelta(days=1), 1),
            (today, 0),
            (today - timezone.timedelta(days=4), -4),
            (None, None),
        )
        for valid_until, expected in cases:
            with self.subTest(valid_until=valid_until):
                approval = self.make_approval(valid_until=valid_until)
                self.assertEqual(approval.days_to_expiry, expected)

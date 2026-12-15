from django.core.management import call_command
from django.utils import timezone

from apps.core.testing import RoleTestCase
from apps.stores.models import BusinessEntity, RegulatoryApproval, Store


class RegulatoryApprovalExpiryCommandTests(RoleTestCase):
    def setUp(self):
        self.entity = BusinessEntity.objects.create(
            code="EXP-CMD",
            registered_name="Expiry Command Test",
        )
        self.branch = Store.objects.create(
            name="Expiry Command Branch",
            code="EXP-CMD-BR",
            business_entity=self.entity,
        )

    def test_command_deactivates_expired_approval_and_reports_result(self):
        approval = RegulatoryApproval.objects.create(
            business_entity=self.entity,
            scope=RegulatoryApproval.Scope.TAXPAYER,
            approval_type="sample_authorization",
            reference_number="AUTH-CMD-001",
            document_reference="private://evidence/AUTH-CMD-001",
            valid_until=timezone.localdate() - timezone.timedelta(days=1),
            status=RegulatoryApproval.Status.VERIFIED,
            is_active=True,
            verified_at=timezone.now(),
            verified_by=self.owner,
        )

        from io import StringIO
        output = StringIO()
        call_command("process_expired_regulatory_approvals", stdout=output)

        approval.refresh_from_db()
        self.assertFalse(approval.is_active)
        self.assertEqual(approval.status, RegulatoryApproval.Status.VERIFIED)
        self.assertIn("1 approval(s) deactivated", output.getvalue())
        self.assertIn("0 invoice series suspended", output.getvalue())

    def test_command_can_run_again_without_duplicate_changes(self):
        output = StringIO()
        call_command("process_expired_regulatory_approvals", stdout=output)
        self.assertIn("0 approval(s) deactivated", output.getvalue())
        self.assertIn("0 invoice series suspended", output.getvalue())

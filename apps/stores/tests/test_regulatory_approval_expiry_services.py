from django.utils import timezone

from apps.audit_logs.models import AuditLog
from apps.core.testing import RoleTestCase
from apps.sales.invoice_series_services import activate_invoice_series, create_invoice_series
from apps.sales.models import InvoiceSeries
from apps.stores.models import BusinessEntity, RegulatoryApproval, Store
from apps.stores.regulatory_services import expire_regulatory_approvals


class RegulatoryApprovalExpiryServiceTests(RoleTestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.entity = BusinessEntity.objects.create(
            code="EXP-SVC",
            registered_name="Expiry Service Test",
        )
        self.branch = Store.objects.create(
            name="Expiry Branch",
            code="EXP-BR",
            business_entity=self.entity,
        )
        self.approval = RegulatoryApproval.objects.create(
            business_entity=self.entity,
            scope=RegulatoryApproval.Scope.TAXPAYER,
            approval_type="sample_authorization",
            reference_number="AUTH-EXP-001",
            document_reference="private://evidence/AUTH-EXP-001",
            valid_until=self.today,
            status=RegulatoryApproval.Status.VERIFIED,
            is_active=True,
            verified_at=timezone.now(),
            verified_by=self.owner,
        )

    def create_active_series(self):
        series = create_invoice_series(
            user=self.owner,
            data={
                "business_entity": self.entity,
                "scope": InvoiceSeries.Scope.BRANCH,
                "store": self.branch,
                "regulatory_approval": self.approval,
                "document_type": "sales_invoice",
                "number_start": 1000,
                "number_end": 1099,
                "next_number": 1000,
            },
        )
        return activate_invoice_series(series_id=series.pk, user=self.owner)

    def test_expired_approval_is_deactivated_and_linked_series_suspended(self):
        series = self.create_active_series()

        result = expire_regulatory_approvals(today=self.today + timezone.timedelta(days=1))

        self.approval.refresh_from_db()
        series.refresh_from_db()
        self.assertEqual(result, {
            "approvals_deactivated": 1,
            "invoice_series_suspended": 1,
        })
        self.assertEqual(self.approval.status, RegulatoryApproval.Status.VERIFIED)
        self.assertFalse(self.approval.is_active)
        self.assertEqual(series.status, InvoiceSeries.Status.SUSPENDED)
        self.assertIn("expired on", series.notes)
        self.assertTrue(AuditLog.objects.filter(
            module="stores",
            record_id=str(self.approval.pk),
            username="system",
            message="Regulatory approval automatically deactivated after expiry",
        ).exists())
        self.assertTrue(AuditLog.objects.filter(
            module="sales",
            record_id=str(series.pk),
            username="system",
            message="Invoice series automatically suspended after regulatory approval expiry",
        ).exists())

    def test_expiry_processing_is_idempotent(self):
        self.create_active_series()
        tomorrow = self.today + timezone.timedelta(days=1)

        first = expire_regulatory_approvals(today=tomorrow)
        second = expire_regulatory_approvals(today=tomorrow)

        self.assertEqual(first["approvals_deactivated"], 1)
        self.assertEqual(first["invoice_series_suspended"], 1)
        self.assertEqual(second, {
            "approvals_deactivated": 0,
            "invoice_series_suspended": 0,
        })

    def test_approval_expiring_today_is_not_deactivated(self):
        result = expire_regulatory_approvals(today=self.today)

        self.approval.refresh_from_db()
        self.assertEqual(result["approvals_deactivated"], 0)
        self.assertTrue(self.approval.is_active)
        self.assertEqual(self.approval.status, RegulatoryApproval.Status.VERIFIED)

    def test_future_and_no_expiry_approvals_are_not_deactivated(self):
        future = RegulatoryApproval.objects.create(
            business_entity=self.entity,
            scope=RegulatoryApproval.Scope.BRANCH,
            store=self.branch,
            approval_type="future_authorization",
            reference_number="AUTH-FUTURE",
            document_reference="private://evidence/AUTH-FUTURE",
            valid_until=self.today + timezone.timedelta(days=5),
            status=RegulatoryApproval.Status.VERIFIED,
            is_active=True,
            verified_at=timezone.now(),
            verified_by=self.owner,
        )
        no_expiry = RegulatoryApproval.objects.create(
            business_entity=self.entity,
            scope=RegulatoryApproval.Scope.BRANCH,
            store=self.branch,
            approval_type="open_ended_authorization",
            reference_number="AUTH-OPEN",
            document_reference="private://evidence/AUTH-OPEN",
            status=RegulatoryApproval.Status.VERIFIED,
            is_active=True,
            verified_at=timezone.now(),
            verified_by=self.owner,
        )

        result = expire_regulatory_approvals(today=self.today + timezone.timedelta(days=1))

        self.approval.refresh_from_db()
        future.refresh_from_db()
        no_expiry.refresh_from_db()
        self.assertEqual(result["approvals_deactivated"], 1)
        self.assertFalse(self.approval.is_active)
        self.assertTrue(future.is_active)
        self.assertTrue(no_expiry.is_active)

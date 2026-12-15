from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.audit_logs.models import AuditLog
from apps.core.testing import RoleTestCase
from apps.sales.invoice_series_services import (
    activate_invoice_series,
    close_invoice_series,
    create_invoice_series,
    create_replacement_invoice_series,
    suspend_invoice_series,
)
from apps.sales.models import InvoiceSeries
from apps.stores.models import BusinessEntity, RegulatoryApproval, Store


class InvoiceSeriesServiceTests(RoleTestCase):
    def setUp(self):
        self.entity = BusinessEntity.objects.create(code="SER-SVC", registered_name="Series Service Test")
        self.branch_a = Store.objects.create(name="Series Branch A", code="SER-A", business_entity=self.entity)
        self.branch_b = Store.objects.create(name="Series Branch B", code="SER-B", business_entity=self.entity)
        self.approval = RegulatoryApproval.objects.create(
            business_entity=self.entity,
            scope=RegulatoryApproval.Scope.TAXPAYER,
            approval_type="sample_authorization",
            reference_number="AUTH-SER-001",
            document_reference="private://evidence/AUTH-SER-001",
            status=RegulatoryApproval.Status.VERIFIED,
            is_active=True,
            verified_at=timezone.now(),
            verified_by=self.owner,
        )

    def create_series(self, **overrides):
        data = {
            "business_entity": self.entity,
            "scope": InvoiceSeries.Scope.BRANCH,
            "store": self.branch_a,
            "regulatory_approval": self.approval,
            "document_type": "sales_invoice",
            "number_start": 1000,
            "number_end": 1099,
            "next_number": 1000,
        }
        data.update(overrides)
        return create_invoice_series(user=self.owner, data=data)

    def test_activation_locks_and_audits_valid_series(self):
        series = self.create_series()
        series = activate_invoice_series(series_id=series.pk, user=self.owner)
        self.assertEqual(series.status, InvoiceSeries.Status.ACTIVE)
        self.assertEqual(series.activated_by, self.owner)
        self.assertTrue(AuditLog.objects.filter(module="sales", record_id=str(series.pk)).exists())

    def test_activation_rejects_overlapping_active_series_in_intersecting_scope(self):
        first = self.create_series()
        activate_invoice_series(series_id=first.pk, user=self.owner)
        second = self.create_series(number_start=1050, number_end=1150, next_number=1050)
        with self.assertRaises(ValidationError):
            activate_invoice_series(series_id=second.pk, user=self.owner)

    def test_same_range_can_be_activated_for_non_intersecting_branches(self):
        first = self.create_series()
        activate_invoice_series(series_id=first.pk, user=self.owner)
        second = self.create_series(store=self.branch_b)
        second = activate_invoice_series(series_id=second.pk, user=self.owner)
        self.assertEqual(second.status, InvoiceSeries.Status.ACTIVE)

    def test_suspend_close_and_replacement_keep_prior_series(self):
        prior = self.create_series()
        prior = activate_invoice_series(series_id=prior.pk, user=self.owner)
        prior = suspend_invoice_series(series_id=prior.pk, user=self.owner, reason="Authorization update")
        self.assertEqual(prior.status, InvoiceSeries.Status.SUSPENDED)
        prior = close_invoice_series(series_id=prior.pk, user=self.owner, reason="Superseded")
        self.assertEqual(prior.status, InvoiceSeries.Status.CLOSED)

        replacement = create_replacement_invoice_series(
            prior_series_id=prior.pk,
            user=self.owner,
            data={
                "regulatory_approval": self.approval,
                "number_start": 2000,
                "number_end": 2099,
                "effective_from": timezone.localdate(),
                "notes": "Replacement authorization range",
            },
        )
        self.assertEqual(replacement.status, InvoiceSeries.Status.DRAFT)
        self.assertEqual(replacement.replaces_series_id, prior.pk)
        self.assertEqual(prior.status, InvoiceSeries.Status.CLOSED)

    def test_manager_cannot_configure_invoice_series(self):
        with self.assertRaises(PermissionDenied):
            create_invoice_series(
                user=self.manager,
                data={
                    "business_entity": self.entity,
                    "scope": InvoiceSeries.Scope.TAXPAYER,
                    "regulatory_approval": self.approval,
                    "document_type": "sales_invoice",
                    "number_start": 1,
                    "number_end": 10,
                    "next_number": 1,
                },
            )

    def assert_activation_rejected_without_activation_audit(self, series):
        before = AuditLog.objects.filter(
            module="sales",
            record_id=str(series.pk),
            message="Invoice series activated",
        ).count()
        with self.assertRaises(ValidationError):
            activate_invoice_series(series_id=series.pk, user=self.owner)
        series.refresh_from_db()
        self.assertEqual(series.status, InvoiceSeries.Status.DRAFT)
        self.assertEqual(
            AuditLog.objects.filter(
                module="sales",
                record_id=str(series.pk),
                message="Invoice series activated",
            ).count(),
            before,
        )

    def test_activation_rejects_expired_regulatory_approval(self):
        self.approval.valid_until = timezone.localdate() - timezone.timedelta(days=1)
        self.approval.save(update_fields=["valid_until"])
        series = self.create_series()
        self.assert_activation_rejected_without_activation_audit(series)

    def test_activation_rejects_regulatory_approval_not_yet_effective(self):
        self.approval.valid_from = timezone.localdate() + timezone.timedelta(days=1)
        self.approval.save(update_fields=["valid_from"])
        series = self.create_series()
        self.assert_activation_rejected_without_activation_audit(series)

    def test_activation_rejects_expired_invoice_series(self):
        series = self.create_series(
            effective_from=timezone.localdate() - timezone.timedelta(days=30),
            effective_until=timezone.localdate() - timezone.timedelta(days=1),
        )
        self.assert_activation_rejected_without_activation_audit(series)

    def test_activation_rejects_invoice_series_not_yet_effective(self):
        series = self.create_series(
            effective_from=timezone.localdate() + timezone.timedelta(days=1),
            effective_until=timezone.localdate() + timezone.timedelta(days=30),
        )
        self.assert_activation_rejected_without_activation_audit(series)


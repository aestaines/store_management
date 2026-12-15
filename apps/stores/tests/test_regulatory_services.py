from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.audit_logs.models import AuditLog
from apps.core.testing import RoleTestCase
from apps.stores.models import BusinessEntity, RegulatoryApproval, Store
from apps.stores.regulatory_services import (
    create_regulatory_approval,
    reject_regulatory_approval,
    revoke_regulatory_approval,
    set_regulatory_approval_active,
    update_regulatory_approval,
    verify_regulatory_approval,
)


class RegulatoryApprovalServiceTests(RoleTestCase):
    def setUp(self):
        self.entity = BusinessEntity.objects.create(code="REG-SVC", registered_name="Regulatory Service Test")
        self.branch = Store.objects.create(name="Regulatory Branch", code="REG-BR", business_entity=self.entity)

    def make_approval(self):
        return create_regulatory_approval(
            user=self.owner,
            data={
                "business_entity": self.entity,
                "scope": RegulatoryApproval.Scope.BRANCH,
                "store": self.branch,
                "approval_type": "sample_authorization",
                "reference_number": "AUTH-SVC-001",
                "document_reference": "private://evidence/AUTH-SVC-001",
            },
        )

    def test_create_verify_and_activate_are_separate_audited_actions(self):
        approval = self.make_approval()
        self.assertEqual(approval.status, RegulatoryApproval.Status.DRAFT)
        self.assertFalse(approval.is_active)

        approval = verify_regulatory_approval(approval_id=approval.pk, user=self.owner, notes="Evidence checked")
        self.assertEqual(approval.status, RegulatoryApproval.Status.VERIFIED)
        self.assertFalse(approval.is_active)
        self.assertEqual(approval.verified_by, self.owner)

        approval = set_regulatory_approval_active(approval_id=approval.pk, user=self.owner, active=True)
        self.assertTrue(approval.is_active)
        self.assertEqual(
            AuditLog.objects.filter(module="stores", record_id=str(approval.pk)).count(),
            3,
        )

    def test_editing_authorization_identity_requires_reverification(self):
        approval = self.make_approval()
        approval = verify_regulatory_approval(approval_id=approval.pk, user=self.owner)
        approval = set_regulatory_approval_active(approval_id=approval.pk, user=self.owner, active=True)

        approval = update_regulatory_approval(
            approval_id=approval.pk,
            user=self.owner,
            changes={"reference_number": "AUTH-SVC-002"},
        )
        self.assertEqual(approval.status, RegulatoryApproval.Status.PENDING)
        self.assertFalse(approval.is_active)
        self.assertIsNone(approval.verified_at)
        self.assertIsNone(approval.verified_by)

    def test_editing_approval_identity_suspends_active_series_and_audits_changes(self):
        from apps.sales.invoice_series_services import activate_invoice_series, create_invoice_series
        from apps.sales.models import InvoiceSeries

        approval = self.make_approval()
        approval = verify_regulatory_approval(approval_id=approval.pk, user=self.owner)
        approval = set_regulatory_approval_active(approval_id=approval.pk, user=self.owner, active=True)
        series = create_invoice_series(
            user=self.owner,
            data={
                "business_entity": self.entity,
                "scope": InvoiceSeries.Scope.BRANCH,
                "store": self.branch,
                "regulatory_approval": approval,
                "document_type": "sales_invoice",
                "number_start": 1,
                "number_end": 100,
                "next_number": 1,
            },
        )
        series = activate_invoice_series(series_id=series.pk, user=self.owner)

        approval = update_regulatory_approval(
            approval_id=approval.pk,
            user=self.owner,
            changes={"reference_number": "AUTH-SVC-002"},
        )
        series.refresh_from_db()

        self.assertEqual(approval.status, RegulatoryApproval.Status.PENDING)
        self.assertFalse(approval.is_active)
        self.assertEqual(series.status, InvoiceSeries.Status.SUSPENDED)

        approval_log = AuditLog.objects.get(
            module="stores",
            record_id=str(approval.pk),
            message="Regulatory approval updated",
        )
        self.assertEqual(approval_log.old_values["reference_number"], "AUTH-SVC-001")
        self.assertEqual(approval_log.new_values["reference_number"], "AUTH-SVC-002")
        self.assertTrue(approval_log.old_values["is_active"])
        self.assertFalse(approval_log.new_values["is_active"])
        self.assertEqual(approval_log.old_values["status"], RegulatoryApproval.Status.VERIFIED)
        self.assertEqual(approval_log.new_values["status"], RegulatoryApproval.Status.PENDING)

        series_log = AuditLog.objects.get(
            module="sales",
            record_id=str(series.pk),
            message="Invoice series suspended after supporting approval changed",
        )
        self.assertEqual(series_log.old_values["status"], InvoiceSeries.Status.ACTIVE)
        self.assertEqual(series_log.new_values["status"], InvoiceSeries.Status.SUSPENDED)
        self.assertNotEqual(series_log.old_values["notes"], series_log.new_values["notes"])

    def test_reverification_and_reactivation_preserve_audit_history_and_keep_series_suspended(self):
        from apps.sales.invoice_series_services import activate_invoice_series, create_invoice_series
        from apps.sales.models import InvoiceSeries

        approval = self.make_approval()
        approval = verify_regulatory_approval(
            approval_id=approval.pk, user=self.owner, notes="Initial evidence checked"
        )
        approval = set_regulatory_approval_active(
            approval_id=approval.pk, user=self.owner, active=True
        )
        series = create_invoice_series(
            user=self.owner,
            data={
                "business_entity": self.entity,
                "scope": InvoiceSeries.Scope.BRANCH,
                "store": self.branch,
                "regulatory_approval": approval,
                "document_type": "sales_invoice",
                "number_start": 1,
                "number_end": 100,
                "next_number": 1,
            },
        )
        series = activate_invoice_series(series_id=series.pk, user=self.owner)

        approval = update_regulatory_approval(
            approval_id=approval.pk,
            user=self.owner,
            changes={"reference_number": "AUTH-SVC-002"},
        )
        approval = verify_regulatory_approval(
            approval_id=approval.pk, user=self.owner, notes="Updated evidence checked"
        )
        approval = set_regulatory_approval_active(
            approval_id=approval.pk, user=self.owner, active=True
        )

        series.refresh_from_db()
        self.assertEqual(approval.status, RegulatoryApproval.Status.VERIFIED)
        self.assertTrue(approval.is_active)
        self.assertEqual(series.status, InvoiceSeries.Status.SUSPENDED)

        history = list(
            AuditLog.objects.filter(
                module="stores",
                record_id=str(approval.pk),
            ).order_by("created_at", "pk")
        )
        self.assertEqual(
            [entry.message for entry in history],
            [
                "Regulatory approval created",
                "Regulatory approval verified",
                "Regulatory approval activated",
                "Regulatory approval updated",
                "Regulatory approval verified",
                "Regulatory approval activated",
            ],
        )

        update_log = history[3]
        self.assertEqual(update_log.old_values["reference_number"], "AUTH-SVC-001")
        self.assertEqual(update_log.new_values["reference_number"], "AUTH-SVC-002")
        self.assertEqual(update_log.old_values["status"], RegulatoryApproval.Status.VERIFIED)
        self.assertEqual(update_log.new_values["status"], RegulatoryApproval.Status.PENDING)

        reverification_log = history[4]
        self.assertEqual(reverification_log.old_values["status"], RegulatoryApproval.Status.PENDING)
        self.assertEqual(reverification_log.new_values["status"], RegulatoryApproval.Status.VERIFIED)
        self.assertEqual(reverification_log.new_values["verification_notes"], "Updated evidence checked")

        reactivation_log = history[5]
        self.assertFalse(reactivation_log.old_values["is_active"])
        self.assertTrue(reactivation_log.new_values["is_active"])

    def test_future_approval_cannot_be_activated_before_effective_date(self):
        approval = self.make_approval()
        future_date = timezone.localdate() + timedelta(days=1)
        approval = update_regulatory_approval(
            approval_id=approval.pk,
            user=self.owner,
            changes={"valid_from": future_date},
        )
        approval = verify_regulatory_approval(approval_id=approval.pk, user=self.owner)

        with self.assertRaisesMessage(ValidationError, "This approval is not yet effective."):
            set_regulatory_approval_active(
                approval_id=approval.pk, user=self.owner, active=True
            )

        approval.refresh_from_db()
        self.assertEqual(approval.status, RegulatoryApproval.Status.VERIFIED)
        self.assertFalse(approval.is_active)
        self.assertFalse(
            AuditLog.objects.filter(
                module="stores",
                record_id=str(approval.pk),
                message="Regulatory approval activated",
            ).exists()
        )

    def test_expired_approval_cannot_be_activated(self):
        approval = self.make_approval()
        expired_date = timezone.localdate() - timedelta(days=1)
        approval = update_regulatory_approval(
            approval_id=approval.pk,
            user=self.owner,
            changes={"valid_until": expired_date},
        )
        approval = verify_regulatory_approval(approval_id=approval.pk, user=self.owner)

        with self.assertRaisesMessage(ValidationError, "This approval has expired."):
            set_regulatory_approval_active(
                approval_id=approval.pk, user=self.owner, active=True
            )

        approval.refresh_from_db()
        self.assertEqual(approval.status, RegulatoryApproval.Status.VERIFIED)
        self.assertFalse(approval.is_active)
        self.assertFalse(
            AuditLog.objects.filter(
                module="stores",
                record_id=str(approval.pk),
                message="Regulatory approval activated",
            ).exists()
        )

    def test_invalid_lifecycle_transitions_are_rejected_without_audit_entries(self):
        approval = self.make_approval()

        with self.assertRaisesMessage(ValidationError, "Only a verified approval can be activated."):
            set_regulatory_approval_active(
                approval_id=approval.pk, user=self.owner, active=True
            )

        approval = reject_regulatory_approval(
            approval_id=approval.pk,
            user=self.owner,
            notes="Supporting document could not be validated.",
        )
        log_count = AuditLog.objects.filter(
            module="stores", record_id=str(approval.pk)
        ).count()

        with self.assertRaisesMessage(
            ValidationError,
            "Only draft or pending approvals can be verified. Rejected or revoked records require a new approval.",
        ):
            verify_regulatory_approval(approval_id=approval.pk, user=self.owner)

        approval.refresh_from_db()
        self.assertEqual(approval.status, RegulatoryApproval.Status.REJECTED)
        self.assertFalse(approval.is_active)
        self.assertEqual(
            AuditLog.objects.filter(module="stores", record_id=str(approval.pk)).count(),
            log_count,
        )

    def test_rejection_requires_reason_and_deactivates_record(self):
        approval = self.make_approval()
        with self.assertRaises(ValidationError):
            reject_regulatory_approval(approval_id=approval.pk, user=self.owner, notes="")
        approval = reject_regulatory_approval(
            approval_id=approval.pk, user=self.owner, notes="Document does not match taxpayer."
        )
        self.assertEqual(approval.status, RegulatoryApproval.Status.REJECTED)
        self.assertFalse(approval.is_active)

    def test_deactivating_approval_suspends_its_active_invoice_series(self):
        from apps.sales.invoice_series_services import activate_invoice_series, create_invoice_series
        from apps.sales.models import InvoiceSeries

        approval = self.make_approval()
        approval = verify_regulatory_approval(approval_id=approval.pk, user=self.owner)
        approval = set_regulatory_approval_active(approval_id=approval.pk, user=self.owner, active=True)
        series = create_invoice_series(
            user=self.owner,
            data={
                "business_entity": self.entity,
                "scope": InvoiceSeries.Scope.BRANCH,
                "store": self.branch,
                "regulatory_approval": approval,
                "document_type": "sales_invoice",
                "number_start": 1,
                "number_end": 100,
                "next_number": 1,
            },
        )
        series = activate_invoice_series(series_id=series.pk, user=self.owner)
        set_regulatory_approval_active(approval_id=approval.pk, user=self.owner, active=False)
        series.refresh_from_db()
        self.assertEqual(series.status, InvoiceSeries.Status.SUSPENDED)

    def test_revoking_approval_suspends_its_active_invoice_series(self):
        from apps.sales.invoice_series_services import activate_invoice_series, create_invoice_series
        from apps.sales.models import InvoiceSeries

        approval = self.make_approval()
        approval = verify_regulatory_approval(approval_id=approval.pk, user=self.owner)
        approval = set_regulatory_approval_active(approval_id=approval.pk, user=self.owner, active=True)
        series = create_invoice_series(
            user=self.owner,
            data={
                "business_entity": self.entity,
                "scope": InvoiceSeries.Scope.BRANCH,
                "store": self.branch,
                "regulatory_approval": approval,
                "document_type": "sales_invoice",
                "number_start": 1,
                "number_end": 100,
                "next_number": 1,
            },
        )
        series = activate_invoice_series(series_id=series.pk, user=self.owner)

        revoked = revoke_regulatory_approval(
            approval_id=approval.pk,
            user=self.owner,
            notes="Authorization is no longer valid.",
        )

        series.refresh_from_db()
        self.assertEqual(revoked.status, RegulatoryApproval.Status.REVOKED)
        self.assertFalse(revoked.is_active)
        self.assertEqual(series.status, InvoiceSeries.Status.SUSPENDED)
        self.assertTrue(
            AuditLog.objects.filter(
                module="stores",
                record_id=str(approval.pk),
                message="Regulatory approval revoked",
            ).exists()
        )

    def test_manager_cannot_manage_or_verify_regulatory_approvals(self):
        with self.assertRaises(PermissionDenied):
            self.make_approval_for(self.manager)
        approval = self.make_approval()
        with self.assertRaises(PermissionDenied):
            verify_regulatory_approval(approval_id=approval.pk, user=self.manager)

    def make_approval_for(self, user):
        return create_regulatory_approval(
            user=user,
            data={
                "business_entity": self.entity,
                "scope": RegulatoryApproval.Scope.TAXPAYER,
                "approval_type": "sample_authorization",
            },
        )

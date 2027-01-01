import uuid
from decimal import Decimal

from django.test import override_settings, tag
from django.urls import reverse

from apps.audit_logs.models import AuditLog
from apps.core.factories import make_store
from apps.core.testing import RoleTestCase
from apps.sales.models import Payment, PaymentProof


# These role-based expectations apply only to the legacy routes.
@tag("legacy_sales")
@override_settings(ERP_STORE_SALES_READ_ENABLED=False)
class PaymentProofReviewTests(RoleTestCase):
    def setUp(self):
        self.store1, _ = make_store(code="ONE")
        self.store2, _ = make_store(code="TWO")

        self.manager.store = self.store1
        self.manager.save(update_fields=["store"])

        self.proof1 = self.make_proof(self.store1)
        self.proof2 = self.make_proof(self.store2)

    def make_proof(self, store, status=PaymentProof.Status.PENDING):
        return PaymentProof.objects.create(
            store=store,
            uploaded_by=self.cashier,
            checkout_key=uuid.uuid4(),
            payment_key=uuid.uuid4(),
            image="2026/12/test-proof.png",
            method=Payment.Method.GCASH,
            amount=Decimal("100.00"),
            status=status,
        )

    def test_manager_can_approve_proof_from_assigned_store(self):
        self.client.force_login(self.manager)

        response = self.client.post(
            reverse("sales:payment_proof_approve", args=[self.proof1.pk])
        )

        self.assertRedirects(response, reverse("sales:payment_proof_list"))
        self.proof1.refresh_from_db()
        self.assertEqual(self.proof1.status, PaymentProof.Status.VERIFIED)

    def test_manager_cannot_approve_proof_from_another_store(self):
        self.client.force_login(self.manager)

        response = self.client.post(
            reverse("sales:payment_proof_approve", args=[self.proof2.pk])
        )

        self.assertEqual(response.status_code, 404)
        self.proof2.refresh_from_db()
        self.assertEqual(self.proof2.status, PaymentProof.Status.PENDING)

    def test_cashier_cannot_approve_proof(self):
        self.client.force_login(self.cashier)

        response = self.client.post(
            reverse("sales:payment_proof_approve", args=[self.proof1.pk])
        )

        self.assertEqual(response.status_code, 403)

    def test_approval_creates_audit_record(self):
        self.client.force_login(self.manager)

        self.client.post(
            reverse("sales:payment_proof_approve", args=[self.proof1.pk])
        )

        log = AuditLog.objects.get(
            record_type="sales.PaymentProof",
            record_id=str(self.proof1.pk),
        )
        self.assertEqual(log.old_values["status"], PaymentProof.Status.PENDING)
        self.assertEqual(log.new_values["status"], PaymentProof.Status.VERIFIED)

    def test_manager_can_reject_proof_with_reason(self):
        self.client.force_login(self.manager)

        response = self.client.post(
            reverse("sales:payment_proof_reject", args=[self.proof1.pk]),
            {"reason": "Payment amount does not match."},
        )

        self.assertRedirects(response, reverse("sales:payment_proof_list"))
        self.proof1.refresh_from_db()
        self.assertEqual(self.proof1.status, PaymentProof.Status.REJECTED)

    def test_rejection_requires_reason(self):
        self.client.force_login(self.manager)

        response = self.client.post(
            reverse("sales:payment_proof_reject", args=[self.proof1.pk]),
            {"reason": ""},
        )

        self.assertRedirects(response, reverse("sales:payment_proof_list"))
        self.proof1.refresh_from_db()
        self.assertEqual(self.proof1.status, PaymentProof.Status.PENDING)

    def test_rejection_reason_is_saved_in_audit_record(self):
        self.client.force_login(self.manager)
        reason = "Invalid transaction reference."

        self.client.post(
            reverse("sales:payment_proof_reject", args=[self.proof1.pk]),
            {"reason": reason},
        )

        log = AuditLog.objects.get(
            record_type="sales.PaymentProof",
            record_id=str(self.proof1.pk),
        )
        self.assertEqual(log.new_values["rejection_reason"], reason)

    def test_already_reviewed_proof_cannot_be_approved_again(self):
        self.proof1.status = PaymentProof.Status.VERIFIED
        self.proof1.save(update_fields=["status"])

        self.client.force_login(self.manager)
        response = self.client.post(
            reverse("sales:payment_proof_approve", args=[self.proof1.pk])
        )

        self.assertRedirects(response, reverse("sales:payment_proof_list"))
        self.assertEqual(
            AuditLog.objects.filter(
                record_type="sales.PaymentProof",
                record_id=str(self.proof1.pk),
            ).count(),
            0,
        )

    def test_already_reviewed_proof_cannot_be_rejected_again(self):
        self.proof1.status = PaymentProof.Status.VERIFIED
        self.proof1.save(update_fields=["status"])

        self.client.force_login(self.manager)
        response = self.client.post(
            reverse("sales:payment_proof_reject", args=[self.proof1.pk]),
            {"reason": "Second review attempt."},
        )

        self.assertRedirects(response, reverse("sales:payment_proof_list"))
        self.assertEqual(
            AuditLog.objects.filter(
                record_type="sales.PaymentProof",
                record_id=str(self.proof1.pk),
            ).count(),
            0,
        )
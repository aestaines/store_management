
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
class PaymentProofDetailTests(RoleTestCase):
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
            reference="GCASH-TEST-123",
            status=status,
        )

    def detail_url(self, proof):
        return reverse(
            "sales:payment_proof_detail",
            args=[proof.pk],
        )

    def test_manager_can_view_proof_from_assigned_store(self):
        self.client.force_login(self.manager)

        response = self.client.get(self.detail_url(self.proof1))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["proof"], self.proof1)

    def test_manager_cannot_view_proof_from_another_store(self):
        self.client.force_login(self.manager)

        response = self.client.get(self.detail_url(self.proof2))

        self.assertEqual(response.status_code, 404)

    def test_store_owner_can_view_proof_from_another_store(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.detail_url(self.proof2))

        self.assertEqual(response.status_code, 200)

    def test_super_administrator_can_view_proof_from_another_store(self):
        self.client.force_login(self.superuser)

        response = self.client.get(self.detail_url(self.proof2))

        self.assertEqual(response.status_code, 200)

    def test_cashier_cannot_view_payment_proof_details(self):
        self.client.force_login(self.cashier)

        response = self.client.get(self.detail_url(self.proof1))

        self.assertEqual(response.status_code, 403)

    def test_nonexistent_proof_returns_404(self):
        self.client.force_login(self.manager)

        response = self.client.get(
            reverse("sales:payment_proof_detail", args=[999999])
        )

        self.assertEqual(response.status_code, 404)

    def test_pending_proof_details_are_displayed(self):
        self.client.force_login(self.manager)

        response = self.client.get(self.detail_url(self.proof1))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Payment Information")
        self.assertContains(response, "GCash")
        self.assertContains(response, "GCASH-TEST-123")
        self.assertContains(response, "Pending Verification")
        self.assertContains(response, self.store1.name)
        self.assertContains(response, self.cashier.username)
        self.assertContains(response, "Awaiting Verification")

    def test_verified_proof_displays_reviewer_information(self):
        self.proof1.status = PaymentProof.Status.VERIFIED
        self.proof1.save(update_fields=["status"])

        AuditLog.objects.create(
            user=self.manager,
            username=self.manager.username,
            action=AuditLog.Action.UPDATE,
            module="sales",
            record_type=PaymentProof._meta.label,
            record_id=str(self.proof1.pk),
            old_values={"status": PaymentProof.Status.PENDING},
            new_values={"status": PaymentProof.Status.VERIFIED},
            message=f"Payment proof #{self.proof1.pk} verified",
        )

        self.client.force_login(self.manager)

        response = self.client.get(self.detail_url(self.proof1))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Review Information")
        self.assertContains(response, self.manager.username)
        self.assertContains(response, "successfully verified")

    def test_rejected_proof_displays_reviewer_and_rejection_reason(self):
        reason = "Invalid transaction reference."

        self.proof1.status = PaymentProof.Status.REJECTED
        self.proof1.save(update_fields=["status"])

        AuditLog.objects.create(
            user=self.manager,
            username=self.manager.username,
            action=AuditLog.Action.UPDATE,
            module="sales",
            record_type=PaymentProof._meta.label,
            record_id=str(self.proof1.pk),
            old_values={"status": PaymentProof.Status.PENDING},
            new_values={
                "status": PaymentProof.Status.REJECTED,
                "rejection_reason": reason,
            },
            message=f"Payment proof #{self.proof1.pk} rejected: {reason}",
        )

        self.client.force_login(self.manager)

        response = self.client.get(self.detail_url(self.proof1))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.manager.username)
        self.assertContains(response, "Rejection Reason")
        self.assertContains(response, reason)

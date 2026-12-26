
import uuid
from decimal import Decimal

from django.test import override_settings, tag
from django.urls import reverse

from apps.accounts import roles
from apps.core.factories import make_store
from apps.core.testing import RoleTestCase
from apps.sales.models import Payment, PaymentProof


# These role-based expectations apply only to the legacy routes.
@tag("legacy_sales")
@override_settings(ERP_STORE_SALES_READ_ENABLED=False)
class PaymentProofQueueTests(RoleTestCase):
    def setUp(self):
        self.store1, _ = make_store(code="ONE")
        self.store2, _ = make_store(code="TWO")

        # Store Manager is restricted to Store 1.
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

    def test_manager_sees_only_pending_proofs_from_assigned_store(self):
        self.make_proof(self.store1, PaymentProof.Status.VERIFIED)

        self.client.force_login(self.manager)

        response = self.client.get(
            reverse("sales:payment_proof_list")
        )

        self.assertEqual(response.status_code, 200)

        displayed_ids = {
            proof.pk for proof in response.context["page_obj"]
        }

        self.assertEqual(displayed_ids, {self.proof1.pk})

    def test_store_owner_can_see_pending_proofs_across_stores(self):
        self.client.force_login(self.owner)

        response = self.client.get(
            reverse("sales:payment_proof_list")
        )

        self.assertEqual(response.status_code, 200)

        displayed_ids = {
            proof.pk for proof in response.context["page_obj"]
        }

        self.assertEqual(
            displayed_ids,
            {self.proof1.pk, self.proof2.pk},
        )

    def test_super_administrator_can_see_pending_proofs_across_stores(self):
        self.client.force_login(self.superuser)

        response = self.client.get(
            reverse("sales:payment_proof_list")
        )

        self.assertEqual(response.status_code, 200)

        displayed_ids = {
            proof.pk for proof in response.context["page_obj"]
        }

        self.assertEqual(
            displayed_ids,
            {self.proof1.pk, self.proof2.pk},
        )

    def test_cashier_cannot_access_payment_proof_queue(self):
        self.client.force_login(self.cashier)

        response = self.client.get(
            reverse("sales:payment_proof_list")
        )

        self.assertEqual(response.status_code, 403)

    def test_authorized_staff_without_store_cannot_see_all_proofs(self):
        permission = self.manager.user_permissions.model.objects.get(
            content_type__app_label="accounts",
            codename="verify_payment_proofs",
        )
        self.cashier.user_permissions.add(permission)

        self.client.force_login(self.cashier)

        response = self.client.get(
            reverse("sales:payment_proof_list")
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["page_obj"]), 0)

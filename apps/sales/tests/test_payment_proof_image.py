
import tempfile
import uuid
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings, tag
from django.urls import reverse

from apps.core.factories import make_store
from apps.core.testing import RoleTestCase
from apps.sales.models import Payment, PaymentProof


# Valid 1x1 transparent PNG.
PNG_CONTENT = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    b"\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\x0bIDAT\x08\xd7c\xf8\xcf\xc0"
    b"\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


# These role-based expectations apply only to the legacy routes.
@tag("legacy_sales")
@override_settings(ERP_STORE_SALES_READ_ENABLED=False)
class PaymentProofImageTests(RoleTestCase):

    def setUp(self):
        self.store1, _ = make_store(code="ONE")
        self.store2, _ = make_store(code="TWO")

        # Assign the manager to the first store.
        self.manager.store = self.store1
        self.manager.save(update_fields=["store"])

        # Isolate test images from the real private upload folder.
        self.storage = PaymentProof._meta.get_field("image").storage
        self.original_location = self.storage.location
        self.temp_storage = tempfile.TemporaryDirectory()
        self.storage.location = self.temp_storage.name

        self.proof1 = self.make_proof(self.store1)
        self.proof2 = self.make_proof(self.store2)

    def tearDown(self):
        self.storage.location = self.original_location
        self.temp_storage.cleanup()
        super().tearDown()

    def make_proof(self, store, status=PaymentProof.Status.PENDING):
        return PaymentProof.objects.create(
            store=store,
            uploaded_by=self.cashier,
            checkout_key=uuid.uuid4(),
            payment_key=uuid.uuid4(),
            image=SimpleUploadedFile(
                "test-proof.png",
                PNG_CONTENT,
                content_type="image/png",
            ),
            method=Payment.Method.GCASH,
            amount=Decimal("100.00"),
            status=status,
        )

    def image_url(self, proof):
        return reverse(
            "sales:payment_proof_image",
            kwargs={"pk": proof.pk},
        )

    def assert_image_response(self, response):
        try:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "image/png")

            content = b"".join(response.streaming_content)
            self.assertEqual(content, PNG_CONTENT)

        finally:
            file_to_stream = getattr(response, "file_to_stream", None)

            if file_to_stream is not None:
                file_to_stream.close()

            response.file_to_stream = None

    def test_manager_can_view_image_from_assigned_store(self):
        self.client.force_login(self.manager)

        response = self.client.get(self.image_url(self.proof1))

        self.assert_image_response(response)

    def test_manager_cannot_view_image_from_another_store(self):
        self.client.force_login(self.manager)

        response = self.client.get(self.image_url(self.proof2))

        self.assertEqual(response.status_code, 404)

    def test_store_owner_can_view_image_from_another_store(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.image_url(self.proof2))

        self.assert_image_response(response)

    def test_super_administrator_can_view_image_from_another_store(self):
        self.client.force_login(self.superuser)

        response = self.client.get(self.image_url(self.proof2))

        self.assert_image_response(response)

    def test_cashier_cannot_view_payment_proof_image(self):
        self.client.force_login(self.cashier)

        response = self.client.get(self.image_url(self.proof1))

        self.assertEqual(response.status_code, 403)

    def test_missing_proof_returns_404(self):
        self.client.force_login(self.manager)

        response = self.client.get(
            reverse(
                "sales:payment_proof_image",
                kwargs={"pk": 999999},
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_authorized_staff_without_store_cannot_view_image(self):
        permission = self.manager.user_permissions.model.objects.get(
            content_type__app_label="accounts",
            codename="verify_payment_proofs",
        )
        self.cashier.user_permissions.add(permission)

        self.client.force_login(self.cashier)

        response = self.client.get(self.image_url(self.proof1))

        self.assertEqual(response.status_code, 404)

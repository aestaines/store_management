from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings

from apps.stores.forms import (
    BusinessEntityForm,
    RegistrationDocumentUploadField,
    StoreForm,
)


class RegistrationDocumentUploadFieldTests(SimpleTestCase):
    def setUp(self):
        self.field = RegistrationDocumentUploadField(required=False)

    def test_accepts_pdf_with_pdf_signature(self):
        uploaded = SimpleUploadedFile(
            "bir-certificate.pdf",
            b"%PDF-1.7\nregistration evidence",
            content_type="application/pdf",
        )
        cleaned = self.field.clean(uploaded)
        self.assertEqual(cleaned.name, "bir-certificate.pdf")

    def test_rejects_unsupported_extension(self):
        uploaded = SimpleUploadedFile("evidence.exe", b"MZ executable")
        with self.assertRaises(ValidationError):
            self.field.clean(uploaded)

    def test_rejects_pdf_extension_without_pdf_signature(self):
        uploaded = SimpleUploadedFile("fake.pdf", b"not a PDF")
        with self.assertRaises(ValidationError):
            self.field.clean(uploaded)

    def test_rejects_image_extension_with_mismatched_content(self):
        uploaded = SimpleUploadedFile("fake.png", b"%PDF-1.7\nnot a png")
        with self.assertRaises(ValidationError):
            self.field.clean(uploaded)

    @override_settings(UPLOAD_MAX_BYTES=5)
    def test_rejects_file_above_configured_size_limit(self):
        uploaded = SimpleUploadedFile("large.pdf", b"%PDF-1.7")
        with self.assertRaises(ValidationError):
            self.field.clean(uploaded)

    def test_upload_is_optional(self):
        self.assertIsNone(self.field.clean(None))

    def test_upload_field_is_available_on_both_registration_forms(self):
        self.assertIn("registration_document_file", BusinessEntityForm().fields)
        self.assertIn("registration_document_file", StoreForm().fields)

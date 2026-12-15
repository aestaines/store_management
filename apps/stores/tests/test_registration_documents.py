from types import SimpleNamespace

from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.stores.models import (
    BusinessEntity,
    RegistrationDocument,
    Store,
    registration_document_upload_to,
)


class RegistrationDocumentModelTests(TestCase):
    def setUp(self):
        self.entity = BusinessEntity.objects.create(
            code="ENTITY-1",
            registered_name="Example Retail Corporation",
        )
        self.store = Store.objects.create(
            name="Main Branch",
            code="BRANCH-1",
            business_entity=self.entity,
        )

    def test_document_can_belong_to_a_business_entity(self):
        document = RegistrationDocument.objects.create(
            business_entity=self.entity,
            file="business-entities/1/example.pdf",
        )

        self.assertEqual(document.business_entity, self.entity)
        self.assertIsNone(document.store_id)
        self.assertEqual(self.entity.registration_document, document)

    def test_document_can_belong_to_a_store(self):
        document = RegistrationDocument.objects.create(
            store=self.store,
            file="stores/1/example.pdf",
        )

        self.assertEqual(document.store, self.store)
        self.assertIsNone(document.business_entity_id)
        self.assertEqual(self.store.registration_document, document)

    def test_document_must_belong_to_exactly_one_owner(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            RegistrationDocument.objects.create(
                file="invalid/no-owner.pdf",
            )

        with self.assertRaises(IntegrityError), transaction.atomic():
            RegistrationDocument.objects.create(
                business_entity=self.entity,
                store=self.store,
                file="invalid/two-owners.pdf",
            )

    def test_each_owner_can_have_only_one_registration_document(self):
        RegistrationDocument.objects.create(
            business_entity=self.entity,
            file="business-entities/1/first.pdf",
        )

        with self.assertRaises(IntegrityError), transaction.atomic():
            RegistrationDocument.objects.create(
                business_entity=self.entity,
                file="business-entities/1/second.pdf",
            )

    def test_private_storage_does_not_expose_a_public_url(self):
        document = RegistrationDocument(
            business_entity=self.entity,
            file="business-entities/1/example.pdf",
        )

        with self.assertRaisesMessage(
            ValueError,
            "Private registration documents cannot be accessed through a public URL.",
        ):
            document.file.storage.url(document.file.name)

    def test_upload_path_is_scoped_and_uses_a_random_storage_name(self):
        instance = SimpleNamespace(business_entity_id=self.entity.pk, store_id=None)

        first = registration_document_upload_to(instance, "BIR-Certificate.PDF")
        second = registration_document_upload_to(instance, "BIR-Certificate.PDF")

        self.assertTrue(first.startswith(f"business-entities/{self.entity.pk}/"))
        self.assertTrue(first.endswith(".pdf"))
        self.assertNotEqual(first, second)

        branch_instance = SimpleNamespace(business_entity_id=None, store_id=self.store.pk)
        branch_path = registration_document_upload_to(branch_instance, "permit.png")
        self.assertTrue(branch_path.startswith(f"stores/{self.store.pk}/"))

from django.db import models
from django.test import SimpleTestCase

from apps.customers.models import Customer
from apps.stores.models import BusinessEntity
from apps.suppliers.models import Supplier


class PartyTenantOwnershipTests(SimpleTestCase):
    def test_relationship_contracts(self):
        for model in (Supplier, Customer):
            with self.subTest(model=model):
                field = model._meta.get_field("business_entity")
                self.assertIs(field.remote_field.model, BusinessEntity)
                self.assertIs(field.remote_field.on_delete, models.PROTECT)
                self.assertTrue(field.null)

    def test_explicit_assignment(self):
        business = BusinessEntity(pk=42)
        for model in (Supplier, Customer):
            with self.subTest(model=model):
                self.assertEqual(model(business_entity=business).business_entity_id, 42)

    def test_legacy_unassigned_records(self):
        for model in (Supplier, Customer):
            with self.subTest(model=model):
                self.assertIsNone(model().business_entity_id)

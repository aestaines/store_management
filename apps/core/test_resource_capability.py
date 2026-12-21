from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from .models import CapabilityAction, ModuleResource, RegisteredModule, ResourceCapability


class ResourceCapabilityTests(TestCase):
    def setUp(self):
        module = RegisteredModule.objects.create(key="test.retail.catalog", plugin="test.retail", definition={})
        self.products = ModuleResource.objects.create(module=module, code="products", name="Products")
        self.variants = ModuleResource.objects.create(module=module, code="variants", name="Variants")
        self.view = CapabilityAction.objects.create(code="view", name="View")
        self.edit = CapabilityAction.objects.create(code="update", name="Update")
        self.mapping = ResourceCapability.objects.create(resource=self.products, action=self.view)

    def test_registration_and_reuse(self):
        self.assertTrue(self.mapping.is_active)
        ResourceCapability.objects.create(resource=self.products, action=self.edit)
        ResourceCapability.objects.create(resource=self.variants, action=self.view)
        self.assertEqual(self.products.capabilities.count(), 2)
        self.assertEqual(self.view.resource_capabilities.count(), 2)
        self.assertEqual(ResourceCapability._meta.default_permissions, ())

    def test_duplicate_rejected_even_if_inactive(self):
        self.mapping.is_active = False
        self.mapping.save()
        with self.assertRaises(ValidationError):
            ResourceCapability.objects.create(resource=self.products, action=self.view)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ResourceCapability.objects.bulk_create([
                ResourceCapability(resource=self.products, action=self.view),
            ])

    def test_referenced_objects_are_protected(self):
        for obj in (self.products, self.view):
            with self.subTest(obj=obj), self.assertRaises(ProtectedError):
                obj.delete()

    def test_identity_is_immutable(self):
        for field, value in (("resource", self.variants), ("action", self.edit)):
            self.mapping.refresh_from_db()
            setattr(self.mapping, field, value)
            with self.subTest(field=field), self.assertRaises(ValidationError):
                self.mapping.save()
        self.mapping.refresh_from_db()
        self.assertEqual(self.mapping.resource_id, self.products.pk)
        self.assertEqual(self.mapping.action_id, self.view.pk)

    def test_status_can_change_without_changing_dictionary(self):
        for active in (False, True):
            self.mapping.is_active = active
            self.mapping.save(update_fields=["is_active"])
            self.mapping.refresh_from_db()
            self.assertEqual(self.mapping.is_active, active)
        self.products.refresh_from_db()
        self.view.refresh_from_db()
        self.assertTrue(self.products.is_active)
        self.assertTrue(self.view.is_active)

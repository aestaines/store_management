from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from .models import CapabilityAction, ModuleResource


class CapabilityActionTests(TestCase):
    def test_action_requires_no_resource_and_creates_no_grants(self):
        before = ModuleResource.objects.count()
        action = CapabilityAction.objects.create(code="view_cost", name="View cost")
        self.assertTrue(action.is_active)
        self.assertEqual(action.sort_order, 0)
        self.assertEqual(str(action), "View cost")
        self.assertEqual(ModuleResource.objects.count(), before)
        self.assertEqual(CapabilityAction._meta.default_permissions, ())

    def test_invalid_codes(self):
        for code in ("", "View", "4print", "view cost", "products.view", "edit-price", "view\n", "a" * 81):
            with self.subTest(code=code), self.assertRaises(ValidationError):
                CapabilityAction.objects.create(code=code, name="Invalid action")

    def test_duplicate_codes_and_empty_codes_are_rejected_by_database(self):
        CapabilityAction.objects.create(code="update", name="Edit", is_active=False)
        with self.assertRaises(ValidationError):
            CapabilityAction.objects.create(code="update", name="Modify")
        for code in ("update", ""):
            with self.subTest(code=code), self.assertRaises(IntegrityError), transaction.atomic():
                CapabilityAction.objects.bulk_create([CapabilityAction(code=code, name="Invalid")])

    def test_code_stays_fixed_while_metadata_changes(self):
        action = CapabilityAction.objects.create(code="export", name="Export")
        action.code = "import"
        with self.assertRaises(ValidationError):
            action.save(update_fields=["code"])
        action.refresh_from_db()
        self.assertEqual(action.code, "export")
        action.name = "Download report"
        action.description = "Export permitted rows."
        action.sort_order = 20
        action.is_active = False
        action.save()
        action.refresh_from_db()
        self.assertEqual((action.name, action.description, action.sort_order, action.is_active),
                         ("Download report", "Export permitted rows.", 20, False))

    def test_actions_sort_by_priority_then_code(self):
        for code, order in (("print", 2), ("export", 2), ("view", 1)):
            CapabilityAction.objects.create(code=code, name=code.title(), sort_order=order)
        self.assertEqual(list(CapabilityAction.objects.values_list("code", flat=True)),
                         ["view", "export", "print"])

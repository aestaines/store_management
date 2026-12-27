from django.test import TestCase

from .forms import POSTerminalForm
from .models import POSTerminal, Store


class PrinterSettingsTests(TestCase):
    def setUp(self):
        self.store = Store.objects.create(code="PRINT", name="Print tests")
        self.data = {"store": self.store.pk, "name": "Counter", "code": "ONE", "is_active": "on"}

    def test_terminal_settings_persist_independently(self):
        other = POSTerminal.objects.create(store=self.store, code="TWO", name="Backup")
        form = POSTerminalForm({**self.data, "printer_label": "Epson", "receipt_format": "a4_80",
                                "receipt_copies": "2", "receipt_preview": "on"})
        self.assertTrue(form.is_valid(), form.errors)
        terminal = form.save()
        terminal.refresh_from_db()
        self.assertEqual(terminal.printer_settings(), {
            "printer_label": "Epson", "receipt_format": "a4_80", "receipt_copies": 2,
            "receipt_preview": True, "auto_print": False, "simulate_drawer": False,
        })
        self.assertTrue(other.auto_print)
        self.assertEqual(other.receipt_format, "roll80")
        legacy = POSTerminalForm(self.data, instance=terminal)
        self.assertTrue(legacy.is_valid(), legacy.errors)
        self.assertEqual(legacy.save().receipt_format, "a4_80")

    def test_reject_unknown_format_and_excessive_copies(self):
        form = POSTerminalForm({**self.data, "receipt_format": "custom", "receipt_copies": "12"})
        self.assertIn("receipt_format", form.errors)
        self.assertIn("receipt_copies", form.errors)

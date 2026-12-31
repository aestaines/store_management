from django.test import TestCase

from django.urls import reverse

from apps.core.testing import RoleTestCase
from .forms import POSTerminalForm
from .models import POSTerminal, Printer, Store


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


class PrinterRegistryTests(RoleTestCase):
    def setUp(self):
        super().setUp()
        self.branch = Store.objects.create(name="Coffee", code="PR01")
        self.till = POSTerminal.objects.create(name="Front", code="A", store=self.branch)
        self.client.force_login(self.superuser)
        self.url = reverse("stores:printer_create")
        self.data = dict(store=self.branch.pk, terminal=self.till.pk, name="Front USB", purpose="receipt",
                         connection="usb", receipt_format="roll57", is_active="on")

    def test_assign_edit_and_release(self):
        self.assertContains(self.client.get(self.url), "Register printer")
        listing = reverse("stores:settings") + "?tab=printers"
        self.assertRedirects(self.client.post(self.url, self.data), listing)
        self.assertContains(self.client.get(listing + "&q=Front"), "Front USB")
        self.assertEqual(self.till.printer_settings()["receipt_format"], "roll57")
        self.assertEqual(self.till.printer_settings()["printer_label"], "Front USB")
        edit = reverse("stores:printer_edit", args=[Printer.objects.get().pk])
        self.assertRedirects(self.client.post(edit, dict(self.data, receipt_format="roll80")), listing)
        self.assertEqual(self.till.printer_settings()["receipt_format"], "roll80")
        self.assertRedirects(self.client.post(edit, dict(self.data, terminal="", is_active="")), listing)
        self.assertEqual(self.till.printer_settings()["printer_label"], "")

    def test_branch_and_assignment_constraints(self):
        other = Store.objects.create(name="Other", code="PR02")
        response = self.client.post(self.url, dict(self.data, store=other.pk))
        self.assertContains(response, "Choose a terminal at this branch")
        self.assertFalse(Printer.objects.exists())
        self.client.post(self.url, self.data)
        self.client.post(self.url, dict(self.data, name="Duplicate"))
        self.assertEqual(Printer.objects.count(), 1)
        self.client.post(self.url, dict(self.data, name="Bar", purpose="kitchen"))
        self.assertEqual(Printer.objects.count(), 2)
        self.assertEqual(self.till.printer_settings()["printer_label"], "Front USB")

    def test_drawer_requires_assigned_active_receipt_roll(self):
        for invalid in (dict(purpose="kitchen"), dict(receipt_format="a4_58"),
                        dict(terminal=""), dict(drawer_pin=3)):
            data = dict(self.data, drawer_pin=2)
            data.update(invalid)
            self.client.post(self.url, data)
            self.assertFalse(Printer.objects.exists())
        self.client.post(self.url, dict(self.data, drawer_pin=5))
        self.assertEqual(self.till.printer_settings()["drawer_pin"], 5)

    def test_cashier_denied(self):
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.post(self.url, self.data).status_code, 403)
        self.assertFalse(Printer.objects.exists())

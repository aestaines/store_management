from io import StringIO

from django.core.management import call_command, CommandError
from django.test import TestCase

from apps.core.models import RegisteredModule, RegisteredPage, PageRoute


class ActivatePagePilotTests(TestCase):
    def setUp(self):
        self.module = RegisteredModule.objects.create(
            key="aes.platform.dashboard", plugin="aes.platform",
            definition={}, available=True, enabled=True)
        self.page = RegisteredPage.objects.create(
            key="dashboard.home", module=self.module, label="Dashboard", is_active=False)
        self.route = PageRoute.objects.create(page=self.page, route_name="dashboard:index")

    def test_preview_apply_and_repeat(self):
        output = StringIO()
        call_command("activate_page_pilot", stdout=output)
        self.assertIn("Would activate", output.getvalue())
        self.page.refresh_from_db()
        self.assertFalse(self.page.is_active)
        call_command("activate_page_pilot", "--apply", stdout=output)
        self.page.refresh_from_db()
        self.assertTrue(self.page.is_active)
        call_command("activate_page_pilot", "--apply", stdout=output)
        self.assertIn("already active", output.getvalue())

    def test_disabled_module_rejected(self):
        self.module.enabled = False
        self.module.save(update_fields=["enabled"])
        with self.assertRaises(CommandError):
            call_command("activate_page_pilot", "--apply")
        self.page.refresh_from_db()
        self.assertFalse(self.page.is_active)

    def test_missing_or_extra_routes_rejected(self):
        self.route.delete()
        with self.assertRaises(CommandError):
            call_command("activate_page_pilot", "--apply")
        PageRoute.objects.create(page=self.page, route_name="dashboard:index")
        PageRoute.objects.create(page=self.page, route_name="sales:pos")
        with self.assertRaises(CommandError):
            call_command("activate_page_pilot", "--apply")
        self.page.refresh_from_db()
        self.assertFalse(self.page.is_active)

    def test_activation_audit_only_on_change(self):
        from apps.audit_logs.models import AuditLog
        entries = AuditLog.objects.filter(record_type="RegisteredPage", record_id=self.page.pk)
        call_command("activate_page_pilot")
        self.assertFalse(entries.exists())
        call_command("activate_page_pilot", "--apply")
        entry = entries.get()
        self.assertEqual(entry.action, AuditLog.Action.CONFIG)
        self.assertEqual(entry.old_values, {"is_active": False})
        self.assertEqual(entry.new_values, {"is_active": True})
        self.assertIsNone(entry.user_id)
        call_command("activate_page_pilot", "--apply")
        self.assertEqual(entries.count(), 1)

    def test_audit_failure_rolls_back_activation(self):
        from unittest.mock import patch
        with patch("apps.core.management.commands.activate_page_pilot.AuditLog.objects.create",
                   side_effect=RuntimeError("Audit unavailable")):
            with self.assertRaises(RuntimeError):
                call_command("activate_page_pilot", "--apply")
        self.page.refresh_from_db()
        self.assertFalse(self.page.is_active)

import json
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command, CommandError
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import User, UserStoreAssignment
from apps.audit_logs.models import AuditLog
from apps.stores.models import BusinessEntity, POSTerminal, Store, Warehouse
from apps.core.entitlements import module_status
from apps.core.models import BusinessSubscription, RegisteredModule, SubscriptionPlan
from apps.core.registry import synchronize


POS = "aes.retail.pos"
ORG = "aes.platform.organization"
CATALOG = "aes.retail.catalog"
MODULES = [POS, CATALOG, "aes.retail.sales", "aes.retail.inventory", ORG]


class EntitlementTests(TestCase):
    def setUp(self):
        synchronize(dry_run=False)
        self.a = BusinessEntity.objects.create(code="ONE", registered_name="One")
        self.b = BusinessEntity.objects.create(code="TWO", registered_name="Two")

    def enroll(self, business=None, modules=None, version=1, apply=True):
        output = StringIO()
        call_command("provision_subscription", business=(business or self.a).pk, plan="example",
                     revision=version, module=modules or MODULES, compatibility=True,
                     apply=apply, stdout=output)
        return output.getvalue()

    def status(self, key=ORG, **kwargs):
        return module_status(business_id=self.a.pk, key=key, **kwargs)

    def test_preview_then_audited_idempotent_compatibility(self):
        self.assertIn("Preview", self.enroll(apply=False))
        self.assertFalse(SubscriptionPlan.objects.exists())
        self.assertFalse(self.status().entitled)
        self.enroll()
        self.assertIn("Already enrolled", self.enroll())
        self.assertTrue(BusinessSubscription.objects.get().compatibility)
        self.assertEqual(AuditLog.objects.filter(module="core", username="provision_subscription").count(), 1)
        self.assertTrue(self.status().ready)
        self.assertFalse(module_status(business_id=self.b.pk, key=ORG).entitled)
        self.assertFalse(self.status("aes.retail.expenses").entitled)
        self.assertFalse(self.status("unknown").entitled)

    def test_rejects_missing_dependencies_unknown_keys_and_platform_users(self):
        for key in (POS, "invalid", "aes.platform.users"):
            with self.assertRaises(CommandError):
                self.enroll(modules=[key])
        self.assertFalse(BusinessSubscription.objects.exists())

    def test_conflicts_roll_back_and_revision_isolation(self):
        self.enroll()
        with self.assertRaises(CommandError):
            self.enroll(self.b, [ORG])
        with self.assertRaises(CommandError):
            self.enroll(modules=[ORG], version=2)
        self.assertEqual(SubscriptionPlan.objects.count(), 1)
        self.enroll(self.b, [ORG], version=2)
        self.assertFalse(module_status(business_id=self.b.pk, key=POS).entitled)
        self.assertTrue(self.status(POS).entitled)

    def test_subscription_window_includes_start_excludes_end(self):
        self.enroll()
        sub = BusinessSubscription.objects.get()
        sub.ends_at = sub.starts_at + timedelta(days=1)
        sub.save()
        with patch("apps.core.entitlements.timezone.now", return_value=sub.starts_at) as clock:
            self.assertTrue(self.status().ready)
            clock.return_value -= timedelta(seconds=1)
            self.assertEqual(self.status().reason, "outside_term")
            clock.return_value = sub.ends_at
            self.assertEqual(self.status().reason, "outside_term")

    def test_inactive_business_plan_and_subscription(self):
        self.enroll()
        for row in (self.a, SubscriptionPlan.objects.get(), BusinessSubscription.objects.get()):
            row.is_active = False
            row.save(update_fields=["is_active"])
            self.assertFalse(self.status().entitled)
            row.is_active = True
            row.save(update_fields=["is_active"])

    def test_dependency_suspend_is_tenant_specific_and_reversible(self):
        self.enroll()
        self.enroll(self.b)
        sub = BusinessSubscription.objects.get(business=self.a)
        sub.suspended_modules.add(CATALOG)
        self.assertEqual(self.status(POS).reason, "suspended")
        self.assertTrue(module_status(business_id=self.b.pk, key=POS).entitled)
        self.assertTrue(self.status().ready)
        sub.suspended_modules.remove(CATALOG)
        self.assertTrue(self.status(POS).entitled)

    def test_unavailable_or_altered_dependency_denies_pos(self):
        self.enroll()
        rows = RegisteredModule.objects.filter(pk=CATALOG)
        rows.update(available=False)
        self.assertEqual(self.status(POS).reason, "unavailable")
        rows.update(available=True, definition={})
        self.assertEqual(self.status(POS).reason, "unavailable")

    def test_pos_setup_is_scoped_to_one_branch_and_operator(self):
        self.enroll()
        branch = Store.objects.create(name="One", code="A", business_entity=self.a)
        other = Store.objects.create(name="Two", code="B", business_entity=self.b)
        self.assertEqual(self.status(POS, branch_id=other.pk).missing, ("branch",))
        user = User.objects.create_user(username="staff", email="staff@example.test", store=branch)
        context = dict(branch_id=branch.pk, operator_id=user.pk)
        self.assertEqual(self.status(POS, **context).missing, ("warehouse", "primary_branch", "terminal"))
        location = Warehouse.objects.create(name="Floor", code="W", store=branch)
        POSTerminal.objects.create(name="Terminal", code="T", store=branch)
        assignment = UserStoreAssignment.objects.create(user=user, store=branch)
        self.assertEqual(self.status(POS, **context).missing, ("default_warehouse",))
        location.is_default = True
        location.save()
        self.assertTrue(self.status(POS, **context).ready)
        assignment.is_active = False
        assignment.save()
        self.assertEqual(self.status(POS, **context).missing, ("primary_branch",))

    def test_operator_commands_preview_apply_resume_and_diagnostics(self):
        self.enroll()
        def change(operation, apply):
            call_command("set_module_availability", business=self.a.pk, module=CATALOG,
                         operation=operation, reason="Scheduled maintenance", apply=apply, stdout=StringIO())

        change("suspend", False)
        self.assertTrue(self.status(POS).entitled)
        change("suspend", True)
        change("suspend", True)
        output = StringIO()
        call_command("module_readiness", business=self.a.pk, module=POS, stdout=output)
        self.assertEqual(json.loads(output.getvalue())["reason"], "suspended")
        change("resume", True)
        self.assertTrue(self.status(POS).entitled)
        self.assertEqual(AuditLog.objects.filter(username="set_module_availability").count(), 2)

    def test_audit_failure_rolls_back_enrollment(self):
        with patch("apps.core.management.commands.provision_subscription.record", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.enroll()
        self.assertFalse(SubscriptionPlan.objects.exists())
        self.assertFalse(BusinessSubscription.objects.exists())

    def test_protected_help_cannot_be_suspended(self):
        self.enroll(modules=["aes.platform.help"])
        with self.assertRaises(CommandError):
            call_command("set_module_availability", business=self.a.pk, module="aes.platform.help",
                         operation="suspend", reason="test", apply=True, stdout=StringIO())
        self.assertTrue(self.status("aes.platform.help").ready)

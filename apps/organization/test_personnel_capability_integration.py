from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.audit_logs.models import AuditLog
from apps.core import test_action_authorization as fixtures
from apps.core.entitlements import (
    deployment_catalog,
    required_modules,
)
from apps.core.models import (
    BusinessSubscription,
    SubscriptionPlan,
)
from apps.core.registry import synchronize
from apps.organization.personnel_capability_assignments import (
    editable_capabilities,
    replace_personnel_capability_overrides,
)


class PersonnelCapabilityIntegrationTests(TestCase):

    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.ActionAuthorizationTests.setUp(self)

        synchronize(dry_run=False)

        catalog = deployment_catalog()
        dependencies = required_modules(self.MODULE, catalog)

        self.assertIsNotNone(
            dependencies,
            "Inventory must have a valid deployment contract.",
        )

        self.plan = SubscriptionPlan.objects.create(
            code="capability-integration",
            version=1,
            display_name="Capability Integration",
            is_active=True,
        )

        self.plan.modules.set(sorted(dependencies))

        self.subscription = BusinessSubscription.objects.create(
            business=self.business,
            plan=self.plan,
            starts_at=timezone.now() - timedelta(days=1),
            ends_at=timezone.now() + timedelta(days=30),
            is_active=True,
        )

        self.capability_id = self.capability.pk

    def current(self):
        return dict(
            self.member.capability_overrides.values_list(
                "capability_id",
                "decision",
            )
        )

    def editable(self):
        return editable_capabilities(self.business.pk)

    def replace(self, requested, **kwargs):
        editable = self.editable()

        arguments = {
            "actor": self.owner,
            "business_id": self.business.pk,
            "membership_id": self.member.pk,
            "overrides": requested,
            "expected_editable": editable,
            "expected_overrides": {
                key: value
                for key, value in self.current().items()
                if key in editable
            },
        }

        arguments.update(kwargs)

        return replace_personnel_capability_overrides(
            **arguments,
        )

    def audit_entries(self):
        return AuditLog.objects.filter(
            action=AuditLog.Action.PERMISSION_CHANGE,
            module="organization",
            record_type=self.member._meta.label,
            record_id=str(self.member.pk),
            message="Personnel capability exceptions replaced.",
        )

    def assert_capability_unavailable(self):
        self.assertNotIn(
            self.capability_id,
            self.editable(),
        )

        with self.assertRaises(PermissionDenied):
            self.replace({
                self.capability_id: "allow",
            })

        self.assertEqual(self.current(), {})

    def test_active_subscription_allows_configuration(self):
        self.assertIn(
            self.capability_id,
            self.editable(),
        )

        self.replace({
            self.capability_id: "allow",
        })

        self.assertEqual(
            self.current(),
            {self.capability_id: "allow"},
        )

    def test_no_subscription_denies_configuration(self):
        self.subscription.delete()

        self.assert_capability_unavailable()

    def test_paused_subscription_denies_configuration(self):
        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        self.assert_capability_unavailable()

    def test_inactive_plan_denies_configuration(self):
        self.plan.is_active = False
        self.plan.save(update_fields=["is_active"])

        self.assert_capability_unavailable()

    def test_expired_subscription_denies_configuration(self):
        self.subscription.starts_at = (
            timezone.now() - timedelta(days=30)
        )
        self.subscription.ends_at = (
            timezone.now() - timedelta(days=1)
        )

        self.subscription.save(
            update_fields=["starts_at", "ends_at"],
        )

        self.assert_capability_unavailable()

    def test_future_subscription_denies_configuration(self):
        self.subscription.starts_at = (
            timezone.now() + timedelta(days=1)
        )

        self.subscription.save(
            update_fields=["starts_at"],
        )

        self.assert_capability_unavailable()

    def test_module_outside_plan_denies_configuration(self):
        self.plan.modules.remove(self.MODULE)

        self.assert_capability_unavailable()

    def test_suspended_module_denies_configuration(self):
        self.subscription.suspended_modules.add(
            self.MODULE,
        )

        self.assert_capability_unavailable()

    def test_other_business_subscription_is_not_inherited(self):
        self.subscription.business = self.other
        self.subscription.save(update_fields=["business"])

        self.assert_capability_unavailable()

    def test_untrusted_module_definition_denies_configuration(self):
        type(self.module).objects.filter(
            pk=self.MODULE,
        ).update(definition={})

        self.assert_capability_unavailable()

    def test_subscription_pause_preserves_existing_override(self):
        self.replace({
            self.capability_id: "deny",
        })

        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        self.assertNotIn(
            self.capability_id,
            self.editable(),
        )

        self.replace({})

        self.assertEqual(
            self.current(),
            {self.capability_id: "deny"},
        )

    def test_subscription_resume_restores_editability(self):
        self.replace({
            self.capability_id: "deny",
        })

        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        self.assertNotIn(
            self.capability_id,
            self.editable(),
        )

        self.subscription.is_active = True
        self.subscription.save(update_fields=["is_active"])

        self.assertIn(
            self.capability_id,
            self.editable(),
        )

        self.assertEqual(
            self.current(),
            {self.capability_id: "deny"},
        )

    def test_subscription_change_invalidates_review(self):
        previous_editable = self.editable()

        self.assertIn(
            self.capability_id,
            previous_editable,
        )

        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        with self.assertRaises(ValidationError):
            self.replace(
                {},
                expected_editable=previous_editable,
            )

    def test_audit_records_owner_and_target(self):
        self.replace({
            self.capability_id: "allow",
        })

        entry = self.audit_entries().get()

        self.assertEqual(entry.user_id, self.owner.pk)
        self.assertEqual(entry.username, self.owner.username)
        self.assertEqual(entry.record_id, str(self.member.pk))

        self.assertEqual(
            entry.new_values["business_entity_id"],
            self.business.pk,
        )

    def test_audit_records_previous_and_new_decisions(self):
        self.replace({
            self.capability_id: "allow",
        })

        self.replace({
            self.capability_id: "deny",
        })

        entry = self.audit_entries().latest("pk")
        key = str(self.capability_id)

        self.assertEqual(
            entry.old_values["capability_overrides"],
            {key: "allow"},
        )

        self.assertEqual(
            entry.new_values["capability_overrides"],
            {key: "deny"},
        )

    def test_audit_records_reset_to_inherit(self):
        self.replace({
            self.capability_id: "deny",
        })

        self.replace({})

        entry = self.audit_entries().latest("pk")

        self.assertEqual(
            entry.old_values["capability_overrides"],
            {str(self.capability_id): "deny"},
        )

        self.assertEqual(
            entry.new_values["capability_overrides"],
            {},
        )

    def test_unchanged_configuration_does_not_duplicate_audit(self):
        self.replace({
            self.capability_id: "allow",
        })

        before = self.audit_entries().count()

        self.replace({
            self.capability_id: "allow",
        })

        self.assertEqual(
            self.audit_entries().count(),
            before,
        )

    def test_rejected_configuration_does_not_create_audit(self):
        before = self.audit_entries().count()

        with self.assertRaises(PermissionDenied):
            self.replace(
                {self.capability_id: "allow"},
                actor=self.staff,
            )

        self.assertEqual(
            self.audit_entries().count(),
            before,
        )

        self.assertEqual(self.current(), {})

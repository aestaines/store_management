from apps.accounts.models import (
    PersonnelPermissionOverride,
    User,
)
from apps.core import test_action_authorization as fixtures
from apps.core.entitlements import ModuleStatus
from apps.organization.models import PersonnelCapabilityOverride


class RuntimeCapabilityOverrideTests(
    fixtures.ActionAuthorizationTests
):

    def override(self, capability=None, decision="allow"):
        return PersonnelCapabilityOverride.objects.create(
            membership=self.member,
            capability=capability or self.capability,
            decision=decision,
        )

    def test_runtime_inherits_position_grant(self):
        decision = self.resolve()
        self.assertTrue(decision.granted)
        self.assertEqual(
            decision.reason,
            "position_action_grant",
        )

    def test_runtime_individual_allow_without_position_grant(self):
        self.override(self.adjust, "allow")

        decision = self.resolve(action_code="adjust")

        self.assertTrue(decision.granted)
        self.assertEqual(
            decision.reason,
            "individual_action_allow",
        )

    def test_runtime_individual_deny_overrides_position(self):
        self.override(decision="deny")

        decision = self.resolve()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "individual_action_deny",
        )

    def test_runtime_removing_deny_restores_inheritance(self):
        override = self.override(decision="deny")

        self.assertFalse(self.resolve().granted)

        override.delete()

        self.assertTrue(self.resolve().granted)

    def test_runtime_removing_allow_revokes_exception(self):
        override = self.override(self.adjust, "allow")

        self.assertTrue(
            self.resolve(action_code="adjust").granted
        )

        override.delete()

        self.assertFalse(
            self.resolve(action_code="adjust").granted
        )

    def test_runtime_changes_are_immediately_visible(self):
        override = self.override(self.adjust, "allow")

        self.assertTrue(
            self.resolve(action_code="adjust").granted
        )

        override.decision = "deny"
        override.save()

        self.assertFalse(
            self.resolve(action_code="adjust").granted
        )

    def test_runtime_unrelated_allow_does_not_grant(self):
        self.override(decision="allow")

        self.assertFalse(
            self.resolve(action_code="adjust").granted
        )

    def test_runtime_unrelated_deny_preserves_grant(self):
        self.override(self.adjust, "deny")

        self.assertTrue(self.resolve().granted)

    def test_runtime_allow_cannot_bypass_subscription(self):
        self.override(self.adjust, "allow")

        self.status.return_value = ModuleStatus(
            False,
            "outside_plan",
        )

        self.assertFalse(
            self.resolve(action_code="adjust").granted
        )

    def test_runtime_allow_cannot_bypass_setup(self):
        self.override(self.adjust, "allow")

        self.status.return_value = ModuleStatus(
            True,
            "setup",
            ("warehouse",),
        )

        self.assertFalse(
            self.resolve(action_code="adjust").granted
        )

    def test_runtime_allow_cannot_bypass_inactive_capability(self):
        self.override(self.adjust, "allow")

        self.adjust.is_active = False
        self.adjust.save()

        self.assertFalse(
            self.resolve(action_code="adjust").granted
        )

    def test_runtime_allow_cannot_bypass_branch_assignment(self):
        self.override(self.adjust, "allow")

        self.assignment.is_active = False
        self.assignment.save(update_fields=["is_active"])

        self.assertFalse(
            self.resolve(action_code="adjust").granted
        )

    def test_runtime_allow_cannot_bypass_business_scope(self):
        self.override(self.adjust, "allow")

        self.assertFalse(
            self.resolve(
                business_id=self.other.pk,
                branch_id=self.other_branch.pk,
                action_code="adjust",
            ).granted
        )

    def test_runtime_allow_cannot_bypass_inactive_account(self):
        self.override(self.adjust, "allow")

        User.objects.filter(pk=self.staff.pk).update(
            is_active=False,
        )

        self.assertFalse(
            self.resolve(action_code="adjust").granted
        )

    def test_runtime_legacy_deny_remains_protected(self):
        self.override(decision="allow")

        PersonnelPermissionOverride.objects.create(
            membership=self.member,
            code="view_inventory",
            decision="deny",
        )

        decision = self.resolve()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "individual_overrides_require_review",
        )

    def test_runtime_legacy_allow_requires_review(self):
        self.override(self.adjust, "allow")

        PersonnelPermissionOverride.objects.create(
            membership=self.member,
            code="manage_inventory",
            decision="allow",
        )

        self.assertFalse(
            self.resolve(action_code="adjust").granted
        )

    def test_runtime_personnel_deny_does_not_affect_owner(self):
        self.override(decision="deny")

        self.assertFalse(self.resolve().granted)

        self.assertTrue(
            self.resolve(actor=self.owner).granted
        )

    def test_runtime_personnel_allow_does_not_affect_platform(self):
        self.override(decision="allow")

        self.assertFalse(
            self.resolve(actor=self.platform).granted
        )

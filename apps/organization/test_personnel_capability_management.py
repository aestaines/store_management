from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.entitlements import ModuleStatus
from apps.core.test_action_authorization import ActionAuthorizationTests
from apps.organization.models import (
    JobPositionCapability,
    PersonnelCapabilityOverride,
    PersonnelPositionAssignment,
)
from apps.organization.personnel_capability_assignments import (
    editable_capabilities,
    replace_personnel_capability_overrides,
)


SERVICE = "apps.organization.personnel_capability_assignments"


class PersonnelCapabilityManagementTests(ActionAuthorizationTests):

    def setUp(self):
        super().setUp()

        appointment = PersonnelPositionAssignment.objects.get(
            ended_at__isnull=True,
        )

        self.member = appointment.membership
        self.target_business = self.member.business_entity
        self.target_owner = self.target_business.primary_owner

        self.target_capability = JobPositionCapability.objects.get(
            position=appointment.position,
        ).capability

        self.capability_id = self.target_capability.pk

        snapshot_patch = patch(
            f"{SERVICE}.subscription_snapshot",
            return_value={},
        )

        status_patch = patch(
            f"{SERVICE}.module_status",
            return_value=ModuleStatus(True, "ready"),
        )

        snapshot_patch.start()
        self.status_mock = status_patch.start()

        self.addCleanup(snapshot_patch.stop)
        self.addCleanup(status_patch.stop)

    def current(self):
        return dict(
            self.member.capability_overrides.values_list(
                "capability_id",
                "decision",
            )
        )

    def replace(self, requested, **kwargs):
        editable = editable_capabilities(
            self.target_business.pk,
        )

        arguments = {
            "actor": self.target_owner,
            "business_id": self.target_business.pk,
            "membership_id": self.member.pk,
            "overrides": requested,
            "expected_overrides": {
                key: value
                for key, value in self.current().items()
                if key in editable
            },
            "expected_editable": editable,
        }

        arguments.update(kwargs)

        return replace_personnel_capability_overrides(
            **arguments,
        )

    def test_management_owner_can_allow(self):
        self.replace({self.capability_id: "allow"})

        self.assertEqual(
            self.current(),
            {self.capability_id: "allow"},
        )

    def test_management_owner_can_deny(self):
        self.replace({self.capability_id: "deny"})

        self.assertEqual(
            self.current(),
            {self.capability_id: "deny"},
        )

    def test_management_owner_can_change_decision(self):
        self.replace({self.capability_id: "allow"})
        self.replace({self.capability_id: "deny"})

        self.assertEqual(
            self.current(),
            {self.capability_id: "deny"},
        )

    def test_management_reset_to_inherit(self):
        self.replace({self.capability_id: "allow"})
        self.replace({})

        self.assertEqual(self.current(), {})

    def test_management_personnel_cannot_self_grant(self):
        with self.assertRaises(PermissionDenied):
            self.replace(
                {self.capability_id: "allow"},
                actor=self.member.user,
            )

        self.assertEqual(self.current(), {})

    def test_management_invalid_business_denied(self):
        with self.assertRaises(PermissionDenied):
            self.replace(
                {self.capability_id: "allow"},
                business_id=0,
            )

        self.assertEqual(self.current(), {})

    def test_management_invalid_membership_denied(self):
        with self.assertRaises(PermissionDenied):
            self.replace(
                {self.capability_id: "allow"},
                membership_id=0,
            )

        self.assertEqual(self.current(), {})

    def test_management_inactive_membership_denied(self):
        type(self.member).objects.filter(
            pk=self.member.pk,
        ).update(is_active=False)

        with self.assertRaises(PermissionDenied):
            self.replace({self.capability_id: "allow"})

    def test_management_inactive_capability_denied(self):
        type(self.target_capability).objects.filter(
            pk=self.capability_id,
        ).update(is_active=False)

        with self.assertRaises(PermissionDenied):
            self.replace({self.capability_id: "allow"})

    def test_management_unsubscribed_capability_denied(self):
        self.status_mock.return_value = ModuleStatus(
            False,
            "outside_plan",
        )

        with self.assertRaises(PermissionDenied):
            self.replace({self.capability_id: "allow"})

    def test_management_invalid_decision_rejected(self):
        with self.assertRaises(ValidationError):
            self.replace({self.capability_id: "invalid"})

    def test_management_invalid_identifier_rejected(self):
        with self.assertRaises(ValidationError):
            self.replace({str(self.capability_id): "allow"})

    def test_management_stale_override_rejected(self):
        self.replace({self.capability_id: "deny"})

        with self.assertRaises(ValidationError):
            self.replace(
                {self.capability_id: "allow"},
                expected_overrides={},
            )

        self.assertEqual(
            self.current(),
            {self.capability_id: "deny"},
        )

    def test_management_stale_editable_set_rejected(self):
        with self.assertRaises(ValidationError):
            self.replace(
                {self.capability_id: "allow"},
                expected_editable=set(),
            )

    def test_management_preserves_unavailable_override(self):
        self.replace({self.capability_id: "deny"})

        type(self.target_capability).objects.filter(
            pk=self.capability_id,
        ).update(is_active=False)

        self.replace({})

        self.assertEqual(
            self.current(),
            {self.capability_id: "deny"},
        )

    def test_management_noop_does_not_audit(self):
        with patch(f"{SERVICE}.record") as audit:
            self.replace({})
            audit.assert_not_called()

    def test_management_change_calls_audit(self):
        with patch(f"{SERVICE}.record") as audit:
            self.replace({self.capability_id: "allow"})
            audit.assert_called_once()

    def test_management_audit_failure_rolls_back(self):
        with patch(
            f"{SERVICE}.record",
            side_effect=RuntimeError("Audit failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.replace({self.capability_id: "allow"})

        self.assertEqual(self.current(), {})

    def test_management_preserves_position_grants(self):
        before = list(
            JobPositionCapability.objects.values_list(
                "pk",
                "is_active",
            ).order_by("pk")
        )

        self.replace({self.capability_id: "deny"})

        after = list(
            JobPositionCapability.objects.values_list(
                "pk",
                "is_active",
            ).order_by("pk")
        )

        self.assertEqual(before, after)

    def test_management_platform_admin_denied(self):
        from apps.accounts.models import User

        platform = User.objects.filter(
            is_superuser=True,
        ).first()

        self.assertIsNotNone(platform)

        with self.assertRaises(PermissionDenied):
            self.replace(
                {self.capability_id: "allow"},
                actor=platform,
            )

        self.assertEqual(self.current(), {})

    def test_management_other_business_scope_denied(self):
        from apps.stores.models import BusinessEntity

        other = BusinessEntity.objects.exclude(
            pk=self.target_business.pk,
        ).filter(
            is_active=True,
        ).first()

        self.assertIsNotNone(other)

        with self.assertRaises(PermissionDenied):
            self.replace(
                {self.capability_id: "allow"},
                business_id=other.pk,
            )

        self.assertEqual(self.current(), {})

    def test_management_business_administrator_denied(self):
        from apps.accounts.models import BusinessEntityMembership

        from apps.accounts.models import User
        from apps.accounts.business_access import business_administration_role

        administrator = User.objects.create_user(
            username="capability_management_admin",
            email="capability-admin@example.com",
            password="Test-Password-2026!",
        )

        membership = BusinessEntityMembership.objects.create(
            business_entity=self.target_business,
            user=administrator,
            role="administrator",
            is_active=True,
        )

        self.assertEqual(
            business_administration_role(
                administrator,
                self.target_business,
            ),
            "administrator",
        )

        with self.assertRaises(PermissionDenied):
            self.replace(
                {self.capability_id: "allow"},
                actor=membership.user,
            )

        self.assertEqual(self.current(), {})

    def test_management_inactive_owner_denied(self):
        type(self.target_owner).objects.filter(
            pk=self.target_owner.pk,
        ).update(is_active=False)

        with self.assertRaises(PermissionDenied):
            self.replace(
                {self.capability_id: "allow"},
            )

        self.assertEqual(self.current(), {})

    def test_management_inactive_personnel_user_denied(self):
        type(self.member.user).objects.filter(
            pk=self.member.user_id,
        ).update(is_active=False)

        with self.assertRaises(PermissionDenied):
            self.replace(
                {self.capability_id: "allow"},
            )

        self.assertEqual(self.current(), {})

    def test_management_inactive_business_denied(self):
        type(self.target_business).objects.filter(
            pk=self.target_business.pk,
        ).update(is_active=False)

        with self.assertRaises(PermissionDenied):
            self.replace(
                {self.capability_id: "allow"},
            )

        self.assertEqual(self.current(), {})

    def test_management_disabled_module_denied(self):
        module = self.target_capability.resource.module

        type(module).objects.filter(
            pk=module.pk,
        ).update(enabled=False)

        with self.assertRaises(PermissionDenied):
            self.replace(
                {self.capability_id: "allow"},
            )

        self.assertEqual(self.current(), {})

    def test_management_inactive_resource_denied(self):
        resource = self.target_capability.resource

        type(resource).objects.filter(
            pk=resource.pk,
        ).update(is_active=False)

        with self.assertRaises(PermissionDenied):
            self.replace(
                {self.capability_id: "allow"},
            )

        self.assertEqual(self.current(), {})

    def test_management_inactive_action_denied(self):
        action = self.target_capability.action

        type(action).objects.filter(
            pk=action.pk,
        ).update(is_active=False)

        with self.assertRaises(PermissionDenied):
            self.replace(
                {self.capability_id: "allow"},
            )

        self.assertEqual(self.current(), {})

    def test_management_audit_failure_restores_previous_decision(self):
        self.replace({self.capability_id: "deny"})

        with patch(
            f"{SERVICE}.record",
            side_effect=RuntimeError("Audit failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.replace(
                    {self.capability_id: "allow"},
                )

        self.assertEqual(
            self.current(),
            {self.capability_id: "deny"},
        )

    def test_management_audit_failure_restores_deleted_override(self):
        self.replace({self.capability_id: "deny"})

        with patch(
            f"{SERVICE}.record",
            side_effect=RuntimeError("Audit failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.replace({})

        self.assertEqual(
            self.current(),
            {self.capability_id: "deny"},
        )

    def test_management_preserves_legacy_permission(self):
        from apps.accounts.models import PersonnelPermissionOverride

        legacy = PersonnelPermissionOverride.objects.create(
            membership=self.member,
            code="view_inventory",
            decision="deny",
        )

        self.replace({self.capability_id: "allow"})
        self.replace({})

        legacy.refresh_from_db()

        self.assertEqual(legacy.decision, "deny")

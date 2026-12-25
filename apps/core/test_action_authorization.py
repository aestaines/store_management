from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.test import TestCase

from apps.accounts.business_access import (
    create_business_entity,
    add_business_administrator,
)
from apps.accounts.models import (
    User,
    UserStoreAssignment,
    BusinessEntityStaffMembership,
)
from apps.organization.models import (
    JobPosition,
    JobPositionCapability,
    PersonnelPositionAssignment,
)
from apps.stores.models import Store

from .action_authorization import resolve_action_access
from .entitlements import ModuleStatus
from .models import (
    RegisteredModule,
    ModuleResource,
    CapabilityAction,
    ResourceCapability,
)


class ActionAuthorizationTests(TestCase):

    MODULE = "aes.retail.inventory"

    def setUp(self):
        self.owner = User.objects.create_user(
            username="action-owner",
            email="action-owner@example.test",
        )

        self.staff = User.objects.create_user(
            username="action-staff",
            email="action-staff@example.test",
        )

        self.platform = User.objects.create_user(
            username="action-platform",
            email="action-platform@example.test",
            is_superuser=True,
            is_staff=True,
        )

        self.admin = User.objects.create_user(
            username="action-admin",
            email="action-admin@example.test",
        )

        self.business = create_business_entity(
            owner=self.owner,
            code="ACTONE",
            registered_name="Action Business",
        )

        self.other = create_business_entity(
            owner=self.owner,
            code="ACTTWO",
            registered_name="Other Business",
        )

        self.branch = Store.objects.create(
            name="Main Branch",
            code="ACTMAIN",
            business_entity=self.business,
        )

        self.other_branch = Store.objects.create(
            name="Other Branch",
            code="ACTOTHER",
            business_entity=self.other,
        )

        self.staff.store = self.branch
        self.staff.save(update_fields=["store"])

        self.assignment = UserStoreAssignment.objects.create(
            user=self.staff,
            store=self.branch,
            is_active=True,
        )

        self.member = BusinessEntityStaffMembership.objects.create(
            business_entity=self.business,
            user=self.staff,
            created_by=self.owner,
            restricted_login=True,
            lifecycle_status="active",
            is_active=True,
        )

        self.position = JobPosition.objects.create(
            business_entity=self.business,
            code="inventory-staff",
            title="Inventory Staff",
        )

        self.appointment = PersonnelPositionAssignment.objects.create(
            membership=self.member,
            position=self.position,
        )

        self.module = RegisteredModule.objects.create(
            key=self.MODULE,
            plugin="aes.retail",
            definition={},
            available=True,
            enabled=True,
        )

        self.resource = ModuleResource.objects.create(
            module=self.module,
            code="stock",
            name="Stock",
        )

        self.action = CapabilityAction.objects.create(
            code="view",
            name="View",
        )

        self.capability = ResourceCapability.objects.create(
            resource=self.resource,
            action=self.action,
        )

        self.grant = JobPositionCapability.objects.create(
            position=self.position,
            capability=self.capability,
        )

        self.adjust = ResourceCapability.objects.create(
            resource=self.resource,
            action=CapabilityAction.objects.create(
                code="adjust",
                name="Adjust",
            ),
        )

        patcher = patch(
            "apps.core.action_authorization.module_status",
            return_value=ModuleStatus(True, "ready"),
        )

        self.status = patcher.start()
        self.addCleanup(patcher.stop)

    def resolve(self, **kwargs):
        params = {
            "actor": self.staff,
            "business_id": self.business.pk,
            "branch_id": self.branch.pk,
            "module_key": self.MODULE,
            "resource_code": "stock",
            "action_code": "view",
        }
        params.update(kwargs)
        return resolve_action_access(**params)

    def test_personnel_explicit_grant(self):
        self.assertTrue(self.resolve().granted)

    def test_view_does_not_grant_adjust(self):
        self.assertFalse(
            self.resolve(action_code="adjust").granted
        )

    def test_owner_eligible_action(self):
        self.assertTrue(
            self.resolve(actor=self.owner).granted
        )

    def test_owner_eligible_adjustment(self):
        self.assertTrue(
            self.resolve(
                actor=self.owner,
                action_code="adjust",
            ).granted
        )

    def test_anonymous_denied(self):
        self.assertFalse(
            self.resolve(actor=AnonymousUser()).granted
        )

    def test_platform_administrator_denied(self):
        self.assertFalse(
            self.resolve(actor=self.platform).granted
        )

    def test_inactive_account_denied(self):
        User.objects.filter(pk=self.staff.pk).update(
            is_active=False
        )
        self.assertFalse(self.resolve().granted)

    def test_missing_branch_denied(self):
        self.assertFalse(
            self.resolve(branch_id=None).granted
        )

    def test_missing_business_denied(self):
        self.assertFalse(
            self.resolve(business_id=None).granted
        )

    def test_cross_business_branch_denied(self):
        self.assertFalse(
            self.resolve(
                branch_id=self.other_branch.pk
            ).granted
        )

    def test_cross_business_personnel_denied(self):
        self.assertFalse(
            self.resolve(
                business_id=self.other.pk,
                branch_id=self.other_branch.pk,
            ).granted
        )

    def test_revoked_branch_assignment_denied(self):
        self.assignment.is_active = False
        self.assignment.save(update_fields=["is_active"])
        self.assertFalse(self.resolve().granted)

    def test_unknown_action_denied(self):
        self.assertFalse(
            self.resolve(action_code="manage_everything").granted
        )

    def test_revoked_grant_denied(self):
        self.grant.is_active = False
        self.grant.save()
        self.assertFalse(self.resolve().granted)

    def test_inactive_capability_denied_even_for_owner(self):
        self.capability.is_active = False
        self.capability.save()

        self.assertFalse(self.resolve().granted)
        self.assertFalse(
            self.resolve(actor=self.owner).granted
        )

    def test_disabled_module_denied(self):
        self.module.enabled = False
        self.module.save(update_fields=["enabled"])
        self.assertFalse(self.resolve().granted)

    def test_subscription_denied(self):
        self.status.return_value = ModuleStatus(
            False,
            "outside_plan",
        )
        self.assertFalse(self.resolve().granted)
        self.assertFalse(
            self.resolve(actor=self.owner).granted
        )

    def test_incomplete_setup_denied(self):
        self.status.return_value = ModuleStatus(
            True,
            "setup",
            ("warehouse",),
        )
        self.assertFalse(self.resolve().granted)

    def test_inactive_position_denied(self):
        JobPosition.objects.filter(
            pk=self.position.pk
        ).update(is_active=False)

        self.assertFalse(self.resolve().granted)

    def test_pending_personnel_denied(self):
        BusinessEntityStaffMembership.objects.filter(
            pk=self.member.pk
        ).update(lifecycle_status="pending")

        self.assertFalse(self.resolve().granted)

    def test_administrator_requires_action_delegation(self):
        add_business_administrator(
            actor=self.owner,
            business_entity=self.business,
            user=self.admin,
        )

        UserStoreAssignment.objects.create(
            user=self.admin,
            store=self.branch,
            is_active=True,
        )

        decision = self.resolve(actor=self.admin)

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "action_delegation_not_enabled",
        )

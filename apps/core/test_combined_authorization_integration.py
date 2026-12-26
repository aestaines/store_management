from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from apps.core import test_administrator_capability_subscription as fixtures

from apps.core.action_registry import INVENTORY, action_for
from apps.core.combined_authorization import (
    resolve_combined_access,
    resolve_combined_actions,
)
from apps.core.entitlements import module_status
from apps.core.models import (
    AdministratorPageGrant,
    AdministratorCapabilityGrant,
    RegisteredPage,
    ModuleResource,
    CapabilityAction,
    ResourceCapability,
)
from apps.organization.models import (
    JobPositionPageAccess,
    JobPositionCapability,
    PersonnelCapabilityOverride,
    PersonnelPageOverride,
)


class CombinedAuthorizationIntegrationTests(TestCase):

    MODULE = INVENTORY

    def setUp(self):
        fixtures.AdministratorCapabilitySubscriptionTests.setUp(self)

        self.page, _ = RegisteredPage.objects.update_or_create(
            key="inventory.overview",
            defaults={
                "module": self.module,
                "label": "Stock overview",
                "is_active": True,
            },
        )

        self.page_grant = JobPositionPageAccess.objects.create(
            position=self.position,
            page=self.page,
            is_allowed=True,
        )

        self.enterContext(
            patch(
                "apps.core.page_authorization.module_status",
                side_effect=module_status,
            )
        )

        self.enterContext(
            patch(
                "apps.core.action_authorization.module_status",
                side_effect=module_status,
            )
        )

        self.enterContext(
            patch(
                "apps.core.page_authorization.DELEGABLE_PAGES",
                frozenset({"inventory.overview"}),
            )
        )

    def resolve(self, **kwargs):
        arguments = {
            "actor": self.staff,
            "business_id": self.business.pk,
            "branch_id": self.branch.pk,
            "page_key": "inventory.overview",
            "module_key": INVENTORY,
            "resource_code": "stock",
            "action_code": "view",
        }

        arguments.update(kwargs)

        return resolve_combined_access(**arguments)

    def grant_admin(self):
        AdministratorPageGrant.objects.create(
            membership=self.admin_membership,
            page=self.page,
        )

        AdministratorCapabilityGrant.objects.create(
            membership=self.admin_membership,
            capability=self.capability,
        )

    def test_owner_authorized(self):
        self.assertTrue(
            self.resolve(actor=self.owner).granted
        )

    def test_owner_wrong_branch_denied(self):
        self.assertFalse(
            self.resolve(
                actor=self.owner,
                branch_id=self.other_branch.pk,
            ).granted
        )

    def test_personnel_both_grants_authorized(self):
        self.assertTrue(self.resolve().granted)

    def test_personnel_without_page_denied(self):
        self.page_grant.delete()

        self.assertFalse(self.resolve().granted)

    def test_personnel_without_action_denied(self):
        self.grant.delete()

        self.assertFalse(self.resolve().granted)

    def test_personnel_inactive_action_grant_denied(self):
        self.grant.is_active = False
        self.grant.save(update_fields=["is_active"])

        self.assertFalse(self.resolve().granted)

    def test_individual_action_allow(self):
        self.grant.delete()

        PersonnelCapabilityOverride.objects.create(
            membership=self.member,
            capability=self.capability,
            decision="allow",
        )

        self.assertTrue(self.resolve().granted)

    def test_individual_action_deny(self):
        PersonnelCapabilityOverride.objects.create(
            membership=self.member,
            capability=self.capability,
            decision="deny",
        )

        decision = self.resolve()

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "individual_action_deny",
        )

    def test_individual_allow_cannot_bypass_page(self):
        self.page_grant.delete()

        PersonnelCapabilityOverride.objects.create(
            membership=self.member,
            capability=self.capability,
            decision="allow",
        )

        self.assertFalse(self.resolve().granted)

    def test_individual_page_deny(self):
        PersonnelPageOverride.objects.create(
            membership=self.member,
            page=self.page,
            decision="deny",
        )

        self.assertFalse(self.resolve().granted)

    def test_administrator_both_grants_authorized(self):
        self.grant_admin()

        self.assertTrue(
            self.resolve(actor=self.admin).granted
        )

    def test_administrator_without_grants_denied(self):
        self.assertFalse(
            self.resolve(actor=self.admin).granted
        )

    def test_administrator_page_only_denied(self):
        AdministratorPageGrant.objects.create(
            membership=self.admin_membership,
            page=self.page,
        )

        self.assertFalse(
            self.resolve(actor=self.admin).granted
        )

    def test_administrator_action_only_denied(self):
        AdministratorCapabilityGrant.objects.create(
            membership=self.admin_membership,
            capability=self.capability,
        )

        self.assertFalse(
            self.resolve(actor=self.admin).granted
        )

    def test_administrator_revocation_effective(self):
        self.grant_admin()

        self.assertTrue(
            self.resolve(actor=self.admin).granted
        )

        self.admin_membership.capability_grants.all().delete()

        self.assertFalse(
            self.resolve(actor=self.admin).granted
        )

    def test_inactive_personnel_denied(self):
        self.staff.is_active = False
        self.staff.save(update_fields=["is_active"])

        self.assertFalse(self.resolve().granted)

    def test_inactive_branch_assignment_denied(self):
        self.assignment.is_active = False
        self.assignment.save(update_fields=["is_active"])

        self.assertFalse(self.resolve().granted)

    def test_platform_administrator_denied(self):
        self.assertFalse(
            self.resolve(actor=self.platform).granted
        )

    def test_inactive_page_denied(self):
        self.page.is_active = False
        self.page.save(update_fields=["is_active"])

        self.assertFalse(self.resolve().granted)

    def test_inactive_capability_denied(self):
        self.capability.is_active = False
        self.capability.save(update_fields=["is_active"])

        self.assertFalse(self.resolve().granted)

    def test_paused_subscription_denies_owner(self):
        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        self.assertFalse(
            self.resolve(actor=self.owner).granted
        )

    def test_expired_subscription_denies_personnel(self):
        self.subscription.ends_at = (
            timezone.now() - timedelta(hours=1)
        )

        self.subscription.save(update_fields=["ends_at"])

        self.assertFalse(self.resolve().granted)

    def test_suspended_module_denies_administrator(self):
        self.grant_admin()

        self.subscription.suspended_modules.add(
            self.module,
        )

        self.assertFalse(
            self.resolve(actor=self.admin).granted
        )

    def test_wrong_page_denied_despite_existing_grants(self):
        self.assertFalse(
            self.resolve(
                page_key="inventory.transfers",
            ).granted
        )

    def configure_stock_count(self):
        page, _ = RegisteredPage.objects.update_or_create(
            key="inventory.counts",
            defaults={
                "module": self.module,
                "label": "Stock counts",
                "is_active": True,
            },
        )

        JobPositionPageAccess.objects.create(
            position=self.position,
            page=page,
            is_allowed=True,
        )

        resource, _ = ModuleResource.objects.get_or_create(
            module=self.module,
            code="counts",
            defaults={
                "name": "Stock counts",
            },
        )

        capabilities = []

        for code in ("update", "apply"):
            action, _ = CapabilityAction.objects.get_or_create(
                code=code,
                defaults={"name": code.title()},
            )

            capability, _ = ResourceCapability.objects.get_or_create(
                resource=resource,
                action=action,
            )

            if not capability.is_active:
                capability.is_active = True
                capability.save(update_fields=["is_active"])

            capabilities.append(capability)

        return capabilities

    def resolve_stock_count(self):
        return resolve_combined_actions(
            actor=self.staff,
            business_id=self.business.pk,
            branch_id=self.branch.pk,
            page_key="inventory.counts",
            contracts=(
                action_for(INVENTORY, "counts", "update"),
                action_for(INVENTORY, "counts", "apply"),
            ),
        )

    def test_stock_count_all_capabilities_granted(self):
        capabilities = self.configure_stock_count()

        for capability in capabilities:
            JobPositionCapability.objects.create(
                position=self.position,
                capability=capability,
                is_active=True,
            )

        self.assertTrue(
            self.resolve_stock_count().granted
        )

    def test_stock_count_missing_apply_denied(self):
        update, apply = self.configure_stock_count()

        JobPositionCapability.objects.create(
            position=self.position,
            capability=update,
            is_active=True,
        )

        self.assertFalse(
            self.resolve_stock_count().granted
        )

    def test_stock_count_missing_update_denied(self):
        update, apply = self.configure_stock_count()

        JobPositionCapability.objects.create(
            position=self.position,
            capability=apply,
            is_active=True,
        )

        self.assertFalse(
            self.resolve_stock_count().granted
        )

    def test_stock_count_individual_deny_blocks_apply(self):
        capabilities = self.configure_stock_count()

        for capability in capabilities:
            JobPositionCapability.objects.create(
                position=self.position,
                capability=capability,
                is_active=True,
            )

        PersonnelCapabilityOverride.objects.create(
            membership=self.member,
            capability=capabilities[1],
            decision="deny",
        )

        self.assertFalse(
            self.resolve_stock_count().granted
        )


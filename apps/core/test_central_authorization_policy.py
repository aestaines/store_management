from unittest.mock import patch

from django.test import TestCase, SimpleTestCase

from apps.accounts.models import User
from apps.organization.models import (
    JobPositionCapability,
    JobPositionPageAccess,
    PersonnelPageOverride,
)

from . import test_action_authorization as fixtures
from .action_registry import CATALOG
from .authorization_scope import valid_scope_id
from .page_authorization import resolve_page_access
from .page_registry import BY_KEY, Page
from .models import (
    RegisteredModule,
    RegisteredPage,
    ModuleResource,
    CapabilityAction,
    ResourceCapability,
)


class ScopeValidationTests(SimpleTestCase):

    def test_valid_identifiers(self):
        for value in (1, 100, 2**63 - 1):
            with self.subTest(value=value):
                self.assertTrue(valid_scope_id(value))

    def test_invalid_identifiers(self):
        for value in (
            None, True, False, 0, -1, 2**63,
            "1", 1.0, [], {},
        ):
            with self.subTest(value=value):
                self.assertFalse(valid_scope_id(value))


class CentralAuthorizationPolicyTests(TestCase):

    MODULE = fixtures.ActionAuthorizationTests.MODULE

    def setUp(self):
        fixtures.ActionAuthorizationTests.setUp(self)

        self.catalog = RegisteredModule.objects.create(
            key=CATALOG,
            plugin="aes.retail",
            definition={},
            available=True,
            enabled=True,
        )

        self.cleanup_page = RegisteredPage.objects.create(
            key="catalog.product_cleanup",
            module=self.catalog,
            label="Product cleanup",
            is_active=True,
        )

        expenses, _ = RegisteredModule.objects.update_or_create(
            key="aes.retail.expenses",
            defaults=dict(plugin="aes.retail", definition={}, available=True, enabled=True),
        )
        # Use a registered but unclassified fixture that cannot graduate into a live feature.
        probe = Page("settings.review_probe", expenses.pk, "Review probe", ("expenses:review_probe",))
        definitions = {**BY_KEY, probe.key: probe}
        for target in ("apps.core.page_authorization.BY_KEY", "apps.core.page_security_policy.BY_KEY"):
            self.enterContext(patch(target, definitions))
        self.unreviewed_page = RegisteredPage.objects.create(
            key=probe.key,
            module=expenses,
            label=probe.label,
            is_active=True,
        )

        resource = ModuleResource.objects.create(
            module=self.catalog,
            code="cleanup",
            name="Cleanup",
        )

        self.cleanup_capability = ResourceCapability.objects.create(
            resource=resource,
            action=self.action,
        )

        JobPositionCapability.objects.create(
            position=self.position,
            capability=self.cleanup_capability,
        )

        JobPositionPageAccess.objects.create(
            position=self.position,
            page=self.cleanup_page,
            is_allowed=True,
        )

        patcher = patch(
            "apps.core.page_authorization.module_status",
            return_value=self.status.return_value,
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def resolve_action(self, **kwargs):
        return fixtures.ActionAuthorizationTests.resolve(
            self, **kwargs
        )

    def page(self, **kwargs):
        params = {
            "actor": self.staff,
            "business_id": self.business.pk,
            "branch_id": self.branch.pk,
            "page_key": self.cleanup_page.pk,
        }
        params.update(kwargs)
        return resolve_page_access(**params)

    def cleanup_action(self, **kwargs):
        params = {
            "module_key": CATALOG,
            "resource_code": "cleanup",
            "action_code": "view",
        }
        params.update(kwargs)
        return self.resolve_action(**params)

    def test_owner_controlled_page_denies_position_grant(self):
        decision = self.page()
        self.assertFalse(decision.granted)
        self.assertEqual(decision.reason, "owner_controlled_page")

    def test_owner_controlled_page_denies_individual_override(self):
        PersonnelPageOverride.objects.create(
            membership=self.member,
            page=self.cleanup_page,
            decision="allow",
        )
        self.assertFalse(self.page().granted)

    def test_owner_controlled_page_allows_owner(self):
        self.assertTrue(self.page(actor=self.owner).granted)

    def test_owner_controlled_action_denies_position_grant(self):
        decision = self.cleanup_action()
        self.assertFalse(decision.granted)
        self.assertEqual(decision.reason, "owner_controlled_action")

    def test_owner_controlled_action_allows_owner(self):
        self.assertTrue(
            self.cleanup_action(actor=self.owner).granted
        )

    def test_staff_owner_denied_using_fresh_account_state(self):
        User.objects.filter(pk=self.owner.pk).update(is_staff=True)

        self.assertFalse(self.page(actor=self.owner).granted)
        self.assertFalse(
            self.cleanup_action(actor=self.owner).granted
        )

    def test_unreviewed_page_denies_owner(self):
        decision = self.page(
            actor=self.owner,
            page_key=self.unreviewed_page.pk,
        )
        self.assertFalse(decision.granted)
        self.assertEqual(decision.reason, "page_requires_review")

    def test_unreviewed_page_denies_personnel_grant(self):
        JobPositionPageAccess.objects.create(
            position=self.position,
            page=self.unreviewed_page,
            is_allowed=True,
        )
        decision = self.page(page_key=self.unreviewed_page.pk)
        self.assertFalse(decision.granted)
        self.assertEqual(decision.reason, "page_requires_review")

    def test_invalid_business_identifiers_denied(self):
        for value in (True, -1, "1", 2**63):
            with self.subTest(value=value):
                self.assertFalse(
                    self.page(business_id=value).granted
                )
                self.assertFalse(
                    self.resolve_action(business_id=value).granted
                )

    def test_invalid_branch_identifiers_denied(self):
        for value in (True, -1, "1", 2**63):
            with self.subTest(value=value):
                self.assertFalse(
                    self.page(branch_id=value).granted
                )
                self.assertFalse(
                    self.resolve_action(branch_id=value).granted
                )

    def test_malformed_page_identifiers_denied(self):
        for value in (None, True, [], {}):
            with self.subTest(value=value):
                self.assertFalse(
                    self.page(page_key=value).granted
                )

    def test_existing_operational_permission_preserved(self):
        self.assertTrue(self.resolve_action().granted)

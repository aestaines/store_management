from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from apps.accounts.business_access import create_business_entity, add_business_administrator
from apps.accounts.models import User, BusinessEntityStaffMembership
from apps.core.entitlements import ModuleStatus
from apps.core.models import RegisteredModule, RegisteredPage
from .models import JobPosition
from .page_assignments import replace_position_pages, replace_personnel_page_overrides


@patch("apps.organization.page_assignments.subscription_snapshot")
@patch("apps.organization.page_assignments.module_status", return_value=ModuleStatus(True, "ready"))
class PageAssignmentTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner", email="owner@example.test")
        self.other = User.objects.create_user(username="other", email="other@example.test")
        self.admin = User.objects.create_user(username="admin", email="admin@example.test")
        self.platform = User.objects.create_user(username="platform", email="platform@example.test", is_superuser=True)
        self.worker = User.objects.create_user(username="worker", email="worker@example.test")
        self.business = create_business_entity(owner=self.owner, code="ONE", registered_name="One")
        self.second = create_business_entity(owner=self.other, code="TWO", registered_name="Two")
        add_business_administrator(actor=self.owner, business_entity=self.business, user=self.admin)
        self.position = JobPosition.objects.create(business_entity=self.business, code="cashier", title="Cashier")
        self.foreign = JobPosition.objects.create(business_entity=self.second, code="cashier", title="Cashier")
        self.member = BusinessEntityStaffMembership.objects.create(
            business_entity=self.business, user=self.worker, created_by=self.owner,
            employee_id="EMP001", lifecycle_status="active", is_active=True, restricted_login=True,
        )
        from apps.stores.models import Store
        from apps.accounts.store_access import assign_user_to_store
        branch = Store.objects.create(
            business_entity=self.business,
            code="ONE-TEST", name="Test Branch",
        )
        assign_user_to_store(self.worker, branch, make_primary=True)
        module = RegisteredModule.objects.create(key="aes.platform.dashboard", plugin="aes.platform", definition={})
        self.page = RegisteredPage.objects.create(key="dashboard.home", module=module, label="Dashboard", is_active=True)
        self.args = dict(actor=self.owner, business_id=self.business.pk, position_id=self.position.pk,
                         page_keys=[self.page.pk], expected_selected=[], expected_editable=[self.page.pk])
        self.override_args = dict(actor=self.owner, business_id=self.business.pk, membership_id=self.member.pk,
                                  overrides={self.page.pk: "deny"}, expected_overrides={},
                                  expected_editable=[self.page.pk])

    def test_grant_revoke_and_stale_edit(self, status, snapshot):
        replace_position_pages(**self.args)
        self.assertTrue(self.position.page_grants.get().is_allowed)
        with self.assertRaises(ValidationError):
            replace_position_pages(**self.args)
        replace_position_pages(**{**self.args, "page_keys": [], "expected_selected": [self.page.pk]})
        self.assertFalse(self.position.page_grants.get().is_allowed)

    def test_nonowners_and_foreign_position_denied(self, status, snapshot):
        for actor in (self.other, self.admin, self.platform):
            with self.assertRaises(PermissionDenied):
                replace_position_pages(**{**self.args, "actor": actor})
        with self.assertRaises(ValidationError):
            replace_position_pages(**{**self.args, "position_id": self.foreign.pk})
        self.assertFalse(self.position.page_grants.exists())

    def test_unavailable_page_denied(self, status, snapshot):
        status.return_value = ModuleStatus(False, "outside_plan")
        with self.assertRaises(PermissionDenied):
            replace_position_pages(**self.args)
        self.assertFalse(self.position.page_grants.exists())

    def test_override_and_restore_inheritance(self, status, snapshot):
        replace_personnel_page_overrides(**self.override_args)
        self.assertEqual(self.member.page_overrides.get().decision, "deny")
        with self.assertRaises(ValidationError):
            replace_personnel_page_overrides(**self.override_args)
        replace_personnel_page_overrides(**{**self.override_args, "overrides": {},
                                            "expected_overrides": {self.page.pk: "deny"}})
        self.assertFalse(self.member.page_overrides.exists())

    def test_override_rejects_invalid_decision_and_nonowner(self, status, snapshot):
        with self.assertRaises(ValidationError):
            replace_personnel_page_overrides(**{**self.override_args, "overrides": {self.page.pk: "edit"}})
        with self.assertRaises(PermissionDenied):
            replace_personnel_page_overrides(**{**self.override_args, "actor": self.admin})
        self.assertFalse(self.member.page_overrides.exists())

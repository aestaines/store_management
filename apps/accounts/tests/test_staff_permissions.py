from django.test import SimpleTestCase
from unittest.mock import Mock

from apps.accounts.staff_permissions import configured_permissions


class ConfiguredPermissionTests(SimpleTestCase):
    def test_inherit_allow_deny_and_excluded_codes(self):
        member = Mock(role="Cashier")
        member.permission_overrides.values_list.return_value = [
            ("view_sales", "deny"), ("view_inventory", "allow"),
            ("manage_users", "allow"),
        ]
        result = configured_permissions(member)
        self.assertIn("use_pos", result)
        self.assertIn("view_inventory", result)
        self.assertNotIn("view_sales", result)
        self.assertNotIn("manage_users", result)

    def test_unknown_role_fails_closed(self):
        member = Mock(role="Store Owner")
        self.assertEqual(configured_permissions(member), frozenset())
        member.permission_overrides.values_list.assert_not_called()


from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from unittest.mock import patch
from apps.accounts.business_access import create_business_entity, add_business_administrator
from apps.accounts.staff_onboarding import provision_staff_account
from apps.accounts.staff_permissions import replace_staff_overrides


class StaffOverrideServiceTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.owner = U.objects.create_user(username="owner", email="owner@example.test")
        self.other = U.objects.create_user(username="other", email="other@example.test")
        self.entity = create_business_entity(owner=self.owner, code="PERM", registered_name="Permissions")
        self.foreign = create_business_entity(owner=self.other, code="OTHER", registered_name="Other")
        self.member = provision_staff_account(actor=self.owner, business_entity=self.entity,
            username="worker", email="worker@example.test", role="Cashier", employee_id="E1")

    def replace(self, overrides, actor=None, entity=None):
        return replace_staff_overrides(actor=actor or self.owner,
            business_entity=entity or self.entity, membership_id=self.member.pk,
            overrides=overrides)

    def test_replace_and_reset(self):
        self.replace({"view_sales": "deny", "view_inventory": "allow"})
        self.assertNotIn("view_sales", configured_permissions(self.member))
        self.assertIn("view_inventory", configured_permissions(self.member))
        self.replace({})
        self.assertFalse(self.member.permission_overrides.exists())
        self.assertIn("view_sales", configured_permissions(self.member))

    def test_foreign_and_delegated_authority_denied(self):
        with self.assertRaises(PermissionDenied):
            self.replace({"view_sales": "deny"}, actor=self.other)
        with self.assertRaises(ValidationError):
            self.replace({"view_sales": "deny"}, actor=self.other, entity=self.foreign)
        add_business_administrator(actor=self.owner, business_entity=self.entity, user=self.other)
        with self.assertRaises(PermissionDenied):
            self.replace({"view_sales": "deny"}, actor=self.other)
        self.assertFalse(self.member.permission_overrides.exists())

    def test_invalid_override_does_not_replace(self):
        self.replace({"view_sales": "deny"})
        for overrides in ({"manage_users": "allow"}, {"view_sales": "invalid"}):
            with self.assertRaises(ValidationError):
                self.replace(overrides)
        self.assertEqual(dict(self.member.permission_overrides.values_list("code", "decision")),
                         {"view_sales": "deny"})

    def test_audit_failure_rolls_back(self):
        self.replace({"view_sales": "deny"})
        with patch("apps.accounts.staff_permissions.record", side_effect=RuntimeError("audit failure")):
            with self.assertRaises(RuntimeError):
                self.replace({"view_inventory": "allow"})
        self.assertEqual(dict(self.member.permission_overrides.values_list("code", "decision")),
                         {"view_sales": "deny"})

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

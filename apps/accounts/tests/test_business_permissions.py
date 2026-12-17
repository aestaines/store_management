from django.test import SimpleTestCase
from apps.accounts.business_permissions import (
    BusinessPermission, DELEGABLE_PERMISSIONS, is_delegable_business_permission,
)


class BusinessPermissionCatalogTests(SimpleTestCase):
    def test_catalog_contains_distinct_explicit_capabilities(self):
        self.assertEqual(len(DELEGABLE_PERMISSIONS), len(BusinessPermission))
        for permission in BusinessPermission:
            self.assertTrue(is_delegable_business_permission(permission.value))

    def test_owner_only_platform_and_unknown_actions_are_not_delegable(self):
        for code in ("ownership.transfer", "administrators.appoint",
                     "administrators.remove", "delegation.manage",
                     "business.delete", "subscription.manage",
                     "accounts.manage_users", "pos.operate", "*", "", None, []):
            self.assertFalse(is_delegable_business_permission(code))

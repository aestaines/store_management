from django.test import SimpleTestCase

from .page_registry import BY_KEY
from .page_security_policy import PageSecurity, security_classification


class PageSecurityPolicyTests(SimpleTestCase):
    def test_operational_candidates(self):
        for key in ("dashboard.home", "pos.checkout", "catalog.products"):
            with self.subTest(key=key):
                self.assertEqual(security_classification(key), PageSecurity.OPERATIONAL)

    def test_sensitive_workflows_are_separate(self):
        for key in ("settings.catalog.conversions", "sales.returns", "sales.payment_verification", "purchases.approvals",
                    "purchases.payments", "inventory.adjustments", "reports.profit-and-loss"):
            with self.subTest(key=key):
                self.assertEqual(security_classification(key), PageSecurity.SENSITIVE)

    def test_indirect_privilege_and_destructive_operations(self):
        for key in ("organization.appointments", "administration.personnel",
                    "settings.branches", "settings.regulatory", "catalog.product_cleanup"):
            with self.subTest(key=key):
                self.assertEqual(security_classification(key), PageSecurity.OWNER_CONTROLLED)

    def test_unknown_and_unreviewed_pages(self):
        for key in ("", "reports.unknown", "platform.users", "settings.catalog.unknown"):
            with self.subTest(key=key):
                self.assertEqual(security_classification(key), PageSecurity.REVIEW_REQUIRED)

    def test_registered_pages_have_valid_classification(self):
        for key in BY_KEY:
            with self.subTest(key=key):
                self.assertIsInstance(security_classification(key), PageSecurity)

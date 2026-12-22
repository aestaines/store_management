from unittest.mock import patch

from django.test import TestCase

from .effective_permissions import GrantDecision
from .models import PageRoute, RegisteredModule, RegisteredPage
from .page_route_authorization import resolve_page_route_access


class PageRouteAuthorizationTests(TestCase):
    def setUp(self):
        module = RegisteredModule.objects.create(key="aes.platform.dashboard", plugin="aes.platform", definition={})
        self.page = RegisteredPage.objects.create(key="dashboard.home", module=module, label="Dashboard", is_active=True)
        self.route = PageRoute.objects.create(page=self.page, route_name="dashboard:index")

    def resolve(self, route="dashboard:index", slug=None):
        return resolve_page_route_access(actor=None, business_id=1, route_name=route, slug=slug)

    @patch("apps.core.page_route_authorization.resolve_page_access", return_value=GrantDecision(True, "test"))
    def test_exact_route_delegates_to_page_resolver(self, resolver):
        self.assertTrue(self.resolve().granted)
        resolver.assert_called_once_with(actor=None, business_id=1, page_key="dashboard.home", branch_id=None)

    @patch("apps.core.page_route_authorization.resolve_page_access")
    def test_unknown_missing_and_inactive_routes_fail_closed(self, resolver):
        self.assertFalse(self.resolve("unknown:index").granted)
        self.assertFalse(self.resolve(slug="unexpected").granted)
        self.page.is_active = False
        self.page.save()
        self.assertFalse(self.resolve().granted)
        self.page.is_active = True
        self.page.save()
        self.route.delete()
        self.assertFalse(self.resolve().granted)
        resolver.assert_not_called()

    @patch("apps.core.page_route_authorization.resolve_page_access")
    def test_registry_mismatch_fails_closed(self, resolver):
        other = RegisteredPage.objects.create(key="test.other", module=self.page.module, label="Other", is_active=True)
        self.route.page = other
        self.route.save()
        self.assertFalse(self.resolve().granted)
        resolver.assert_not_called()

    @patch("apps.core.page_route_authorization.resolve_page_access", return_value=GrantDecision(True, "test"))
    def test_dynamic_report_requires_exact_slug(self, resolver):
        module = RegisteredModule.objects.create(key="aes.retail.reports", plugin="aes.retail", definition={})
        page = RegisteredPage.objects.create(key="reports.sales-summary", module=module, label="Sales summary", is_active=True)
        PageRoute.objects.create(page=page, route_name="reports:report", slug="sales-summary")
        self.assertFalse(self.resolve("reports:report").granted)
        self.assertFalse(self.resolve("reports:report", "profit-and-loss").granted)
        self.assertTrue(self.resolve("reports:report", "sales-summary").granted)
        resolver.assert_called_once_with(actor=None, business_id=1, page_key=page.pk, branch_id=None)
